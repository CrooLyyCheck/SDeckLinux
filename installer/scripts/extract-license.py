#!/usr/bin/env python3
"""Write the license agreement embedded in the official MSI as plain text.

The Windows installer shows this text on its license page; the silent Wine
installation does not, so the wizard shows it before asking for acceptance.
The MSI stays unchanged: 7-Zip reads its string table, which holds the
license as the only RTF document. Usage: extract-license.py MSI OUTPUT
"""

import os
import re
import subprocess
import sys
from pathlib import Path

STRING_LIMIT = 16 * 1024 * 1024
RTF_LIMIT = 2 * 1024 * 1024
# Destinations whose content is not part of the visible document.
SKIPPED = {
    "fonttbl",
    "colortbl",
    "stylesheet",
    "info",
    "listtable",
    "listoverridetable",
    "rsidtbl",
    "generator",
    "latentstyles",
    "themedata",
    "colorschememapping",
    "datastore",
    "xmlnstbl",
    "pict",
    "object",
    "header",
    "footer",
    "headerl",
    "headerr",
    "footerl",
    "footerr",
    "fldinst",
    "pgdsctbl",
    "revtbl",
    "filetbl",
    "mmathPr",
    "wgrffmtfilter",
    "defchp",
    "defpap",
}
BREAKS = {"par": "\n\n", "line": "\n", "sect": "\n\n", "page": "\n\n", "row": "\n", "cell": "\t"}
SYMBOLS = {
    "tab": "\t",
    "emdash": "\u2014",
    "endash": "\u2013",
    "bullet": "\u2022",
    "lquote": "\u2018",
    "rquote": "\u2019",
    "ldblquote": "\u201c",
    "rdblquote": "\u201d",
    "emspace": " ",
    "enspace": " ",
    "qmspace": " ",
    "~": "\u00a0",
    "-": "",
    "_": "\u2011",
}
TOKEN = re.compile(
    rb"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.S
)


def find_rtf(strings: bytes) -> bytes:
    """Return the single complete RTF document stored in an MSI string table."""
    start = strings.find(b"{\\rtf")
    if start < 0 or strings.find(b"{\\rtf", start + 1) >= 0:
        raise ValueError("Expected exactly one embedded RTF license")
    depth = 0
    index = start
    while index < len(strings) and index - start <= RTF_LIMIT:
        byte = strings[index]
        if byte == 0x5C:  # backslash escapes the next byte, including braces
            index += 2
            continue
        if byte == 0x7B:
            depth += 1
        elif byte == 0x7D:
            depth -= 1
            if depth == 0:
                return strings[start : index + 1]
        index += 1
    raise ValueError("Embedded RTF license is incomplete or too large")


def rtf_to_text(rtf: bytes, codepage: str = "cp1252") -> str:
    """Plain text of an RTF document: paragraphs and characters, no formatting."""
    output: list[str] = []
    stack: list[tuple[bool, int]] = []
    skip, unicode_skip, pending_skip = False, 1, 0
    first_in_group = False
    for match in TOKEN.finditer(rtf):
        word, argument, hexa, symbol, brace, text = match.groups()
        if brace == b"{":
            stack.append((skip, unicode_skip))
            first_in_group = True
            continue
        if brace == b"}":
            if stack:
                skip, unicode_skip = stack.pop()
            first_in_group = False
            continue
        starts_group, first_in_group = first_in_group, False
        if word is not None:
            name = word.decode()
            if starts_group and name in SKIPPED:
                skip = True
            elif name == "uc" and argument is not None:
                unicode_skip = int(argument)
            elif skip:
                pass
            elif name == "u" and argument is not None:
                value = int(argument)
                output.append(chr(value + 65536 if value < 0 else value))
                pending_skip = unicode_skip
            elif name in BREAKS:
                output.append(BREAKS[name])
            elif name in SYMBOLS:
                output.append(SYMBOLS[name])
            continue
        if symbol is not None:
            if symbol == b"*" and starts_group:
                skip = True
            elif not skip and symbol in (b"\n", b"\r"):
                output.append("\n")
            elif not skip and symbol in (b"\\", b"{", b"}"):
                output.append(symbol.decode())
            elif not skip and symbol.decode(errors="ignore") in SYMBOLS:
                output.append(SYMBOLS[symbol.decode()])
            continue
        if hexa is not None:
            if pending_skip:
                pending_skip -= 1
            elif not skip:
                output.append(bytes.fromhex(hexa.decode()).decode(codepage, errors="replace"))
            continue
        if text is not None and not skip:
            content = text.decode(codepage, errors="replace")
            if pending_skip:
                content = content[pending_skip:]
                pending_skip = 0
            output.append(content)
    lines = [line.rstrip() for line in "".join(output).replace("\u00a0", " ").splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def license_text(msi: Path) -> str:
    strings = subprocess.run(
        ["7z", "x", "-so", "--", str(msi), "!_StringData"],
        check=True,
        capture_output=True,
        timeout=60,
    ).stdout
    if not strings or len(strings) > STRING_LIMIT:
        raise ValueError("Unexpected MSI string table")
    text = rtf_to_text(find_rtf(strings))
    if len(text) < 200 or "licen" not in text.lower():
        raise ValueError("Embedded RTF does not look like a license agreement")
    return text


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    msi, output = Path(sys.argv[1]), Path(sys.argv[2])
    if msi.is_symlink() or not msi.is_file() or output.is_symlink():
        print("Refusing a missing MSI or a symlink.", file=sys.stderr)
        return 1
    try:
        text = license_text(msi)
    except (OSError, ValueError, subprocess.SubprocessError):
        print("The license text could not be read from the MSI.", file=sys.stderr)
        return 1
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(text)
    print(f"License agreement: {len(text.splitlines())} lines written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
