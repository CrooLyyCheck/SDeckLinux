"""Verify installer-owned native artifacts before Wine is allowed to load them."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

MANIFEST_LIMIT = 1024 * 1024


def installed_artifact(path: Path, state: Path, limit: int) -> Path:
    """Return ``path`` only if it is private and matches the install manifest hash."""
    manifest_path = state / "install.json"
    contents = {}
    for candidate, bound in ((path, limit), (manifest_path, MANIFEST_LIMIT)):
        fd = os.open(candidate, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or not 0 < info.st_size <= bound
            ):
                raise RuntimeError("Unsafe native runtime ownership")
            contents[candidate] = stream.read(bound + 1)
        if len(contents[candidate]) > bound:
            raise RuntimeError("Unsafe native runtime ownership")
    manifest = json.loads(contents[manifest_path])
    if (
        not isinstance(manifest, dict)
        or manifest.get("version") != 1
        or not isinstance(manifest.get("files"), dict)
        or hashlib.sha256(contents[path]).hexdigest() != manifest.get("files", {}).get(str(path))
    ):
        raise RuntimeError("Native runtime hash mismatch")
    return path
