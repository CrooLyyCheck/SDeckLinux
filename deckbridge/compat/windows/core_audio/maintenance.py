"""Restore owned COM activation after Wine prefix maintenance.

The first Wine start after a Wine package update runs ``wineboot --update``.
Wine then re-registers its built-in DLLs, which returns the MMDeviceEnumerator
``InprocServer32`` value to ``mmdevapi.dll``. The original Volume Controller
addon keeps working, but silently uses stock Wine endpoint volume, whose setters
are unimplemented. Rolling distributions update Wine often, so this happens
outside DeckBridge's control.

Before an ordinary DeckBridge launch, a pending prefix update is performed
explicitly, before Stream Deck starts. Only the installer-authorized
transition is repeated: an *applied* record whose current value is the exact
recorded stock registration. First activation, user-modified registrations and
disabled features remain installer decisions. Detection reads the prefix's own
registry file and update timestamp without starting Wine.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from ....config import Config
from .. import registry
from . import activation, policy_activation
from .runtime import installed_library

REGISTRY_LIMIT = 16 * 1024 * 1024
MANIFEST_LIMIT = 1024 * 1024
UPDATE_TIMEOUT = 300
UNRECOGNIZED = "\x00"  # REG_SZ text in a Wine hive cannot contain NUL.
# Status codes are fixed; no paths, registry values or subprocess output are reported.
STATUSES = (
    "disabled",
    "not-installed",
    "current",
    "repaired",
    "preserved",
    "unavailable",
    "update-failed",
)


def _escape(key: str) -> str:
    return key.split("\\", 1)[1].replace("\\", "\\\\") if key.startswith("HKLM\\") else ""


def _unescape(raw: str) -> str | None:
    """Decode the subset of Wine's quoted-string escapes relevant to paths."""
    out, index = [], 0
    while index < len(raw):
        char = raw[index]
        if char == "\\":
            if index + 1 >= len(raw) or raw[index + 1] not in '\\"':
                return None  # Other escapes never occur in the recognized values.
            out.append(raw[index + 1])
            index += 2
            continue
        if char == '"':
            return None
        out.append(char)
        index += 1
    return "".join(out)


def _read_private(path: Path, limit: int) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError("Unsafe file ownership")
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError("File exceeds bound")
    return content


def default_value(prefix: Path, key: str) -> tuple[bool, str | None]:
    """Return (key present, unescaped default string) from the on-disk Machine hive.

    The hive only reflects what wineserver has already flushed; callers use this
    for read-only detection and let the Wine registry tool confirm before writing.
    """
    section = "[" + _escape(key) + "]"
    if section == "[]":
        raise ValueError("Unsupported registry hive")
    text = _read_private(prefix / "system.reg", REGISTRY_LIMIT).decode("utf-8", "replace")
    present, value, inside = False, None, False
    for line in text.splitlines():
        if line.startswith("["):
            header = line.split("]", 1)[0] + "]"
            inside = header.casefold() == section.casefold()
            if inside:
                if present:
                    raise ValueError("Duplicate registry key")
                present = True
            continue
        if inside and line.startswith("@="):
            match = re.fullmatch(r'@="(.*)"', line)
            value = _unescape(match.group(1)) if match else None
            if value is None:
                return True, UNRECOGNIZED  # Other value types/escapes are never ours.
    return present, value


def registration_state(prefix: Path, data: Path) -> str:
    """Classify the MMDeviceEnumerator registration without starting Wine."""
    try:
        present, value = default_value(prefix, activation.KEY)
    except (OSError, ValueError):
        return "unknown"
    if not present or value is None:
        return "absent"
    if value == activation.desired(data)["default"]:
        return "deckbridge"
    if value.replace("/", "\\").casefold() in {
        activation.NATIVE_DEFAULT.casefold(),
        "mmdevapi.dll",
    }:
        return "wine"
    return "other"


