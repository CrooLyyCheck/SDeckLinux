#!/usr/bin/env python3
"""Validate MSI database metadata before executing it. No extraction or code execution.

Usage: validate-msi.py MSI [VERSION]; VERSION defaults to the verified 7.6.1.23033.
"""

import json
import pathlib
import re
import subprocess
import sys

msi = pathlib.Path(sys.argv[1])
expected = sys.argv[2] if len(sys.argv) > 2 else "7.6.1.23033"
if not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,6}", expected):
    raise SystemExit("Invalid expected version")
# Every Stream Deck MSI shares this UpgradeCode; it ties a new version to this product.
UPGRADE_CODE = "{01432FFB-C9DB-40F6-8E32-575FB514874C}"
if msi.open("rb").read(8) != bytes.fromhex("d0cf11e0a1b11ae1"):
    raise SystemExit("Not an OLE/MSI file")
table = subprocess.check_output(["msiinfo", "export", str(msi), "Property"], text=True)
properties = dict(line.split("\t", 1) for line in table.splitlines()[3:] if "\t" in line)
summary = subprocess.check_output(["msiinfo", "suminfo", str(msi)], text=True)
version = properties.get("ProductVersion", "")
if version != expected and not (expected == "7.6.1.23033" and version == "7.6.1"):
    raise SystemExit(f"Wrong MSI ProductVersion: {version!r}")
if "stream deck" not in properties.get("ProductName", "").lower():
    raise SystemExit("Wrong MSI ProductName")
if properties.get("UpgradeCode", "").upper() != UPGRADE_CODE:
    raise SystemExit("MSI UpgradeCode is not Stream Deck's")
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
if len(exe_rows) != 1 or expected not in exe_rows[0].split("\t"):
    raise SystemExit(f"MSI File table does not identify StreamDeck.exe {expected}")
print(
    json.dumps(
        {
            k: properties.get(k)
            for k in ("ProductName", "ProductVersion", "Manufacturer", "ProductCode", "UpgradeCode")
        },
        indent=2,
    )
)
