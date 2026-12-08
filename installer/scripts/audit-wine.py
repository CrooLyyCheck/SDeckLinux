#!/usr/bin/env python3
"""Check installed Wine binaries for the four #59891 implementation clues.

Digests come from the package database: RPM on Fedora, the pacman mtree on
Arch/CachyOS. Functions are located by their symbol when the PE module keeps a
symbol table. Stripped builds (Arch/CachyOS) are handled without debug files:
exported functions through the PE export table, static functions through the
``__func__`` name string Wine's debug macros embed, and the function extent
through the x64 ``.pdata`` table. Nothing is downloaded or modified.

This is static evidence, followed by live device enumeration and application tests.
"""

import gzip
import hashlib
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys

MODULES = ("user32.dll", "dnsapi.dll", "winebus.sys", "hidclass.sys")
MODULE_LIMIT = 64 * 1024 * 1024
MTREE_LIMIT = 16 * 1024 * 1024
TOOL_ENV = {**os.environ, "LC_ALL": "C", "DEBUGINFOD_URLS": ""}


class AuditError(Exception):
    pass


def tool(*args):
    return subprocess.check_output(args, text=True, env=TOOL_ENV)


def package_family(os_release=None):
    path = pathlib.Path(os_release or os.environ.get("STREAMDECK_OS_RELEASE", "/etc/os-release"))
    values = {}
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return "unknown"
    for line in lines:
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip().strip("\"'")
    words = f" {values.get('ID', '')} {values.get('ID_LIKE', '')} "
    if " fedora " in words:
        return "rpm"
    if " arch " in words:
        return "pacman"
    return "unknown"


def unescape_mtree(path):
    return re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m.group(1), 8)]), path.encode()).decode(
        "utf-8", "surrogateescape"
    )


def parse_mtree(data):
    """Map absolute paths to sha256 digests from a (decompressed) pacman mtree."""
    digests = {}
    for line in data.decode("utf-8", "surrogateescape").splitlines():
        if not line or line.startswith(("#", "/")):
            continue
        name, *keywords = line.split()
        fields = dict(word.partition("=")[::2] for word in keywords)
        if "sha256digest" in fields and name.startswith("./"):
            digests["/" + unescape_mtree(name[2:])] = fields["sha256digest"]
    return digests


def rpm_package():
    name = "wine-core.x86_64"
    paths = tool("rpm", "-ql", name).splitlines()
    dump = tool("rpm", "-q", "--dump", name)
    digests = {line.split()[0]: line.split()[3] for line in dump.splitlines()}
    version = tool("rpm", "-q", name).strip()
    return {"manager": "rpm", "package": version, "paths": paths, "digests": digests}


def pacman_package():
    wine = shutil.which("wine")
    if not wine:
        raise AuditError("wine is not on PATH")
    owner = tool("pacman", "-Qqo", os.path.realpath(wine)).split()
    if len(owner) != 1:
        raise AuditError(f"Cannot identify the package owning {wine}")
    name, version = tool("pacman", "-Q", owner[0]).split()
    dbpath = pathlib.Path(tool("pacman-conf", "DBPath").strip() or "/var/lib/pacman/")
    mtree = dbpath / "local" / f"{name}-{version}" / "mtree"
    with mtree.open("rb") as raw, gzip.open(raw) as stream:
        data = stream.read(MTREE_LIMIT + 1)
    if len(data) > MTREE_LIMIT:
        raise AuditError(f"Package mtree is unexpectedly large: {mtree}")
    paths = tool("pacman", "-Qlq", name).splitlines()
    return {
        "manager": "pacman",
        "package": f"{name} {version}",
        "paths": paths,
        "digests": parse_mtree(data),
    }


