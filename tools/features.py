#!/usr/bin/env python3
"""Switches for the translation layer, mapped onto the private DeckBridge configuration.

Two levels, both used by the installation wizard and the launcher:

- Features: user-facing segments grouped per plugin (Volume Controller, Audio
  Switcher, System plugin) or for the Stream Deck app itself. Switching one on sets
  its own keys and the audio permissions it needs; switching it off sets only its
  own keys back.
- Keys: every boolean configuration key, for the advanced view. Switching a key on
  also switches on what it depends on; switching it off also switches off the keys
  that depend on it, because DeckBridge refuses such a configuration.

Comments and unrelated keys are preserved. The edited text must parse, contain
every requested value and pass DeckBridge's own validation before it replaces the
configuration, and the previous file is kept as a private backup.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deckbridge.config import load  # noqa: E402

CONFIG_LIMIT = 65536
HEADER = re.compile(r"^\s*\[\s*([A-Za-z0-9_.-]+)\s*\]\s*(?:#.*)?$")


@dataclass(frozen=True)
class Key:
    section: str
    name: str
    default: bool
    title: str
    depends: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        return f"{self.section}.{self.name}"


def _keys(*entries: Key) -> dict[str, Key]:
    return {entry.id: entry for entry in entries}


AUDIO = "audio.enabled"
KEYS = _keys(
    Key("features", "deep_links", True, "Handle stream-deck:// links (Marketplace sign-in)"),
    Key("compat.sdeck.webview", "renderer_sandbox", False, "WebEngine renderer sandbox"),
    Key("compat.sdeck.webview", "software_rendering", True, "WebEngine software rendering"),
    Key("compat.windows.fonts", "enabled", True, "Wine Arial fallback to Liberation Sans"),
    Key("audio", "enabled", False, "Native audio backend (PipeWire)"),
    Key("audio", "allow_write", False, "Change application volume", (AUDIO,)),
    Key("audio", "allow_system_write", False, "Change system volume", (AUDIO,)),
    Key("audio", "allow_output_write", False, "Change output device volume/mute", (AUDIO,)),
    Key("audio", "allow_input_write", False, "Change input device volume/mute", (AUDIO,)),
    Key("audio", "allow_default_output_write", False, "Change the default output", (AUDIO,)),
    Key("compat.volume_controller", "enabled", False, "Audio Router service", (AUDIO,)),
    Key("compat.volume_controller", "hide_event_streams", True, "Hide event sound streams"),
    Key("compat.windows.core_audio", "enabled", False, "Windows Core Audio bridge", (AUDIO,)),
    Key(
        "compat.windows.core_audio",
        "default_output",
        False,
        "Default-output switching through Core Audio",
        ("compat.windows.core_audio.enabled",),
    ),
    Key("compat.windows.media_keys", "enabled", False, "Media-key bridge"),
)
GROUPS = {
    "app": "Stream Deck app",
    "volume-controller": "Elgato Volume Controller",
    "audio-switcher": "Audio Switcher",
    "system": "System plugin",
}


@dataclass(frozen=True)
class Feature:
    group: str
    title: str
    on: tuple[tuple[str, bool], ...]
    off: tuple[tuple[str, bool], ...]
    requires: tuple[str, ...] = ()
    implies: tuple[str, ...] = ()
    native: bool = False
    # Part of the installer checklist: --features sets all of these at once.
    optional: bool = True


def _switch(key: str) -> tuple[tuple[tuple[str, bool], ...], tuple[tuple[str, bool], ...]]:
    return ((key, True),), ((key, False),)


FEATURES = {
    "deep-links": Feature(
        "app", "Web links and Marketplace sign-in", *_switch("features.deep_links"), optional=False
    ),
    "webview-compatible": Feature(
        "app",
        "Plugin settings pages under Wine (software rendering, renderer sandbox off)",
        (("compat.sdeck.webview.renderer_sandbox", False),)
        + (("compat.sdeck.webview.software_rendering", True),),
        (("compat.sdeck.webview.renderer_sandbox", True),)
        + (("compat.sdeck.webview.software_rendering", False),),
        optional=False,
    ),
    "font-fallback": Feature(
        "app",
        "Readable select lists (Wine font fallback)",
        *_switch("compat.windows.fonts.enabled"),
        optional=False,
    ),
    "volume-controller": Feature(
        "volume-controller",
        "Application and system volume",
        *_switch("compat.volume_controller.enabled"),
        requires=(AUDIO, "audio.allow_write", "audio.allow_system_write"),
    ),
    "device-control": Feature(
        "volume-controller",
        "Output/Input Device Control",
        *_switch("compat.windows.core_audio.enabled"),
        requires=(AUDIO, "audio.allow_output_write", "audio.allow_input_write"),
        native=True,
    ),
    "audio-switcher": Feature(
        "audio-switcher",
        "Set the default output device",
        *_switch("compat.windows.core_audio.default_output"),
        requires=(AUDIO, "audio.allow_default_output_write"),
        implies=("device-control",),
        native=True,
    ),
    "media-keys": Feature(
        "system",
        "Multimedia keys: players and volume",
        *_switch("compat.windows.media_keys.enabled"),
        requires=(AUDIO, "audio.allow_output_write"),
        native=True,
    ),
}


def normalize(names: Iterable[str]) -> set[str]:
    names = set(names)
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
    return normalize(item.strip() for item in value.split(",") if item.strip())


def lookup(data: dict, key: str) -> object:
    section, name = KEYS[key].section, KEYS[key].name
    for part in section.split("."):
        data = data.get(part, {}) if isinstance(data, dict) else {}
    return data.get(name) if isinstance(data, dict) else None


def effective(data: dict, key: str) -> bool | None:
    """The key's value, its default when absent, or None for a non-boolean value."""
    value = lookup(data, key)
    if value is None:
        return KEYS[key].default
    return value if type(value) is bool else None


