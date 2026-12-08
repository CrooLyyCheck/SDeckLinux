#!/usr/bin/env python3
"""Replace missing Tahoma in this installer's own Wine window metrics.

Uses an already installed font. No downloads, host settings, or executable edits.
"""

import os
import pathlib
import re
import subprocess
import sys

prefix = pathlib.Path(os.environ["WINEPREFIX"])
if (
    os.geteuid() == 0
    or (prefix / ".streamdeck-installer-owned").read_text().strip()
    != f"streamdeck-wine installer v1:{os.getuid()}"
):
    raise SystemExit("Not an installer-owned user prefix")
font = "Liberation Sans"
actual = subprocess.check_output(["fc-match", font, "--format=%{family}"], text=True)
if font not in actual.split(","):
    raise SystemExit("Liberation Sans is not installed; no settings changed")
key = r"HKCU\Control Panel\Desktop\WindowMetrics"
backup = pathlib.Path(sys.argv[1]).absolute()
backup.parent.mkdir(parents=True, exist_ok=True)
if not backup.exists():
    subprocess.run(["wine", "reg", "export", key, str(backup)], check=True)
result = subprocess.check_output(["wine", "reg", "query", key], text=True)
changes = 0
for name in ("CaptionFont", "IconFont", "MenuFont", "MessageFont", "SmCaptionFont", "StatusFont"):
    match = re.search(r"^\s*" + name + r"\s+REG_BINARY\s+([0-9A-Fa-f]+)", result, re.M)
    if not match:
        raise SystemExit(f"Missing font metric: {name}")
    data = bytearray.fromhex(match[1])
    if len(data) != 92:
        raise SystemExit(f"Unexpected LOGFONTW length: {len(data)}")
    previous = bytes(data[28:]).decode("utf-16le").split("\0", 1)[0]
    if previous == font:
        continue
    if previous != "Tahoma":
        print(f"Preserved custom {name}: {previous}")
        continue
    data[28:] = (font + "\0").encode("utf-16le").ljust(64, b"\0")
    subprocess.run(
        ["wine", "reg", "add", key, "/v", name, "/t", "REG_BINARY", "/d", data.hex(), "/f"],
        check=True,
    )
    print(f"{name}: {previous} -> {font}")
    changes += 1
print(
    f"{changes} metrics changed. Original values backed up to {backup}. "
    "Restart only this Wine prefix before testing."
)