def installed_modules(package):
    modules = {}
    for name in MODULES:
        matches = [
            pathlib.Path(p) for p in package["paths"] if p.endswith("/x86_64-windows/" + name)
        ]
        if len(matches) != 1:
            raise AuditError(f"Cannot identify installed x64 {name}")
        path = matches[0]
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MODULE_LIMIT:
            raise AuditError(f"Unexpected Wine module file: {path}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != package["digests"].get(str(path)):
            raise AuditError(
                f"Wine module differs from its installed {package['manager']} digest: {path}"
            )
        modules[name] = (path, data)
    return modules


class PeImage:
    """Minimal read-only PE32+ reader: sections, exports and the x64 function table."""

    def __init__(self, data):
        self.data = data
        try:
            pe = self.u32(0x3C)
            if data[:2] != b"MZ" or data[pe : pe + 4] != b"PE\0\0":
                raise AuditError("Not a PE image")
            sections, optional_size = struct.unpack_from("<H12xH", data, pe + 6)
            optional = pe + 24
            if self.u16(optional) != 0x20B:
                raise AuditError("Not a PE32+ image")
            self.base = struct.unpack_from("<Q", data, optional + 24)[0]
            count = self.u32(optional + 108)
            self.dirs = [
                struct.unpack_from("<II", data, optional + 112 + 8 * i)
                for i in range(min(count, 16))
            ]
            self.sections = []
            for i in range(sections):
                name, vsize, va, rsize, offset, *_, flags = struct.unpack_from(
                    "<8sIIII12xI", data, optional + optional_size + 40 * i
                )
                self.sections.append(
                    (
                        name.rstrip(b"\0").decode("ascii", "replace"),
                        va,
                        max(vsize, rsize),
                        offset,
                        rsize,
                        flags,
                    )
                )
        except struct.error as error:
            raise AuditError(f"Truncated PE image: {error}") from None

    def u16(self, offset):
        return struct.unpack_from("<H", self.data, offset)[0]

    def u32(self, offset):
        return struct.unpack_from("<I", self.data, offset)[0]

    def offset(self, rva):
        for _, va, size, offset, raw, _ in self.sections:
            if va <= rva < va + size and rva - va < raw:
                return offset + rva - va
        raise AuditError(f"RVA {rva:#x} is outside the file")

    def directory(self, index):
        return self.dirs[index] if index < len(self.dirs) else (0, 0)

    def exports(self):
        rva, size = self.directory(0)
        if not rva or not size:
            return {}
        functions, names, address_table, name_table, ordinal_table = struct.unpack_from(
            "<IIIII", self.data, self.offset(rva) + 20
        )
        result = {}
        for i in range(names):
            start = self.offset(self.u32(self.offset(name_table) + 4 * i))
            name = self.data[start : self.data.index(b"\0", start)].decode("ascii", "replace")
            ordinal = self.u16(self.offset(ordinal_table) + 2 * i)
            if ordinal < functions:
                target = self.u32(self.offset(address_table) + 4 * ordinal)
                if not rva <= target < rva + size:  # forwarders are not code
                    result[name] = target
        return result

    def functions(self):
        rva, size = self.directory(3)
        if not rva:
            return []
        start = self.offset(rva)
        return [struct.unpack_from("<II", self.data, start + 12 * i) for i in range(size // 12)]

    def function_at(self, rva):
        matches = [entry for entry in self.functions() if entry[0] <= rva < entry[1]]
        if len(matches) != 1:
            raise AuditError(f"No unique .pdata function entry for RVA {rva:#x}")
        return matches[0]

    def string_rvas(self, text):
        """RVAs of NUL-terminated occurrences of text in initialized read-only data."""
        needle = text.encode("ascii") + b"\0"
        found = []
        for _, va, _, offset, raw, flags in self.sections:
            if (
                flags & 0x20 or not flags & 0x40 or flags & 0x80000000
            ):  # skip code, uninitialized, writable
                continue
            chunk = self.data[offset : offset + raw]
            position = chunk.find(needle)
            while position >= 0:
                found.append(va + position)
                position = chunk.find(needle, position + 1)
        return found


def objdump(path, *args):
    return tool("objdump", "-d", "--no-show-raw-insn", *args, str(path))


def instructions(text):
    return [line for line in text.splitlines() if re.match(r"\s+[0-9a-f]+:\t", line)]


def locate(path, data, symbol):
    """Return (method, disassembly) for one function, or raise AuditError."""
    text = objdump(path, f"--disassemble={symbol}")
    if f"<{symbol}>:" in text:
        return "symbol table", text
    image = PeImage(data)
    exports = image.exports()
    if symbol in exports:
        begin, end = image.function_at(exports[symbol])
        if begin != exports[symbol]:
            raise AuditError(f"Export {symbol} does not start a .pdata function")
        method = "export table + .pdata"
    else:
        targets = {image.base + rva for rva in image.string_rvas(symbol)}
        if not targets:
            raise AuditError(f"{symbol}: no symbol, export or debug name string in {path.name}")
        code = [s for s in image.sections if s[5] & 0x20]
        users = set()
        for _name, va, size, *_ in code:
            listing = objdump(
                path,
                f"--start-address={image.base + va:#x}",
                f"--stop-address={image.base + va + size:#x}",
            )
            for line in instructions(listing):
                match = re.match(r"\s+([0-9a-f]+):\tlea\s+\S+\(%rip\),%\w+\s+# ([0-9a-f]+)", line)
                if match and int(match.group(2), 16) in targets:
                    users.add(image.function_at(int(match.group(1), 16) - image.base))
        if len(users) != 1:
            raise AuditError(
                f"{symbol}: debug name string is referenced by {len(users)} functions, "
                "expected exactly one"
            )
        begin, end = users.pop()
        method = "debug name string + .pdata"
    text = objdump(
        path, f"--start-address={image.base + begin:#x}", f"--stop-address={image.base + end:#x}"
    )
    header = f"<{symbol}> located by {method}: {image.base + begin:#x}-{image.base + end:#x}\n"
    return method, header + "\n".join(instructions(text)) + "\n"


def verify(modules, output):
    """Apply the four #59891 checks to {name: (path, bytes)}; return how each function was found."""
    located = {}

    def disassemble(module, symbol):
        path, data = modules[module]
        method, text = locate(path, data, symbol)
        (output / f"{module}-{symbol}.txt").write_text(text)
        if "__wine_spec_unimplemented_stub" in text or not instructions(text):
            raise AuditError(
                f"Cannot verify implementation of {module}!{symbol}; inspect the audit log"
            )
        located[f"{module}!{symbol}"] = method
        return text

    user32 = disassemble("user32.dll", "IsImmersiveProcess")
    if not re.search(r"xor\s+%eax,%eax", user32) or not re.search(r"\sret", user32):
        raise AuditError("Cannot verify IsImmersiveProcess FALSE return")
    construct = disassemble("dnsapi.dll", "DnsServiceConstructInstance")
    free = disassemble("dnsapi.dll", "DnsServiceFreeInstance")
    if "calloc" not in construct or "free" not in free:
        raise AuditError("Cannot verify DNS service-instance allocation/free implementation")
    needle = r"USB\Class_%02x&SubClass_%02x&Prot_%02x".encode("utf-16le")
    if needle not in modules["winebus.sys"][1]:
        raise AuditError("Winebus USB class-compatible ID formatting is missing")
    hid = disassemble("hidclass.sys", "xfer_completion")
    if not re.search(r"mov\s+0x10\([^)]*\),%e\w+", hid) or not re.search(
        r"mov\s+%r\w+,0x38\([^)]*\)", hid
    ):
        raise AuditError(
            "Cannot verify saved full HID report length restoration; inspect audit disassembly"
        )
    return located


def audit(output, family):
    if family == "rpm":
        package = rpm_package()
    elif family == "pacman":
        package = pacman_package()
    else:
        raise AuditError(
            "Unsupported package manager: the audit knows RPM (Fedora) and pacman (Arch/CachyOS)"
        )
    modules = installed_modules(package)
    located = verify(modules, output)
    report = {
        "result": "pass",
        "package_manager": package["manager"],
        "package": package["package"],
        "modules": {
            name: {"path": str(path), "sha256": hashlib.sha256(data).hexdigest()}
            for name, (path, data) in modules.items()
        },
        "located": located,
    }
    (output / "audit.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main(argv):
    if len(argv) != 2:
        raise SystemExit(f"Usage: {argv[0]} OUTPUT_DIRECTORY")
    output = pathlib.Path(argv[1])
    output.mkdir(parents=True, exist_ok=True)
    try:
        report = audit(output, package_family())
    except (AuditError, OSError, ValueError, struct.error, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Wine audit failed: {error}") from None
    print(
        f"PASS: installed {report['package_manager']} digests match for user32, dnsapi, "
        f"winebus and hidclass ({report['package']})."
    )
    print(
        "PASS: IsImmersiveProcess returns FALSE; DNS service instances allocate/free; "
        "winebus has USB class IDs; hidclass restores full report length."
    )
    for function, method in report["located"].items():
        print(f"Located {function} by {method}.")
    print(
        "These static checks match the audited Fedora 11.20 Staging and CachyOS 11.23 builds. "
        "Live display and button tests remain necessary."
    )


if __name__ == "__main__":
    main(sys.argv)
