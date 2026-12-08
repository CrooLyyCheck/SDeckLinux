"""MPRIS selection and the media-key service; synthetic bus and peers, never runs Wine."""

import asyncio
import dataclasses
import hashlib
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deckbridge.backends.audio.devices import Device
from deckbridge.backends.media import mpris
from deckbridge.compat.windows.media_keys import commands, runtime
from deckbridge.config import load
from deckbridge.protocol import BridgeError
from tests.test_core import config

ALL = ["CanControl", "CanPlay", "CanPause", "CanGoNext", "CanGoPrevious"]


def properties(status, flags=ALL):
    data = {"PlaybackStatus": {"type": "s", "data": status}}
    data |= {name: {"type": "b", "data": True} for name in flags}
    data["Metadata"] = {"type": "a{sv}", "data": {"xesam:title": {"type": "s", "data": "x"}}}
    return json.dumps({"type": "a{sv}", "data": [data]}).encode()


class FakeBus:
    def __init__(self, players):
        self.players = players  # name -> status, or (status, flags)
        self.calls = []

    async def __call__(self, *args):
        self.calls.append(args)
        if args[-1] == "ListNames":
            names = ["org.freedesktop.DBus", ":1.42", *self.players]
            return json.dumps({"type": "as", "data": [names]}).encode()
        if args[-1] == mpris.PLAYER and args[-3] == "GetAll":
            value = self.players[args[1]]
            if value is None:
                raise BridgeError("media_player_unavailable")  # Exited during discovery.
            return properties(*value) if isinstance(value, tuple) else properties(value)
        return b"{}"


class MprisTests(unittest.IsolatedAsyncioTestCase):
    async def test_exactly_one_player_by_status_then_name(self):
        bus = FakeBus(
            {
                "org.mpris.MediaPlayer2.b": "Paused",
                "org.mpris.MediaPlayer2.plasma-browser-integration": "Playing",
                "org.mpris.MediaPlayer2.chromium.instance1": "Playing",
                "org.mpris.MediaPlayer2.gone": None,
            }
        )
        backend = mpris.MprisBackend(bus)
        self.assertEqual(await backend.control("play-pause"), "Playing")
        sent = [c for c in bus.calls if c[-1] in ("PlayPause", "Next", "Previous", "Stop")]
        self.assertEqual(
            sent,
            [
                (
                    "call",
                    "org.mpris.MediaPlayer2.chromium.instance1",
                    mpris.PATH,
                    mpris.PLAYER,
                    "PlayPause",
                )
            ],
        )

    async def test_capabilities_and_missing_players_are_explicit(self):
        bus = FakeBus(
            {
                "org.mpris.MediaPlayer2.a": ("Playing", ["CanControl", "CanPlay", "CanPause"]),
                "org.mpris.MediaPlayer2.b": ("Paused", ALL),
                "org.mpris.MediaPlayer2.c": ("Playing", ["CanPlay", "CanGoNext"]),  # No control.
            }
        )
        backend = mpris.MprisBackend(bus)
        await backend.control("next")
        self.assertEqual(
            bus.calls[-1][1:], ("org.mpris.MediaPlayer2.b", mpris.PATH, mpris.PLAYER, "Next")
        )
        with self.assertRaisesRegex(BridgeError, "unsupported_media_command"):
            await backend.control("seek")
        with self.assertRaisesRegex(BridgeError, "media_player_not_found"):
            await mpris.MprisBackend(FakeBus({})).control("play-pause")

    async def test_malformed_bus_replies_fail_with_fixed_codes(self):
        async def broken(*args):
            return b"not json"

        with self.assertRaisesRegex(BridgeError, "media_bus_unavailable"):
            await mpris.MprisBackend(broken).players()


