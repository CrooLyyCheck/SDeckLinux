#!/usr/bin/env python3
"""Validate MSI database metadata before executing it. No extraction or code execution."""

import json
import pathlib
import re
import subprocess
import sys

msi = pathlib.Path(sys.argv[1])
if msi.open("rb").read(8) != bytes.fromhex("d0cf11e0a1b11ae1"):
    raise SystemExit("Not an OLE/MSI file")
table = subprocess.check_output(["msiinfo", "export", str(msi), "Property"], text=True)
properties = dict(line.split("\t", 1) for line in table.splitlines()[3:] if "\t" in line)
summary = subprocess.check_output(["msiinfo", "suminfo", str(msi)], text=True)
version = properties.get("ProductVersion", "")
if version not in ("7.6.1", "7.6.1.23033"):
    raise SystemExit(f"Wrong MSI ProductVersion: {version!r}")
if "stream deck" not in properties.get("ProductName", "").lower():
    raise SystemExit("Wrong MSI ProductName")
if properties.get("Manufacturer") != "Corsair Memory, Inc.":
    raise SystemExit("Unexpected MSI manufacturer")
if not re.search(r"Template:.*(?:x64|Intel64)", summary, re.I):
    raise SystemExit("MSI is not x64")
if not re.fullmatch(r"\{[0-9A-Fa-f-]{36}\}", properties.get("ProductCode", "")):
    raise SystemExit("Missing/invalid MSI ProductCode")
files = subprocess.check_output(["msiinfo", "export", str(msi), "File"], text=True)
exe_rows = [
    line for line in files.splitlines()[3:] if re.search(r"(?i)(?:\||\t)StreamDeck\.exe\t", line)
]
if len(exe_rows) != 1 or "7.6.1.23033" not in exe_rows[0].split("\t"):
    raise SystemExit("MSI File table does not identify StreamDeck.exe 7.6.1.23033")
print(
    json.dumps(
        {
            k: properties.get(k)
            for k in ("ProductName", "ProductVersion", "Manufacturer", "ProductCode", "UpgradeCode")
        },
        indent=2,
    )
)
