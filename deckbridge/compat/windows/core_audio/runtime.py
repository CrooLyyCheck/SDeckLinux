"""Optional installed Core Audio service with exact owned-library validation."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from ....backends.audio.defaults import DefaultOutputBackend
from ....config import Config
from ..artifacts import installed_artifact
from .activation import library_path
from .transport import endpoint_server


def installed_library(data: Path, state: Path) -> Path:
    return installed_artifact(library_path(data), state, 4 * 1024 * 1024)


async def run(config: Config, backend, status: dict) -> None:
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "deckbridge"
    try:
        library = await asyncio.to_thread(installed_library, data, state)
        failed = asyncio.Event()
        defaults = (
            DefaultOutputBackend(
                backend,
                allow_write=config.audio.allow_default_output_write,
                allowed_targets=config.audio.allowed_default_outputs,
            )
            if config.windows_default_output
            else None
        )
        async with endpoint_server(
            config.prefix, library, backend, on_failure=failed.set, defaults=defaults
        ) as (
            _,
            stats,
        ):
            status.update(listening=True, error="", transport=stats)
            await failed.wait()
            status["error"] = "core_audio_monitor_failed"
    except (OSError, RuntimeError, ValueError):
        status.update(listening=False, error="core_audio_unavailable")
    finally:
        status["listening"] = False