class FakeMedia:
    def __init__(self, error=None):
        self.commands, self.error = [], error

    async def control(self, command):
        self.commands.append(command)
        if self.error:
            raise self.error
        return "Playing"


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.helper = Path(temp.name) / "helper.exe"
        self.helper.write_bytes(b"MZ")
        self.prefix = Path(temp.name) / "prefix"

    async def exchange(self, port, frames):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        replies = []
        try:
            for frame in frames:
                writer.write(frame)
                await writer.drain()
                data = await reader.read(8)
                if not data:
                    replies.append(None)
                    break
                replies.append(runtime.REPLY.unpack(data))
        finally:
            writer.close()
        return replies

    def frame(self, command, magic=runtime.MAGIC, reserved=0):
        return runtime.FRAME.pack(magic, command, reserved)

    async def test_fixed_commands_are_translated_once_and_failures_are_fixed_codes(self):
        media = FakeMedia()
        with patch.object(runtime, "authorized_peer", return_value=True):
            async with runtime.endpoint_server(self.prefix, self.helper, media, port=0) as (
                port,
                stats,
            ):
                replies = await self.exchange(
                    port,
                    [self.frame(1), self.frame(2), self.frame(3), self.frame(4), self.frame(9)],
                )
                self.assertEqual([r[1] for r in replies], [0, 0, 0, 0, runtime.E_UNSUPPORTED])
                self.assertEqual(media.commands, ["play-pause", "next", "previous", "stop"])
                self.assertEqual(stats["commands"], 4)
                media.error = BridgeError("media_player_not_found")
                self.assertEqual(
                    (await self.exchange(port, [self.frame(1)]))[0][1], runtime.E_UNAVAILABLE
                )
                self.assertEqual(stats["error"], "media_player_not_found")
                self.assertEqual(await self.exchange(port, [self.frame(1, magic=b"XXXX")]), [None])
                self.assertEqual(await self.exchange(port, [self.frame(1, reserved=1)]), [None])
                self.assertEqual(stats["rejected"], 2)

    async def test_rate_limit_rejects_without_queueing(self):
        media, now = FakeMedia(), [100.0]
        with patch.object(runtime, "authorized_peer", return_value=True):
            async with runtime.endpoint_server(
                self.prefix, self.helper, media, port=0, clock=lambda: now[0]
            ) as (port, stats):
                replies = await self.exchange(port, [self.frame(2)] * (runtime.RATE_LIMIT + 2))
                self.assertEqual([r[1] for r in replies].count(runtime.E_RATE), 2)
                now[0] += runtime.RATE_WINDOW
                self.assertEqual((await self.exchange(port, [self.frame(2)]))[0][1], 0)
                self.assertEqual(len(media.commands), runtime.RATE_LIMIT + 1)
                self.assertEqual(stats["rate_limited"], 2)

    async def test_unattributed_local_process_is_rejected_by_real_proc_check(self):
        media = FakeMedia()
        async with runtime.endpoint_server(self.prefix, self.helper, media, port=0) as (
            port,
            stats,
        ):
            self.assertEqual(await self.exchange(port, [self.frame(1)]), [None])
        self.assertEqual(media.commands, [])
        self.assertEqual(stats["rejected"], 1)


