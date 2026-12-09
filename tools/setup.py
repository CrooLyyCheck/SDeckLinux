#!/usr/bin/env python3
"""Standard installation: detect the Wine app and install SDeckLinux with its defaults."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deckbridge.config import load  # noqa: E402
from deckbridge.protocol import BridgeError  # noqa: E402
from tools import features as feature_switches  # noqa: E402

# A packaged build (the AppImage) ships its runtime dependencies and native helpers
# prepared in advance, listed with their SHA256 here; nothing is built or fetched.
PREBUILT = ROOT / "prebuilt.json"
NATIVE_FILES = {
    "native-core-audio": (
        ".local/native/deckbridge-core-audio.dll",
        ".local/native/core-audio-bootstrap.node",
        ".local/native/core-audio-bootstrap.manifest",
    ),
    "native-media-keys": (".local/native/deckbridge-media-keys.exe",),
}


def prebuilt_files() -> set[str] | None:
    """Verified prebuilt file list, or None for a source checkout."""
    if not PREBUILT.is_file():
        return None
    files = json.loads(PREBUILT.read_text())["files"]
    for name, expected in files.items():
        path = ROOT / name
        if (
            ".." in Path(name).parts
            or path.is_symlink()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise RuntimeError("This package is damaged: a prebuilt file does not match.")
    return set(files)


def setup(mode: str | None = None, features: set[str] | None = None) -> int:
    if os.getuid() == 0 or sys.version_info < (3, 11):
        print("Use Python 3.11 or newer as your desktop user; do not run as root.", file=sys.stderr)
        return 1
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    prefix = data / "streamdeck-wine/prefix"
    marker = prefix / ".streamdeck-installer-owned"
    launcher = Path.home() / ".local/bin/streamdeck-wine"
    try:
        if (
            not marker.is_file()
            or marker.is_symlink()
            or marker.read_text().strip() != f"streamdeck-wine installer v1:{os.getuid()}"
            or not (prefix / "drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe").is_file()
            or not launcher.is_file()
            or not stat.S_ISREG(launcher.lstat().st_mode)
            or launcher.stat().st_uid != os.getuid()
            or not os.access(launcher, os.X_OK)
        ):
            raise RuntimeError(
                "Install the official Stream Deck with the supported streamdeck-wine "
                "installer first. See docs/USAGE.md."
            )
        print("Installing SDeckLinux, including menu integration and built-in Wine fixes...")
        print("The default Wine mode uses software rendering with the renderer sandbox off.")
        prebuilt = prebuilt_files()
        if prebuilt is None:
            subprocess.run(["make", "setup"], cwd=ROOT, check=True, timeout=600)  # noqa: S603,S607
        config_path = (
            Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
            / "deckbridge/config.toml"
        )
        install_command = [
            sys.executable,
            str(ROOT / "tools/install.py"),
            "--prefix",
            str(prefix),
            "--apply",
        ]
        if mode is not None:
            install_command.extend(["--webview-mode", mode])
        if features is not None:
            if not config_path.exists():
                # First installation: let the installer create the default private config.
                subprocess.run(install_command, cwd=ROOT, check=True, timeout=180)  # noqa: S603
            state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
            changed = feature_switches.configure(
                config_path, features, state / "deckbridge/backups"
            )
            names = ", ".join(sorted(features)) or "none"
            print(("Features set: " if changed else "Features unchanged: ") + names)
        if config_path.exists():
            current = load(config_path)
            targets = [
                target
                for enabled, target in (
                    (current.windows_core_audio, "native-core-audio"),
                    (current.windows_media_keys, "native-media-keys"),
                )
                if enabled
            ]
            if prebuilt is not None:
                if any(name not in prebuilt for target in targets for name in NATIVE_FILES[target]):
                    raise RuntimeError("This package has no native helpers for these features.")
                targets = []
            if targets:
                subprocess.run(  # noqa: S603 - pinned, isolated compiler; no system installation
                    [sys.executable, str(ROOT / "tools/prepare_native.py")],
                    cwd=ROOT,
                    check=True,
                    timeout=180,
                )
            for target in targets:
                subprocess.run(  # noqa: S603 - optional source build, fixed target
                    ["/usr/bin/make", target], cwd=ROOT, check=True, timeout=120
                )
        subprocess.run(install_command, cwd=ROOT, check=True, timeout=180)  # noqa: S603
        print(
            "Installed. Quit any running Stream Deck, then open Stream Deck (Wine) from the menu."
        )
        return 0
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError, BridgeError) as exc:
        message = (
            str(exc)
            if isinstance(exc, RuntimeError | ValueError)
            else "Installation could not finish. See terminal output."
        )
        print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--webview-mode",
        choices=("compatible", "sandboxed"),
        help="Optional override; ordinary installation needs no mode selection",
    )
    parser.add_argument(
        "--features",
        type=feature_switches.parse,
        help="Comma-separated features to switch on, all others off, or 'none': "
        + ", ".join(name for name, item in feature_switches.FEATURES.items() if item.optional),
    )
    arguments = parser.parse_args()
    raise SystemExit(setup(arguments.webview_mode, arguments.features))
