"""Attribute loopback TCP peers to Wine processes of the owned prefix.

Shared by native Windows-side components: the kernel socket inode must belong
to a same-UID process whose ``WINEPREFIX`` is the exact prefix and which maps the
exact owned PE file. This is process attribution, not a sandbox against code
already running as the same user.
"""

from __future__ import annotations

import os
import re
import threading
from collections import deque
from pathlib import Path


class PeerHints:
    """Bounded candidate ordering, never a cache of authorization decisions."""

    def __init__(self):
        self._pids = deque(maxlen=16)
        self._lock = threading.Lock()

    def candidates(self, proc_root: Path):
        with self._lock:
            known = tuple(self._pids)
        for pid in known:
            yield proc_root / pid
        for proc in proc_root.glob("[0-9]*"):
            if proc.name not in known:
                yield proc

    def remember(self, pid: str):
        with self._lock:
            if pid in self._pids:
                self._pids.remove(pid)
            self._pids.appendleft(pid)


def authorized_peer(
    prefix: Path,
    library: Path,
    address: tuple,
    port: int,
    proc_root: Path = Path("/proc"),
    *,
    hints: PeerHints | None = None,
) -> bool:
    if address[0] != "127.0.0.1" or library.is_symlink():
        return False
    info = library.stat()
    if info.st_uid != os.getuid():
        return False
    inodes = set()
    for line in (proc_root / "net/tcp").read_text().splitlines()[1:]:
        fields = line.split()
        if (
            len(fields) >= 10
            and fields[1] == f"0100007F:{address[1]:04X}"
            and fields[2] == f"0100007F:{port:04X}"
            and fields[3] == "01"
            and fields[7] == str(os.getuid())
        ):
            inodes.add(f"socket:[{fields[9]}]")
    if not inodes:
        return False
    candidates = hints.candidates(proc_root) if hints is not None else proc_root.glob("[0-9]*")
    for proc in candidates:
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            if not any(str(fd.readlink()) in inodes for fd in (proc / "fd").iterdir()):
                continue
            env = dict(
                v.split(b"=", 1) for v in (proc / "environ").read_bytes().split(b"\0") if b"=" in v
            )
            if env.get(b"WINEPREFIX") != os.fsencode(prefix):
                continue
            for line in (proc / "maps").read_text().splitlines():
                fields = line.split(maxsplit=5)
                if len(fields) != 6 or not fields[4].isdigit() or int(fields[4]) != info.st_ino:
                    continue
                path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[5])
                if path == str(library):
                    if hints is not None:
                        hints.remember(proc.name)
                    return True
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    return False