def update_pending(prefix: Path, wine: Path) -> bool | None:
    """Mirror wineboot's timestamp rule; ``None`` means the Wine layout is unknown."""
    try:
        stamp = _read_private(prefix / ".update-timestamp", 64).decode("ascii").strip()
    except FileNotFoundError:
        return True
    except (OSError, ValueError, UnicodeError):
        return None
    if stamp == "disable":
        return False
    try:
        mtime = int((wine.parent.parent / "share/wine/wine.inf").stat().st_mtime)
    except OSError:
        return None
    return stamp != str(mtime)


def run_update(prefix: Path, wine: Path) -> bool:
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEARCH="win64", WINEDEBUG="-all")
    env["WINEDLLOVERRIDES"] = "winemenubuilder.exe=d"
    try:
        result = subprocess.run(  # noqa: S603 - configured Wine, fixed arguments
            [str(wine), "wineboot", "--update"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=UPDATE_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _atomic(path: Path, content: bytes) -> None:
    if path.is_symlink():
        raise RuntimeError("Refusing destination symlink")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".deckbridge-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _backup(state: Path, kind: str, content: bytes) -> None:
    # Same content-addressed private layout as the installer's registry backups.
    path = state / "backups" / (kind + "-" + hashlib.sha256(content).hexdigest())
    if path.is_symlink() or (path.exists() and path.read_bytes() != content):
        raise RuntimeError("Existing integration backup is modified; preserving it")
    if not path.exists():
        _atomic(path, content)
    if path.read_bytes() != content:
        raise RuntimeError("Integration backup verification failed")


def repair_before_launch(config: Config, *, data: Path, state: Path) -> str:
    """Return one of ``STATUSES``; never raises for expected local failures."""
    if not config.windows_core_audio:
        return "disabled"
    manifest_path = state / "install.json"
    try:
        manifest = json.loads(_read_private(manifest_path, MANIFEST_LIMIT))
        record = manifest.get(activation.MANAGED) if isinstance(manifest, dict) else None
        if not isinstance(record, dict) or record.get("phase") not in ("applied", "pending"):
            return "not-installed"
        installed_library(data, state)  # Never register a missing or altered library.
        if not registry.owned_prefix(config.prefix, data):
            return "unavailable"
    except (OSError, ValueError, RuntimeError):
        return "unavailable"

    pending = update_pending(config.prefix, config.wine)
    if pending:
        if not run_update(config.prefix, config.wine):
            return "update-failed"
    else:
        current = registration_state(config.prefix, data)
        policy_record = manifest.get(policy_activation.MANAGED)
        policy_missing = False
        if config.windows_default_output and isinstance(policy_record, dict):
            try:
                present, value = default_value(config.prefix, policy_activation.KEY)
                policy_missing = not present or value is None
            except (OSError, ValueError):
                policy_missing = False
        if current == "deckbridge" and not policy_missing:
            return "current"
        if current in ("other", "unknown"):
            return "preserved"  # Never take over a registration the installer did not record.

    def save() -> None:
        _atomic(manifest_path, json.dumps(manifest, indent=2).encode())

    def backup(kind: str, content: bytes) -> None:
        _backup(state, kind, content)

    wanted = activation.desired(data)["default"]
    try:
        # The hive on disk may lag behind wineserver: confirm through Wine itself,
        # after a private registry snapshot, as the installer does.
        registry.snapshot(config.prefix, backup)
        before = activation.query(config.prefix, "default")
        activation.synchronize(config.prefix, data, True, manifest, save, backup)
        if config.windows_default_output and isinstance(
            manifest.get(policy_activation.MANAGED), dict
        ):
            policy_activation.synchronize(
                config.prefix, data, True, manifest, save, backup, shared_enabled=True
            )
        after = activation.query(config.prefix, "default")
    except (OSError, ValueError, RuntimeError):
        return "unavailable"
    if after != wanted:
        return "preserved"
    return "current" if before == wanted else "repaired"
