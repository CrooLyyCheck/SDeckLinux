"""Start the launcher: python3 -I launcher/__main__.py (the AppImage does this).

The AppImage passes the location of its bundled Qt for Python in
SDECKLINUX_QT_PATH. From a source checkout the system PySide6 package is used.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if os.getuid() == 0:
        print("Run SDeckLinux as your desktop user, not as root.", file=sys.stderr)
        return 1
    bundled = os.environ.pop("SDECKLINUX_QT_PATH", "")
    if bundled:
        sys.path.insert(0, bundled)
    sys.path.insert(0, str(ROOT))
    try:
        import PySide6  # noqa: F401
    except ImportError:
        print(
            "Qt for Python is missing. Use the AppImage, or install PySide6 "
            "(pyside6 on Arch, python3-pyside6 on Fedora).",
            file=sys.stderr,
        )
        return 1
    from launcher.ui import run

    return run(sys.argv, bundled=bool(bundled))


if __name__ == "__main__":
    raise SystemExit(main())
