#!/usr/bin/env python3
"""Prepare an opt-in PE stack-size experiment without changing installed code.

Only SizeOfStackReserve changes. All executable sections and resources stay exact.
The experimental copy's Authenticode signature is no longer valid.
"""

import hashlib
import json
import pathlib
import struct
import sys

source = pathlib.Path(sys.argv[1]).resolve(strict=True)
folder = pathlib.Path(sys.argv[2]).absolute()
if folder.exists() or folder.is_symlink():
    raise SystemExit("Experiment folder already exists; refusing to replace it")
data = source.read_bytes()
pe = struct.unpack_from("<I", data, 0x3C)[0]
optional = pe + 24
if (
    data[:2] != b"MZ"
    or data[pe : pe + 4] != b"PE\0\0"
    or struct.unpack_from("<H", data, optional)[0] != 0x20B
):
    raise SystemExit("Not a PE32+ x64 executable")
offset = optional + 72
reserve = struct.unpack_from("<Q", data, offset)[0]
if reserve != 0x100000:
    raise SystemExit(f"Expected 1 MiB stack reserve, found {reserve}")
new = bytearray(data)
struct.pack_into("<Q", new, offset, 0x1000000)
assert data[:offset] == new[:offset] and data[offset + 8 :] == new[offset + 8 :]
folder.mkdir(parents=True)
for child in source.parent.iterdir():
    if child.name != source.name:
        (folder / child.name).symlink_to(child, target_is_directory=child.is_dir())
destination = folder / source.name
destination.write_bytes(new)
destination.chmod(0o700)
audit = {
    "original": str(source),
    "original_sha256": hashlib.sha256(data).hexdigest(),
    "experimental_copy": str(destination),
    "experimental_sha256": hashlib.sha256(new).hexdigest(),
    "changed_field": "PE32+.SizeOfStackReserve",
    "field_offset": offset,
    "before_bytes": reserve,
    "after_bytes": 0x1000000,
    "all_other_bytes_identical": True,
    "experimental_signature_valid": False,
}
(folder / "stack-experiment.audit.json").write_text(json.dumps(audit, indent=2))
print(json.dumps(audit, indent=2))
