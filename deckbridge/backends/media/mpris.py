"""MPRIS player selection and transport commands on the user session bus.

Players are discovered as ``org.mpris.MediaPlayer2.*`` names and controlled
through the standard ``org.mpris.MediaPlayer2.Player`` interface with the
existing ``busctl`` tool, so the core keeps its standard-library runtime.

Exactly one player receives a command, chosen in this order: Playing, Paused,
Stopped; ties keep the bus-name order. A browser and its desktop integration can
both publish the same media, so broadcasting a toggle would cancel itself out.
A player whose capability flag forbids the command is skipped. Metadata
(titles, URLs) is never read into results, logs or errors.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass

from ...protocol import BridgeError

PREFIX = "org.mpris.MediaPlayer2."
PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
BUSCTL = "/usr/bin/busctl"
TIMEOUT = 2.0
OUTPUT_LIMIT = 256 * 1024
MAX_PLAYERS = 16
STATUS_ORDER = {"Playing": 0, "Paused": 1, "Stopped": 2}
COMMANDS = {
    "play-pause": ("PlayPause", ("CanPause", "CanPlay")),
    "next": ("Next", ("CanGoNext",)),
    "previous": ("Previous", ("CanGoPrevious",)),
    "stop": ("Stop", ()),
}


@dataclass(frozen=True)
class Player:
    name: str
    status: str
    can_control: bool
    capabilities: frozenset[str]

    def allows(self, command: str) -> bool:
        _, flags = COMMANDS[command]
        return self.can_control and (not flags or any(f in self.capabilities for f in flags))


async def busctl(*arguments: str) -> bytes:
    process = await asyncio.create_subprocess_exec(
        BUSCTL,
        "--user",
        "--json=short",
        *arguments,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(TIMEOUT):
            output = b""
            while len(output) <= OUTPUT_LIMIT:
                chunk = await process.stdout.read(OUTPUT_LIMIT + 1 - len(output))
                if not chunk:
                    break
                output += chunk
            if len(output) > OUTPUT_LIMIT:
                process.kill()
            code = await process.wait()
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if len(output) > OUTPUT_LIMIT:
        raise BridgeError("media_reply_oversized")
    if code:
        raise BridgeError("media_player_unavailable")
    return output


class MprisBackend:
    def __init__(self, runner=busctl):
        self._run = runner
        self._lock = asyncio.Lock()

    async def players(self) -> list[Player]:
        try:
            reply = json.loads(
                await self._run(
                    "call",
                    "org.freedesktop.DBus",
                    "/org/freedesktop/DBus",
                    "org.freedesktop.DBus",
                    "ListNames",
                )
            )
            names = reply["data"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            raise BridgeError("media_bus_unavailable") from None
        if not isinstance(names, list):
            raise BridgeError("media_bus_unavailable")
        candidates = sorted(
            n for n in names if isinstance(n, str) and n.startswith(PREFIX) and len(n) <= 255
        )[:MAX_PLAYERS]
        found = []
        for name in candidates:
            try:
                found.append(await self._player(name))
            except (BridgeError, TimeoutError):
                continue  # Players can exit between discovery and inspection.
        return found

    async def _player(self, name: str) -> Player:
        try:
            reply = json.loads(
                await self._run(
                    "call", name, PATH, "org.freedesktop.DBus.Properties", "GetAll", "s", PLAYER
                )
            )
            values = reply["data"][0]
            properties = {
                key: values[key]["data"]
                for key in (
                    "PlaybackStatus",
                    "CanControl",
                    *{f for _, fs in COMMANDS.values() for f in fs},
                )
                if key in values
            }
        except (ValueError, KeyError, IndexError, TypeError):
            raise BridgeError("media_player_unavailable") from None
        status = properties.get("PlaybackStatus")
        if status not in STATUS_ORDER:
            raise BridgeError("media_player_unavailable")
        return Player(
            name,
            status,
            properties.get("CanControl") is True,
            frozenset(k for k, v in properties.items() if k.startswith("Can") and v is True),
        )

    @staticmethod
    def select(players: list[Player], command: str) -> Player | None:
        usable = [p for p in players if p.allows(command)]
        return min(usable, key=lambda p: STATUS_ORDER[p.status], default=None)

    async def control(self, command: str) -> str:
        """Send one command to one selected player; return its prior status."""
        if command not in COMMANDS:
            raise BridgeError("unsupported_media_command")
        async with self._lock:  # Serialize toggles so repeats are not reordered.
            player = self.select(await self.players(), command)
            if player is None:
                raise BridgeError("media_player_not_found")
            await self._run("call", player.name, PATH, PLAYER, COMMANDS[command][0])
            return player.status
