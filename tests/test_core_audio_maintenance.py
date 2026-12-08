"""Launch-time repair after Wine prefix maintenance; synthetic prefix, never runs Wine."""

import contextlib
import dataclasses
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deckbridge.compat.windows.core_audio import activation, maintenance
from tests.test_core import config

STOCK = activation.NATIVE_DEFAULT


def hive(value: str | None, extra: str = "") -> str:
    lines = ["WINE REGISTRY Version 2", ";; All keys relative to REGISTRY\\\\Machine", ""]
    if value is not None:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        key = activation.KEY.split("\\", 1)[1].replace("\\", "\\\\")
        lines += [f"[{key}] 1796767588", "#time=1dd87605fb57da6", f'@="{escaped}"']
        lines += ['"ThreadingModel"="Both"', ""]
    return "\n".join(lines) + extra


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.data = root / "data"
        self.state = root / "state/deckbridge"
        self.prefix = self.data / "streamdeck-wine/prefix"
        self.prefix.mkdir(parents=True)
        (self.prefix / ".streamdeck-installer-owned").write_text(
            f"streamdeck-wine installer v1:{os.getuid()}"
        )
        (self.prefix / "user.reg").write_text("WINE REGISTRY Version 2\n")
        wine = root / "usr/bin/wine"
        inf = root / "usr/share/wine/wine.inf"
        inf.parent.mkdir(parents=True)
        inf.write_text("[Version]\n")
        os.utime(inf, (1795852257, 1795852257))
        (self.prefix / ".update-timestamp").write_text("1795852257\n")
        self.library = activation.library_path(self.data)
        self.library.parent.mkdir(parents=True)
        self.library.write_bytes(b"MZ fixture")
        self.library.chmod(0o600)
        self.manifest = {
            "version": 1,
            "files": {str(self.library): hashlib.sha256(b"MZ fixture").hexdigest()},
            activation.MANAGED: {
                "version": 1,
                "prefix": str(self.prefix),
                "key": activation.KEY,
                "phase": "applied",
                "previous": {"default": STOCK, "ThreadingModel": "Both"},
            },
        }
        self.write_manifest()
        self.cfg = dataclasses.replace(config(self.prefix), wine=wine, windows_core_audio=True)
        self.keys = {"default": STOCK, "ThreadingModel": "Both"}
        self.reg_calls = []
        mock = patch.object(activation, "reg", side_effect=self.reg)
        mock.start()
        self.addCleanup(mock.stop)

    def write_manifest(self):
        self.state.mkdir(parents=True, exist_ok=True)
        path = self.state / "install.json"
        path.write_text(json.dumps(self.manifest))
        path.chmod(0o600)

    def set_hive(self, value):
        (self.prefix / "system.reg").write_text(hive(value))

    def reg(self, prefix, args):
        self.assertEqual(prefix, self.prefix)
        self.reg_calls.append(args[0])
        name = "default" if "/ve" in args else args[args.index("/v") + 1]
        if args[0] == "query":
            value = self.keys.get(name)
            return (0, f"    {name}    REG_SZ    {value}\r\n".encode()) if value else (1, b"")
        self.assertEqual(args[0], "add")
        self.keys[name] = args[args.index("/d") + 1]
        return 0, b""

    def repair(self):
        return maintenance.repair_before_launch(self.cfg, data=self.data, state=self.state)


class DetectionTests(Fixture):
    def test_hive_classification_without_wine(self):
        cases = {
            STOCK: "wine",
            "mmdevapi.dll": "wine",
            activation.desired(self.data)["default"]: "deckbridge",
            "C:\\custom\\audio.dll": "other",
            None: "absent",
        }
        for value, expected in cases.items():
            self.set_hive(value)
            self.assertEqual(maintenance.registration_state(self.prefix, self.data), expected)
        key = activation.KEY.split("\\", 1)[1].replace("\\", "\\\\")
        (self.prefix / "system.reg").write_text(f'[{key}] 1\n@=str(2):"%SystemRoot%\\\\x.dll"\n')
        self.assertEqual(maintenance.registration_state(self.prefix, self.data), "other")
        (self.prefix / "system.reg").write_text(hive(STOCK) + hive(STOCK))
        self.assertEqual(maintenance.registration_state(self.prefix, self.data), "unknown")
        (self.prefix / "system.reg").unlink()
        (self.prefix / "system.reg").symlink_to(self.prefix / "user.reg")
        self.assertEqual(maintenance.registration_state(self.prefix, self.data), "unknown")
        self.assertEqual(self.reg_calls, [])

    def test_update_timestamp_follows_wineboot_rule(self):
        stamp = self.prefix / ".update-timestamp"
        self.assertFalse(maintenance.update_pending(self.prefix, self.cfg.wine))
        stamp.write_text("1700000000\n")
        self.assertTrue(maintenance.update_pending(self.prefix, self.cfg.wine))
        stamp.write_text("disable\n")
        self.assertFalse(maintenance.update_pending(self.prefix, self.cfg.wine))
        stamp.unlink()
        self.assertTrue(maintenance.update_pending(self.prefix, self.cfg.wine))
        stamp.write_text("1700000000\n")
        self.assertIsNone(maintenance.update_pending(self.prefix, Path("/nonexistent/bin/wine")))


