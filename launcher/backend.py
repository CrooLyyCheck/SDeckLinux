"""State and commands behind the launcher window, without any Qt dependency.

Everything that changes the system runs as an explicit argument list (never a
shell) through the existing tools: installer/streamdeck-wine.sh for the Elgato
application, tools/setup.py and tools/features.py for DeckBridge. Reading state
only opens files; nothing here starts Wine.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer/streamdeck-wine.sh"
DEPENDENCIES = ROOT / "installer/scripts/system-dependencies.sh"
PROCESS_STATUS = ROOT / "installer/scripts/process-status.py"
SETUP = ROOT / "tools/setup.py"
FEATURE_TOOL = ROOT / "tools/features.py"
MARKER = "streamdeck-wine installer v1"
VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,6}")
SNAPSHOT = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9.]+")
UPDATE_SECTION = "[Software\\\\Elgato Systems GmbH\\\\StreamDeck]"
UPDATE_VALUE = '"background_check_for_update_disabled"="true"'
FILE_LIMIT = 1024 * 1024
REGISTRY_LIMIT = 64 * 1024 * 1024
TERMS_URL = "https://www.corsair.com/us/en/s/terms-of-use"
MENU_MARKER = "X-SDeckLinux-Launcher=true"


@dataclass(frozen=True)
class Paths:
    home: Path
    data: Path
    config: Path
    state: Path

    @classmethod
    def from_environment(cls, environ: dict[str, str] | None = None) -> Paths:
        environ = os.environ if environ is None else environ
        home = Path(environ.get("HOME") or Path.home())

        def xdg(name: str, default: str) -> Path:
            value = environ.get(name, "")
            return Path(value) if value.startswith("/") else home / default

        return cls(
            home,
            xdg("XDG_DATA_HOME", ".local/share"),
            xdg("XDG_CONFIG_HOME", ".config"),
            xdg("XDG_STATE_HOME", ".local/state"),
        )

    @property
    def base(self) -> Path:
        return self.data / "streamdeck-wine"

    @property
    def prefix(self) -> Path:
        return self.base / "prefix"

    @property
    def app(self) -> Path:
        return self.prefix / "drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe"

    @property
    def bridge(self) -> Path:
        return self.home / ".local/bin/deckbridge"

    @property
    def bridge_config(self) -> Path:
        return self.config / "deckbridge/config.toml"

    @property
    def autostart(self) -> Path:
        return self.config / "autostart/streamdeck-wine.desktop"

    @property
    def menu_entry(self) -> Path:
        return self.data / "applications/sdecklinux-launcher.desktop"

    @property
    def logs(self) -> Path:
        return self.state / "streamdeck-wine/logs"


def read_small(path: Path, limit: int = FILE_LIMIT) -> str | None:
    """A regular file's text, or None when it is missing, a symlink or too large."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
            return None
        return path.read_text(errors="replace")
    except OSError:
        return None


@dataclass(frozen=True)
class AppState:
    owned: bool
    version: str | None
    update_check_disabled: bool
    bridge_installed: bool
    autostart: bool

    @property
    def installed(self) -> bool:
        return self.version is not None


def installed_version(paths: Paths) -> str | None:
    text = read_small(paths.base / "installed.json")
    if text is None or not paths.app.is_file():
        return None
    try:
        version = json.loads(text).get("ProductVersion", "")
    except (ValueError, AttributeError):
        return None
    return version if isinstance(version, str) and VERSION.fullmatch(version) else None


def owned(paths: Paths) -> bool:
    marker = read_small(paths.base / ".installer-owner")
    return marker is not None and marker.strip() == f"{MARKER}:{os.getuid()}"


def update_check_disabled(paths: Paths) -> bool:
    """Read user.reg directly: starting Wine just to read one value is too slow."""
    text = read_small(paths.prefix / "user.reg", REGISTRY_LIMIT)
    if text is None:
        return False
    section = False
    for line in text.splitlines():
        if line.startswith("["):
            section = line.split("]")[0] + "]" == UPDATE_SECTION
        elif section and line.strip() == UPDATE_VALUE:
            return True
    return False


def bridge_installed(paths: Paths) -> bool:
    try:
        info = paths.bridge.lstat()
    except OSError:
        return False
    return paths.bridge.is_file() and not paths.bridge.is_symlink() and info.st_uid == os.getuid()


def app_state(paths: Paths) -> AppState:
    return AppState(
        owned=owned(paths),
        version=installed_version(paths),
        update_check_disabled=update_check_disabled(paths),
        bridge_installed=bridge_installed(paths),
        autostart=paths.autostart.is_file(),
    )


def compare(left: str, right: str) -> int:
    a = tuple(int(part) for part in left.split("."))
    b = tuple(int(part) for part in right.split("."))
    return (a > b) - (a < b)


