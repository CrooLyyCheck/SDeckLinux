#!/usr/bin/env python3
"""Prepare an explicitly labelled working MSI copy; never alter the official MSI.

The sole database change is WiX IgnoreFailure=1 for its Windows Firewall action.
This does not modify the Linux firewall, security policy, or the application payload.

Usage: prepare-firewall-workaround.py SOURCE DESTINATION [EXPECTED_SHA256]
With EXPECTED_SHA256 (a verified version) only those exact MSI bytes are accepted.
Without it (an explicitly approved beta version) the same structural checks apply:
one known firewall row, one changed metadata byte, all other tables and streams equal.
"""

import hashlib
import json
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile

source = pathlib.Path(sys.argv[1]).resolve(strict=True)
destination = pathlib.Path(sys.argv[2]).absolute()
if destination.exists() or destination.is_symlink():
    raise SystemExit("Destination already exists; preserving it")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


export_directory = None


def info(path, command, *args):
    # Exporting Binary/Icon tables also creates files; confine those to our temp.
    return subprocess.check_output(["msiinfo", command, str(path), *args], cwd=export_directory)


expected_hash = sys.argv[3] if len(sys.argv) > 3 else ""
original_hash = sha(source)
if expected_hash and original_hash != expected_hash:
    raise SystemExit("The MSI bytes differ from the verified version; refusing the workaround")
firewall = info(source, "export", "Wix5FirewallException").decode().splitlines()
if len(firewall) != 4:
    raise SystemExit("Unexpected firewall table; refusing generic installer edits")
columns, row = firewall[0].split("\t"), firewall[3].split("\t")
attributes = columns.index("Attributes")
if row[0] != "fexWL6J1RMU.ILsQl4AGNkURXRlHi4" or row[attributes] != "0":
    raise SystemExit("Unexpected rule or attributes; refusing installer edits")

destination.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix="firewall-msi-", dir=destination.parent) as temp:
    export_directory = pathlib.Path(temp) / "exports"
    export_directory.mkdir()
    working = pathlib.Path(temp) / destination.name
    # A one-row, 56-byte table stream, stored in a single OLE mini-sector.
    # libmsi cannot resave this MSI's localized substorages. Replace only the
    # biased UINT32 Attributes value in the existing storage, retaining every
    # other byte, all cabinets, and all localized substorages exactly.
    raw = subprocess.check_output(["7z", "x", "-so", str(source), "!Wix5FirewallException"])
    data = bytearray(source.read_bytes())
    if len(raw) != 56 or data.count(raw) != 1 or struct.unpack_from("<I", raw, 12)[0] != 0x80000000:
        raise SystemExit("Unexpected table storage; refusing a binary edit")
    offset = data.find(raw) + 12
    data[offset] = 1
    working.write_bytes(data)
    tables = info(source, "tables").decode().splitlines()
    if set(tables) != set(info(working, "tables").decode().splitlines()):
        raise SystemExit("Table set unexpectedly changed")
    differences = []
    for table in tables:
        before, after = info(source, "export", table), info(working, "export", table)
        if before != after:
            differences.append(table)
            if table != "Wix5FirewallException":
                raise SystemExit(f"Unexpected table change: {table}")
            new = after.decode().splitlines()[3].split("\t")
            expected = row.copy()
            expected[attributes] = "1"
            if new != expected:
                raise SystemExit("Unexpected firewall metadata change")
    if differences != ["Wix5FirewallException"]:
        raise SystemExit(f"Unexpected differences: {differences}")
    streams = info(source, "streams").decode().splitlines()
    if set(streams) != set(info(working, "streams").decode().splitlines()):
        raise SystemExit("Stream set unexpectedly changed")
    payload_hashes = {}
    for stream in streams:
        # Summary and signature bytes are retained too. Signature validity is lost
        # because MSI database metadata changed, so never call the copy signed.
        before, after = info(source, "extract", stream), info(working, "extract", stream)
        if before != after:
            raise SystemExit(f"Unexpected embedded payload change: {stream}")
        payload_hashes[stream] = hashlib.sha256(before).hexdigest()
    if sha(source) != original_hash:
        raise SystemExit("Original MSI changed")
    shutil.copyfile(working, destination)
result = {
    "original": str(source),
    "original_sha256": original_hash,
    "working_copy": str(destination),
    "working_copy_sha256": sha(destination),
    "change": "Wix5FirewallException.Attributes: 0 -> 1 (IgnoreFailure)",
    "all_other_tables_identical": True,
    "embedded_stream_sha256": payload_hashes,
    "working_copy_signature_valid": False,
    "original_verified_by_pinned_digest": bool(expected_hash),
}
pathlib.Path(str(destination) + ".audit.json").write_text(json.dumps(result, indent=2))
print(json.dumps({k: v for k, v in result.items() if k != "embedded_stream_sha256"}, indent=2))