class RepairTests(Fixture):
    def test_current_registration_needs_no_wine_process(self):
        self.set_hive(activation.desired(self.data)["default"])
        with patch("subprocess.run", side_effect=AssertionError("no Wine")):
            self.assertEqual(self.repair(), "current")
        self.assertEqual(self.reg_calls, [])

    def test_stock_after_maintenance_is_repaired_with_backup(self):
        self.set_hive(STOCK)
        with patch("subprocess.run", side_effect=AssertionError("no wineboot")):
            self.assertEqual(self.repair(), "repaired")
        self.assertEqual(self.keys["default"], activation.desired(self.data)["default"])
        saved = json.loads((self.state / "install.json").read_text())
        self.assertEqual(saved[activation.MANAGED]["phase"], "applied")
        self.assertEqual(oct((self.state / "install.json").stat().st_mode & 0o777), "0o600")
        self.assertTrue(any((self.state / "backups").glob("native-renderer-system-reg-*")))

    def test_pending_wine_update_runs_first_with_fixed_arguments(self):
        self.set_hive(activation.desired(self.data)["default"])  # Not yet flushed/updated.
        (self.prefix / ".update-timestamp").write_text("1700000000\n")
        calls = []

        def wineboot(argv, **kwargs):
            calls.append((argv, kwargs["env"]["WINEPREFIX"], kwargs["timeout"]))
            self.assertEqual(self.reg_calls, [])
            return subprocess.CompletedProcess(argv, 0)

        with patch("subprocess.run", side_effect=wineboot):
            self.assertEqual(self.repair(), "repaired")
        self.assertEqual(
            calls, [([str(self.cfg.wine), "wineboot", "--update"], str(self.prefix), 300)]
        )

    def test_failed_update_never_writes(self):
        (self.prefix / ".update-timestamp").write_text("1700000000\n")
        self.set_hive(STOCK)
        for outcome in (
            subprocess.CompletedProcess([], 1),
            subprocess.TimeoutExpired("wine", 300),
        ):
            with patch("subprocess.run", side_effect=[outcome]):
                self.assertEqual(self.repair(), "update-failed")
        self.assertEqual(self.reg_calls, [])

    def test_foreign_or_uninstalled_or_altered_states_are_preserved(self):
        self.set_hive("C:\\custom\\audio.dll")
        self.assertEqual(self.repair(), "preserved")
        self.assertEqual(self.reg_calls, [])
        self.set_hive(STOCK)
        self.keys["default"] = "C:\\custom\\audio.dll"  # Wine reports a newer user value.
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.repair(), "preserved")
        self.assertEqual(self.keys["default"], "C:\\custom\\audio.dll")
        self.keys["default"] = STOCK
        self.library.write_bytes(b"MZ altered")
        self.assertEqual(self.repair(), "unavailable")
        self.library.write_bytes(b"MZ fixture")
        del self.manifest[activation.MANAGED]
        self.write_manifest()
        self.assertEqual(self.repair(), "not-installed")
        self.assertEqual(
            maintenance.repair_before_launch(
                dataclasses.replace(self.cfg, windows_core_audio=False),
                data=self.data,
                state=self.state,
            ),
            "disabled",
        )
        self.assertNotIn("add", self.reg_calls)
        self.assertEqual(self.keys["default"], STOCK)


class LaunchTests(Fixture):
    def test_launch_reports_fixed_status_and_never_blocks_the_application(self):
        from deckbridge.compat.sdeck.webview.launcher import launch

        home = self.data.parent
        self.cfg.executable.parent.mkdir(parents=True)
        self.cfg.executable.write_text("fixture")
        wrapper = home / ".local/bin/streamdeck-wine"
        wrapper.parent.mkdir(parents=True)
        wrapper.write_text("# original launcher fixture\n")
        wrapper.chmod(0o700)
        stderr = io.StringIO()
        with (
            patch("pathlib.Path.home", return_value=home),
            patch.dict(
                os.environ,
                {"XDG_DATA_HOME": str(self.data), "XDG_STATE_HOME": str(self.state.parent)},
            ),
            patch("deckbridge.compat.sdeck.webview.launcher.running_instances", return_value=[]),
            patch.object(maintenance, "repair_before_launch", return_value="unavailable") as fix,
            patch("os.execve") as execute,
            contextlib.redirect_stderr(stderr),
        ):
            launch(self.cfg)
            launch(dataclasses.replace(self.cfg, windows_core_audio=False))
        self.assertEqual(fix.call_count, 1)
        self.assertEqual(fix.call_args.kwargs, {"data": self.data, "state": self.state})
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(stderr.getvalue(), "DeckBridge Core Audio registration: unavailable\n")


if __name__ == "__main__":
    unittest.main()