def describe(text: str) -> dict:
    data = tomllib.loads(text)
    keys = {key: effective(data, key) for key in KEYS}
    features = {
        name: all(keys[key] is value for key, value in feature.on)
        and all(keys[key] is True for key in feature.requires)
        for name, feature in FEATURES.items()
    }
    return {"features": features, "keys": keys}


def enabled(text: str) -> set[str]:
    return {name for name, on in describe(text)["features"].items() if on}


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


def render(text: str, values: dict[str, bool]) -> str:
    """Text with the given key values; keys already at that value stay untouched."""
    original = tomllib.loads(text)
    lines = text.splitlines()
    for key, value in values.items():
        if lookup(original, key) is not None or KEYS[key].default != value:
            set_value(lines, KEYS[key].section, KEYS[key].name, value)
    result = "\n".join(lines) + "\n"
    data = tomllib.loads(result)
    if any(effective(data, key) is not value for key, value in values.items()):
        raise ValueError("Configuration layout not understood; preserving it unchanged")
    return result


def feature_values(states: dict[str, bool]) -> dict[str, bool]:
    values: dict[str, bool] = {}
    for name, on in states.items():
        feature = FEATURES[name]
        for key, value in feature.on if on else feature.off:
            values[key] = value
    for name, on in states.items():
        if on:
            values.update(dict.fromkeys(FEATURES[name].requires, True))
    return values


def apply_states(text: str, states: dict[str, bool]) -> str:
    """Switch the named features on or off; every other feature stays as it is."""
    normalize(states)
    states = dict(states)
    for name in [name for name, on in states.items() if on]:
        states.update(dict.fromkeys(FEATURES[name].implies, True))
    return render(text, feature_values(states))


def apply(text: str, wanted: set[str]) -> str:
    """Exactly the wanted checklist features on; named app features on; others kept."""
    wanted = normalize(wanted)
    states = {name: name in wanted for name, feature in FEATURES.items() if feature.optional}
    states.update(dict.fromkeys(wanted, True))
    return apply_states(text, states)


def closure(changes: dict[str, bool]) -> dict[str, bool]:
    """Requested key values plus their consequences: dependencies on, dependents off."""
    unknown = set(changes) - KEYS.keys()
    if unknown:
        raise ValueError("Unknown key: " + ", ".join(sorted(unknown)))
    result = dict(changes)
    pending = list(changes.items())
    while pending:
        key, value = pending.pop()
        related = (
            KEYS[key].depends
            if value
            else [other for other, entry in KEYS.items() if key in entry.depends]
        )
        for other in related:
            if other not in result:
                result[other] = value
                pending.append((other, value))
            elif result[other] is not value:
                raise ValueError(f"Conflicting values for {other}")
    return result


def set_keys(text: str, changes: dict[str, bool]) -> str:
    return render(text, closure(changes))


def update(path: Path, transform: Callable[[str], str], backups: Path) -> bool:
    """Apply a text transformation to the private configuration; True when it changed."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Configuration is missing or a symlink; preserving it")
    original = path.read_bytes()
    if len(original) > CONFIG_LIMIT:
        raise ValueError("Oversized configuration; preserving it")
    updated = transform(original.decode())
    if updated.encode() == original:
        return False
    fd, temporary = tempfile.mkstemp(prefix=".config-", suffix=".toml", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(updated)
        os.chmod(temporary, 0o600)
        load(Path(temporary))
        backups.mkdir(parents=True, exist_ok=True, mode=0o700)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = backups / f"config-before-features-{stamp}-{time.monotonic_ns() % 10**6}.toml"
        with open(backup, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as copy:
            copy.write(original)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return True


def configure(path: Path, wanted: set[str], backups: Path) -> bool:
    return update(path, lambda text: apply(text, wanted), backups)


def paths() -> tuple[Path, Path]:
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    state = Path(os.environ.get("XDG_STATE_HOME") or home / ".local/state")
    return config / "deckbridge/config.toml", state / "deckbridge/backups"


def assignments(items: list[str], keys: bool) -> dict[str, bool]:
    result = {}
    for item in items:
        name, _, value = item.partition("=")
        if value not in {"on", "off", "true", "false"}:
            raise ValueError(f"Use NAME=on|off: {item}")
        result[name] = value in {"on", "true"}
    if keys:
        closure(result)
    else:
        normalize(result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true", help="Print enabled features, one per line")
    parser.add_argument("--json", action="store_true", help="Print features and keys as JSON")
    parser.add_argument("--set", nargs="+", metavar="FEATURE=on|off", default=[])
    parser.add_argument("--set-key", nargs="+", metavar="KEY=true|false", default=[])
    args = parser.parse_args(argv)
    path, backups = paths()
    try:
        if args.set or args.set_key:
            features = assignments(args.set, keys=False)
            keys = assignments(args.set_key, keys=True)
            changed = update(
                path, lambda text: set_keys(apply_states(text, features), keys), backups
            )
            print("Configuration changed." if changed else "Configuration unchanged.")
        if args.show or args.json:
            if not path.is_file() or path.is_symlink():
                return 1
            text = path.read_text()
            if args.json:
                print(json.dumps(describe(text), indent=2, sort_keys=True))
            else:
                for name in sorted(enabled(text)):
                    print(name)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as error:
        print(f"Feature change refused: {error}", file=sys.stderr)
        return 1
    if not (args.show or args.json or args.set or args.set_key):
        parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
