"""Windows media/volume key semantics mapped onto reusable native backends.

Transport keys go to one MPRIS player. Volume keys follow Windows behavior on
the current native default output: two percentage points per press, the device's
channel balance preserved, volume changes unmuting the device and Mute toggling.
Writes go through the device backend, so its ``allow_output_write`` gate,
identity revalidation and verified readback apply; nothing targets a
late-resolved ``@DEFAULT_SINK@``.
"""

from __future__ import annotations

from ....protocol import BridgeError

TRANSPORT = frozenset({"play-pause", "next", "previous", "stop"})
VOLUME = frozenset({"volume-mute", "volume-down", "volume-up"})
STEP = 0.02  # Windows changes the endpoint by 2 points per VK_VOLUME_UP/DOWN press.


class SystemVolume:
    def __init__(self, devices):
        self.devices = devices

    async def control(self, command: str) -> None:
        default = next(
            (
                d
                for d in await self.devices.inventory()
                if d.direction == "output" and d.default and not d.monitor
            ),
            None,
        )
        if default is None:
            raise BridgeError("audio_device_gone")
        if command == "volume-mute":
            await self.devices.set_target(default.id, mute=not default.mute, require_default=True)
            return
        current = default.volume
        if command == "volume-up":
            # Like Windows, never raise an over-amplified device further, and never lower it.
            target = current if current >= 1 else min(1.0, round(current + STEP, 4))
        else:
            target = max(0.0, round(min(current, 1.0) - STEP, 4))
        if target != current:
            await self.devices.set_target(default.id, volume=target, require_default=True)
        if default.mute:
            await self.devices.set_target(default.id, mute=False, require_default=True)


class Dispatcher:
    """Route a fixed command name to its backend; unavailable paths fail explicitly."""

    def __init__(self, media, volume=None):
        self.media, self.volume = media, volume

    async def control(self, command: str) -> None:
        if command in TRANSPORT:
            await self.media.control(command)
        elif command in VOLUME:
            if self.volume is None:
                raise BridgeError("audio_disabled")
            await self.volume.control(command)
        else:
            raise BridgeError("unsupported_media_command")