class FakeDevices:
    def __init__(self, volume, mute=False, *, default=True):
        level = round(volume * 65536)
        self.device = Device(
            "sink-a", "output", "a", "A", 7, 3, (level, level // 2), mute, default, False
        )
        self.writes = []

    async def inventory(self):
        monitor = dataclasses.replace(self.device, id="mon", monitor=True, default=True)
        return [monitor, self.device]

    async def set_target(self, target, *, volume=None, mute=None, require_default=False):
        self.assertions = (target, require_default)
        self.writes.append(("volume", volume) if volume is not None else ("mute", mute))
        if volume is not None:
            peak = max(self.device.channels)
            channels = tuple(round(volume * 65536 * c / peak) for c in self.device.channels)
            self.device = dataclasses.replace(self.device, channels=channels)
        else:
            self.device = dataclasses.replace(self.device, mute=mute)


class VolumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_windows_volume_key_semantics_on_the_exact_default_output(self):
        devices = FakeDevices(0.5, mute=True)
        volume = commands.SystemVolume(devices)
        await volume.control("volume-up")
        self.assertEqual(devices.writes, [("volume", 0.52), ("mute", False)])
        self.assertEqual(devices.assertions, ("sink-a", True))
        await volume.control("volume-down")
        await volume.control("volume-mute")
        await volume.control("volume-mute")
        self.assertEqual(devices.writes[2:], [("volume", 0.5), ("mute", True), ("mute", False)])
        self.assertEqual(devices.device.channels[1] * 2, devices.device.channels[0])

    async def test_volume_bounds_and_over_amplification_are_preserved(self):
        loud = FakeDevices(1.2)
        await commands.SystemVolume(loud).control("volume-up")
        self.assertEqual(loud.writes, [])
        await commands.SystemVolume(loud).control("volume-down")
        self.assertEqual(loud.writes, [("volume", 0.98)])
        silent = FakeDevices(0.01)
        await commands.SystemVolume(silent).control("volume-down")
        self.assertEqual(silent.writes, [("volume", 0.0)])
        with self.assertRaisesRegex(BridgeError, "audio_device_gone"):
            await commands.SystemVolume(FakeDevices(0.5, default=False)).control("volume-up")

    async def test_dispatcher_keeps_volume_behind_the_audio_gate(self):
        media = FakeMedia()
        dispatcher = commands.Dispatcher(media)
        await dispatcher.control("next")
        self.assertEqual(media.commands, ["next"])
        with self.assertRaisesRegex(BridgeError, "audio_disabled"):
            await dispatcher.control("volume-up")
        with self.assertRaisesRegex(BridgeError, "unsupported_media_command"):
            await dispatcher.control("eject")


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.data, self.state = root / "data", root / "state"
        self.helper = runtime.helper_path(self.data)
        self.helper.parent.mkdir(parents=True)
        self.helper.write_bytes(b"MZ helper")
        self.helper.chmod(0o600)
        self.state.mkdir()
        manifest = self.state / "install.json"
        manifest.write_text(
            json.dumps(
                {
                    "version": 1,
                    "files": {str(self.helper): hashlib.sha256(b"MZ helper").hexdigest()},
                }
            )
        )
        manifest.chmod(0o600)
        self.cfg = dataclasses.replace(config(root / "prefix"), windows_media_keys=True)

    def test_spawn_is_detached_fixed_and_hash_gated(self):
        with patch("subprocess.Popen") as popen:
            self.assertEqual(
                runtime.spawn_helper(self.cfg, data=self.data, state=self.state), "started"
            )
            argv, kwargs = popen.call_args.args[0], popen.call_args.kwargs
            self.assertEqual(argv, [str(self.cfg.wine), str(self.helper)])
            self.assertEqual(kwargs["env"]["WINEPREFIX"], str(self.cfg.prefix))
            self.assertTrue(kwargs["start_new_session"])
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            self.helper.write_bytes(b"MZ altered")
            self.assertEqual(
                runtime.spawn_helper(self.cfg, data=self.data, state=self.state), "unavailable"
            )
            self.assertEqual(
                runtime.spawn_helper(
                    dataclasses.replace(self.cfg, windows_media_keys=False),
                    data=self.data,
                    state=self.state,
                ),
                "disabled",
            )
            self.assertEqual(popen.call_count, 1)

    def test_config_is_default_off_and_strict(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            base = (
                'version = 1\n[wine]\nprefix = "/p"\nexecutable = "/p/drive_c/a.exe"\n'
                'command = "/usr/bin/wine"\n[features]\ndeep_links = true\n'
            )
            for extra, expected in (
                ("", False),
                ("[compat.windows.media_keys]\nenabled = true\n", True),
                ("[compat.windows.media_keys]\nenabled = false\n", False),
            ):
                path.write_text(base + extra)
                os.chmod(path, 0o600)
                self.assertIs(load(path).windows_media_keys, expected)
            for extra in (
                '[compat.windows.media_keys]\nenabled = "yes"\n',
                "[compat.windows.media_keys]\nenabled = true\nport = 1\n",
            ):
                path.write_text(base + extra)
                with self.assertRaisesRegex(BridgeError, "invalid_media_keys_config"):
                    load(path)

    def test_wire_format_matches_native_helper(self):
        source = Path("deckbridge/compat/windows/media_keys/helper.c").read_text()
        self.assertIn('#define MAGIC "DBM1"', source)
        self.assertEqual(runtime.FRAME.size, 8)
        self.assertEqual(runtime.REPLY.size, 8)
        self.assertIn("return 1846;", source)
        self.assertEqual(runtime.PORT, 1846)
        for vk, number in (
            ("VK_MEDIA_PLAY_PAUSE", 1),
            ("VK_MEDIA_NEXT_TRACK", 2),
            ("VK_MEDIA_PREV_TRACK", 3),
            ("VK_MEDIA_STOP", 4),
            ("VK_VOLUME_MUTE", 5),
            ("VK_VOLUME_DOWN", 6),
            ("VK_VOLUME_UP", 7),
        ):
            self.assertIn(f"case {vk}: return {number};", source)
        self.assertEqual(struct.calcsize("<4sHH"), 8)


if __name__ == "__main__":
    unittest.main()
