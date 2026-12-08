"""Media-key helper lifecycle and its bounded loopback service.

The PE helper observes ``VK_MEDIA_*`` and ``VK_VOLUME_*`` key-down events that a process in the
owned Wine prefix injected (for example Stream Deck's built-in Multimedia
action) and sends one fixed 8-byte frame per key press. Only a same-UID process
of the exact prefix that maps the exact hash-verified helper is served. Frames
carry a command number, never text; commands are rate limited, never queued for
later and never replayed after a failure.
"""

from __future__ import annotations

import asyncio
import os
import struct
import subprocess
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

from ....backends.media.mpris import MprisBackend
from ....config import Config
from ....protocol import BridgeError
from ..artifacts import installed_artifact
from ..peers import PeerHints, authorized_peer
from .commands import Dispatcher, SystemVolume

FRAME = struct.Struct("<4sHH")
REPLY = struct.Struct("<4sI")
MAGIC = b"DBM1"
PORT = 1846
COMMANDS = {
    1: "play-pause",
    2: "next",
    3: "previous",
    4: "stop",
    5: "volume-mute",
    6: "volume-down",
    7: "volume-up",
}
OK, E_UNSUPPORTED, E_UNAVAILABLE, E_RATE = 0, 1, 2, 3
RATE_LIMIT, RATE_WINDOW = 10, 1.0
MAX_CLIENTS = 4
RELATIVE_HELPER = Path("deckbridge/runtime/native/deckbridge-media-keys.exe")
HELPER_LIMIT = 1024 * 1024


def helper_path(data: Path) -> Path:
    return data / RELATIVE_HELPER


def installed_helper(data: Path, state: Path) -> Path:
    return installed_artifact(helper_path(data), state, HELPER_LIMIT)


def spawn_helper(config: Config, *, data: Path, state: Path) -> str:
    """Start the hash-verified helper detached; it exits together with StreamDeck.exe."""
    if not config.windows_media_keys:
        return "disabled"
    try:
        helper = installed_helper(data, state)
    except (OSError, ValueError, RuntimeError):
        return "unavailable"
    env = dict(os.environ, WINEPREFIX=str(config.prefix), WINEARCH="win64", WINEDEBUG="-all")
    env["WINEDLLOVERRIDES"] = "winemenubuilder.exe=d"
    try:
        subprocess.Popen(  # noqa: S603 - configured Wine and the owned helper, no arguments
            [str(config.wine), str(helper)],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except OSError:
        return "unavailable"
    return "started"


@asynccontextmanager
async def endpoint_server(prefix: Path, helper: Path, media, *, port=PORT, clock=monotonic):
    stats = {"commands": 0, "failed": 0, "rejected": 0, "rate_limited": 0, "error": ""}
    hints = PeerHints()
    recent = deque()
    clients: set[asyncio.StreamWriter] = set()
    helper = await asyncio.to_thread(helper.resolve, strict=True)

    async def reply(writer, status):
        writer.write(REPLY.pack(MAGIC, status))
        await writer.drain()

    async def handle(reader, writer):
        try:
            if len(clients) >= MAX_CLIENTS:
                stats["rejected"] += 1
                return
            clients.add(writer)
            address = writer.get_extra_info("peername")
            local = writer.get_extra_info("sockname")[1]
            allowed = await asyncio.to_thread(
                authorized_peer, prefix, helper, address, local, hints=hints
            )
            if not allowed:
                stats["rejected"] += 1
                return
            while True:
                magic, number, reserved = FRAME.unpack(await reader.readexactly(FRAME.size))
                if magic != MAGIC or reserved:
                    stats["rejected"] += 1
                    return
                command = COMMANDS.get(number)
                if command is None:
                    await reply(writer, E_UNSUPPORTED)
                    continue
                now = clock()
                while recent and now - recent[0] >= RATE_WINDOW:
                    recent.popleft()
                if len(recent) >= RATE_LIMIT:
                    stats["rate_limited"] += 1
                    await reply(writer, E_RATE)
                    continue
                recent.append(now)
                try:
                    await media.control(command)
                except BridgeError as error:
                    stats["failed"] += 1
                    stats["error"] = error.code  # Fixed code; no player names or metadata.
                    await reply(writer, E_UNAVAILABLE)
                    continue
                except TimeoutError:
                    stats["failed"] += 1
                    stats["error"] = "media_timeout_outcome_unknown"
                    await reply(writer, E_UNAVAILABLE)
                    continue
                stats["commands"] += 1
                stats["error"] = ""
                await reply(writer, OK)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            clients.discard(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    server = await asyncio.start_server(handle, "127.0.0.1", port, limit=64)
    try:
        async with server:
            yield server.sockets[0].getsockname()[1], stats
    finally:
        for writer in tuple(clients):
            writer.close()


async def run(config: Config, status: dict, *, devices=None, media=None) -> None:
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "deckbridge"
    dispatcher = Dispatcher(
        media or MprisBackend(), SystemVolume(devices) if devices is not None else None
    )
    try:
        helper = await asyncio.to_thread(installed_helper, data, state)
        async with endpoint_server(config.prefix, helper, dispatcher) as (_, stats):
            status.update(listening=True, error="", transport=stats)
            await asyncio.Event().wait()  # Runs until the daemon cancels it.
    except (OSError, RuntimeError, ValueError):
        status.update(listening=False, error="media_keys_unavailable")
    finally:
        status["listening"] = False
