#!/usr/bin/env python3
"""Named, user-facing feature switches mapped onto the private DeckBridge configuration.

The installer wizard offers checkboxes instead of TOML editing. Each feature sets its
own switch and the audio permissions it needs. Other content, comments and unrelated
keys are preserved; the edited text must parse, keep every requested value and pass
DeckBridge's own validation before it replaces the configuration. The previous file
is kept as a private backup. Disabling a feature turns off its switch only; audio
permissions granted earlier stay as they are.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deckbridge.config import load  # noqa: E402

CONFIG_LIMIT = 65536
Setting = tuple[str, str]


@dataclass(frozen=True)
class Feature:
    toggles: tuple[Setting, ...]
    requires: tuple[Setting, ...] = ()
    implies: tuple[str, ...] = ()


FEATURES = {
    # Elgato Volume Controller: per-application and system volume (Audio Router service).
    "volume-controller": Feature(
        toggles=(("compat.volume_controller", "enabled"),),
        requires=(("audio", "enabled"), ("audio", "allow_write"), ("audio", "allow_system_write")),
    ),
    # Input/Output Device Control through the shared Core Audio bridge.
    "device-control": Feature(
        toggles=(("compat.windows.core_audio", "enabled"),),
        requires=(
            ("audio", "enabled"),
            ("audio", "allow_output_write"),
            ("audio", "allow_input_write"),
        ),
    ),
    # Audio Switcher: change the native default output.
    "audio-switcher": Feature(
        toggles=(("compat.windows.core_audio", "default_output"),),
        requires=(("audio", "enabled"), ("audio", "allow_default_output_write")),
        implies=("device-control",),
    ),
    # System plugin Multimedia keys; volume keys need the native output permission.
    "media-keys": Feature(
        toggles=(("compat.windows.media_keys", "enabled"),),
        requires=(("audio", "enabled"), ("audio", "allow_output_write")),
    ),
}
HEADER = re.compile(r"^\s*\[\s*([A-Za-z0-9_.-]+)\s*\]\s*(?:#.*)?$")


def normalize(names: set[str]) -> set[str]:
    unknown = names - FEATURES.keys()
    if unknown:
        raise ValueError("Unknown feature: " + ", ".join(sorted(unknown)))
    result = set(names)
    for name in names:
        result.update(FEATURES[name].implies)
    return result


def parse(value: str) -> set[str]:
    if value.strip() == "none":
        return set()
    return normalize({item.strip() for item in value.split(",") if item.strip()})


def lookup(data: dict, section: str, key: str) -> object:
    for part in section.split("."):
        data = data.get(part, {}) if isinstance(data, dict) else {}
    return data.get(key) if isinstance(data, dict) else None


def enabled(text: str) -> set[str]:
    data = tomllib.loads(text)
    return {
        name
        for name, feature in FEATURES.items()
        if all(lookup(data, section, key) is True for section, key in feature.toggles)
    }


def set_value(lines: list[str], section: str, key: str, value: bool) -> None:
    rendered = f"{key} = {'true' if value else 'false'}"
    start = next(
        (i for i, line in enumerate(lines) if (m := HEADER.match(line)) and m[1] == section),
        None,
    )
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([f"[{section}]", rendered])
        return
    end = next(
        (j for j in range(start + 1, len(lines)) if lines[j].lstrip().startswith("[")),
        len(lines),
    )
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for j in range(start + 1, end):
        if pattern.match(lines[j]):
            lines[j] = rendered
            return
    insert = end
    while insert > start + 1 and not lines[insert - 1].strip():
        insert -= 1
    lines.insert(insert, rendered)


def apply(text: str, wanted: set[str]) -> str:
    """Return configuration text with exactly the wanted features switched on."""
    wanted = normalize(wanted)
    values: dict[Setting, bool] = {}
    for feature in FEATURES.values():
        for setting in feature.toggles:
            values.setdefault(setting, False)
    for name in wanted:
        for setting in FEATURES[name].toggles + FEATURES[name].requires:
            values[setting] = True
    original = tomllib.loads(text)
    lines = text.splitlines()
    for (section, key), value in values.items():
        # Every switch defaults to off: a missing key needs no explicit false.
        if value or lookup(original, section, key) is not None:
            set_value(lines, section, key, value)
    result = "\n".join(lines) + "\n"
    data = tomllib.loads(result)
    for (section, key), value in values.items():
        current = lookup(data, section, key)
        if not (current is True if value else current is None or current is False):
            raise ValueError("Configuration layout not understood; preserving it unchanged")
    return result


def configure(path: Path, wanted: set[str], backups: Path) -> bool:
    """Apply features to the private configuration; True when it changed."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Configuration is missing or a symlink; preserving it")
    original = path.read_bytes()
    if len(original) > CONFIG_LIMIT:
        raise ValueError("Oversized configuration; preserving it")
    updated = apply(original.decode(), wanted)
    if updated.encode() == original:
        return False
    fd, temporary = tempfile.mkstemp(prefix=".config-", suffix=".toml", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(updated)
        os.chmod(temporary, 0o600)
        load(Path(temporary))
        backups.mkdir(parents=True, exist_ok=True, mode=0o700)
        backup = backups / f"config-before-features-{time.strftime('%Y%m%d-%H%M%S')}.toml"
        with open(backup, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as copy:
            copy.write(original)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true", help="Print enabled features, one per line")
    args = parser.parse_args()
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    path = config / "deckbridge/config.toml"
    if args.show:
        if path.is_file() and not path.is_symlink():
            try:
                names = enabled(path.read_text())
            except (OSError, tomllib.TOMLDecodeError):
                return 1
            for name in sorted(names):
                print(name)
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