@dataclass(frozen=True)
class VersionEntry:
    version: str
    verified: bool
    channels: tuple[str, ...]


def json_tail(output: str) -> object:
    """The JSON object that ends a command's output, after its "[time] ..." log lines."""
    lines = output.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("{"):
            return json.loads("\n".join(lines[index:]))
    raise ValueError("No JSON in the command output")


def parse_versions(output: str) -> tuple[str, list[VersionEntry]]:
    data = json_tail(output)
    if not isinstance(data, dict) or not VERSION.fullmatch(str(data.get("default", ""))):
        raise ValueError("Unexpected version list")
    entries = []
    for item in data.get("versions", []):
        version = str(item.get("version", ""))
        if VERSION.fullmatch(version):
            channels = tuple(str(name)[:32] for name in item.get("channels", []))
            entries.append(VersionEntry(version, item.get("verified") is True, channels))
    return data["default"], entries


def parse_snapshots(output: str) -> list[tuple[str, str]]:
    result = []
    for line in output.splitlines():
        name, _, version = line.partition("\t")
        if SNAPSHOT.fullmatch(name) and VERSION.fullmatch(version):
            result.append((name, version))
    return sorted(result, reverse=True)


def parse_packages(output: str) -> list[str]:
    return [line.strip() for line in output.splitlines() if re.fullmatch(r"[a-z0-9.+_-]+", line)]


# Commands. Each returns an argument list for a subprocess; none uses a shell.


def installer(*arguments: str) -> list[str]:
    return ["bash", str(INSTALLER), *arguments]


def version_options(version: str, beta: bool) -> list[str]:
    if not VERSION.fullmatch(version):
        raise ValueError("Invalid version")
    return ["--version", version] + (["--beta"] if beta else [])


def license_command(version: str, beta: bool, output: Path) -> list[str]:
    return installer("license", str(output), *version_options(version, beta))


def install_command(version: str, beta: bool, upgrade: bool, workaround: bool) -> list[str]:
    command = installer("install", *version_options(version, beta))
    if upgrade:
        command.append("--upgrade")
    if workaround:
        command.append("--allow-firewall-workaround")
    return command


def restore_command(name: str) -> list[str]:
    if not SNAPSHOT.fullmatch(name):
        raise ValueError("Invalid snapshot name")
    return installer("restore-snapshot", name, "--yes")


def update_check_command(disabled: bool) -> list[str]:
    return installer("update-check", "disable" if disabled else "enable")


def autostart_command(enabled: bool) -> list[str]:
    return (
        installer("autostart-enable", "--approved") if enabled else installer("autostart-disable")
    )


def dependencies_list_command() -> list[str]:
    return ["bash", str(DEPENDENCIES), "--list"]


def dependencies_install_command() -> list[str]:
    # The package list was shown and approved in the launcher; pkexec asks for the password.
    return ["bash", str(DEPENDENCIES), "--yes"]


def setup_command() -> list[str]:
    return [sys.executable, str(SETUP)]


def launch_command(paths: Paths) -> list[str]:
    if bridge_installed(paths):
        return [str(paths.bridge), "streamdeck"]
    return installer("launch")


def diagnose_commands(paths: Paths) -> list[list[str]]:
    commands = [installer("diagnose")]
    if bridge_installed(paths):
        commands.append([str(paths.bridge), "diagnose"])
    return commands


def running(output: str) -> bool:
    return not output.startswith("No ")


# Translation-layer switches. tools/features.py is the single definition.


def feature_registry():
    sys.path.insert(0, str(ROOT))
    from tools import features

    return features


def read_config(paths: Paths) -> str | None:
    return read_small(paths.bridge_config, 65536)


def write_config(paths: Paths, original: str, updated: str) -> bool:
    """Replace the configuration if nobody changed it meanwhile (validated, backed up)."""
    features = feature_registry()

    def transform(text: str) -> str:
        if text != original:
            raise ValueError("The configuration changed meanwhile; reload and try again")
        return updated

    return features.update(paths.bridge_config, transform, paths.state / "deckbridge/backups")


# Menu entry for the AppImage itself.


def menu_entry(appimage: str, icon: str) -> str:
    if not appimage.startswith("/") or any(c in appimage for c in "\n\r\"'\\`$"):
        raise ValueError("Unsupported AppImage path")
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=SDeckLinux\n"
        "Comment=Install, update and run Stream Deck on Linux\n"
        f'Exec="{appimage}"\n'
        f"Icon={icon}\n"
        "Categories=Utility;\n"
        "Terminal=false\n"
        f"{MENU_MARKER}\n"
    )


def menu_entry_ours(paths: Paths) -> bool:
    text = read_small(paths.menu_entry)
    return text is not None and MENU_MARKER in text.splitlines()


def changed_items(before: dict[str, bool], after: dict[str, bool]) -> Iterable[str]:
    return sorted(name for name, value in after.items() if before.get(name) is not value)
