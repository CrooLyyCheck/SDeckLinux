#!/usr/bin/env python3
"""QtWebEngine renames the main Linux thread to CrBrowserMain: inspect argv too."""

import os
import pathlib
import re

found = False
for proc in pathlib.Path("/proc").glob("[0-9]*"):
    try:
        if proc.stat().st_uid != os.getuid():
            continue
        argv = (proc / "cmdline").read_bytes().split(b"\0")
        name = (proc / "comm").read_text().strip()
        first = argv[0].decode(errors="replace") if argv else ""
        if not re.search(r"(?i)(?:^|[/\\])StreamDeck\.exe$", first) and name not in (
            "StreamDeck.exe",
            "CrBrowserMain",
        ):
            continue
        status = (proc / "status").read_text()
        state = next(line for line in status.splitlines() if line.startswith("State:"))
        # Empty argv + a renamed zombie cannot be tied to a prefix; report that limit.
        print(
            f"PID={proc.name} name={name} {state}; argv0={first or 'unavailable (possibly zombie)'}"
        )
        found = True
    except OSError:
        pass
if not found:
    print("No StreamDeck.exe / CrBrowserMain process found for the current user.")
