#!/usr/bin/env python3
"""Build the SDeckLinux AppImage: launcher, Stream Deck installer, DeckBridge, Qt for Python.

The image never contains Elgato software: the installer inside downloads it from
Elgato's server on the user's machine. It runs with the system Python 3.11+ and
ships Qt for Python, DeckBridge's runtime dependency and its native helpers
prepared in advance, so users need no compiler or development packages.

Every download is pinned by URL, size and SHA256. Only files tracked by git (or
new, not ignored) are packaged, so logs, profiles, tokens and local state cannot
enter the image. Build requirements: git, make, objdump, mksquashfs (package
squashfs-tools) and the native toolchain prepared by tools/prepare_native.py.

Output: dist/SDeckLinux-<version>-x86_64.AppImage and a .sha256 file.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.setup import NATIVE_FILES  # noqa: E402

WORK = ROOT / ".local/appimage"
CACHE = ROOT / ".local/appimage-cache"
DIST = ROOT / "dist"
PAYLOAD_PARTS = ("deckbridge/", "installer/", "launcher/", "tools/")
PAYLOAD_FILES = ("LICENSE", "README.md", "pyproject.toml")


@dataclass(frozen=True)
class Download:
    name: str
    url: str
    size: int
    sha256: str


PYPI = "https://files.pythonhosted.org/packages"
QT_VERSION = "6.12.1"
SHIBOKEN = Download(
    f"shiboken6-{QT_VERSION}-cp310-abi3-manylinux_2_34_x86_64.whl",
    f"{PYPI}/09/5d/9312919bf4b9697d55eab81345e7e549e0d45f0414452ef7624782f5721e/"
    f"shiboken6-{QT_VERSION}-cp310-abi3-manylinux_2_34_x86_64.whl",
    296_599,
    "d03e14ac31e1c14929ac3962120000165a14d87ffef518c6b06457786c1b6f03",
)
PYSIDE = Download(
    f"pyside6_essentials-{QT_VERSION}-cp310-abi3-manylinux_2_34_x86_64.whl",
    f"{PYPI}/84/58/7ecca315073e1ef37bacc1d5afcf005cb91a9ca1c98224d17cfd7bb252f4/"
    f"pyside6_essentials-{QT_VERSION}-cp310-abi3-manylinux_2_34_x86_64.whl",
    84_588_205,
    "a00502f8690532b30eb5a40fc2b9268cb43448c668030812f29b542c09f5cec2",
)
RUNTIME = Download(
    "runtime-x86_64-20251108",
    "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64",
    944_632,
    "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d",
)

# Qt for Python modules the launcher imports; other bindings and the Qt libraries
# only they need are left out of the image.
BINDINGS = {"QtCore", "QtGui", "QtWidgets", "QtSvg"}
PLUGIN_DIRS = {
    "iconengines",
    "imageformats",
    "platforminputcontexts",
    "platforms",
    "platformthemes",
    "wayland-decoration-client",
    "wayland-graphics-integration-client",
    "wayland-shell-integration",
    "xcbglintegrations",
}
PLATFORMS = ("libqxcb.so", "libqwayland", "libqoffscreen.so", "libqminimal.so")
# The virtual keyboard plugin alone would pull in Qt Quick and QML.
PLUGINS_DROP = ("platforminputcontexts/libqtvirtualkeyboardplugin.so",)
# Qt is used under the LGPL-3.0 (a supplement to the GPL-3.0); the wheels carry no texts.
LICENSE_TEXTS = {
    name: Path("/usr/share/licenses/spdx") / f"{name}.txt"
    for name in ("LGPL-3.0-only", "GPL-3.0-only")
}
QT_DROP = ("Qt/qml", "Qt/translations", "Qt/libexec", "include", "typesystems", "glue", "scripts")

APPRUN = """#!/bin/sh
# SDeckLinux: the system Python 3.11+ with the bundled Qt for Python.
HERE=$(dirname "$(readlink -f "$0")")
if ! command -v python3 >/dev/null 2>&1 ||
    ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 11))' 2>/dev/null; then
    message='SDeckLinux needs Python 3.11 or newer: the python3 package (Fedora) or python (Arch).'
    if command -v kdialog >/dev/null 2>&1; then kdialog --error "$message"
    elif command -v zenity >/dev/null 2>&1; then zenity --error --text="$message"
    else printf '%s\\n' "$message" >&2; fi
    exit 1
fi
SDECKLINUX_QT_PATH="$HERE/usr/lib/sdecklinux/python" \\
    exec python3 -I "$HERE/usr/share/sdecklinux/launcher/__main__.py" "$@"
"""
DESKTOP = """[Desktop Entry]
Type=Application
Name=SDeckLinux
Comment=Install, update and run Stream Deck on Linux
Exec=sdecklinux
Icon=sdecklinux
Categories=Utility;
Terminal=false
"""
THIRD_PARTY = f"""# Third-party components in this AppImage

- Qt {QT_VERSION} and Qt for Python (PySide6 Essentials, shiboken6) {QT_VERSION}:
  LGPL-3.0-only. License texts: LGPL-3.0-only.txt and GPL-3.0-only.txt next to
  this file; component lists (SBOM): usr/lib/sdecklinux/python/*.dist-info/sboms.
  Sources: https://download.qt.io/official_releases/qt/ and
  https://code.qt.io/cgit/pyside/pyside-setup.git/ (tag v{QT_VERSION}).
  To use another Qt build, extract the image (--appimage-extract) and replace
  usr/lib/sdecklinux/python.
- websockets 17.4: BSD-3-Clause, see usr/share/sdecklinux/.local/runtime-dependencies.
- AppImage type2 runtime 20251108: MIT, https://github.com/AppImage/type2-runtime.

The Elgato Stream Deck application is not included. The installer downloads it from
Elgato's server, and it is used under Elgato's own license.
"""


def run(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=True, cwd=ROOT, **kwargs)  # noqa: S603 - fixed tools


def fetch(item: Download) -> Path:
    path = CACHE / item.name
    if path.is_symlink():
        raise RuntimeError(f"Cache symlink refused: {path}")
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {item.url}")
        with urllib.request.urlopen(item.url, timeout=60) as response:  # noqa: S310 - pinned HTTPS
            data = response.read(item.size + 1)
        if len(data) != item.size or hashlib.sha256(data).hexdigest() != item.sha256:
            raise RuntimeError(f"Download does not match its pinned size and SHA256: {item.name}")
        temporary = path.with_suffix(".part")
        temporary.write_bytes(data)
        temporary.replace(path)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != item.sha256:
            raise RuntimeError(f"Cached download changed; delete it and rebuild: {path}")
    return path


def extract_wheel(wheel: Path, target: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        for entry in archive.infolist():
            name = PurePosixPath(entry.filename)
            mode = entry.external_attr >> 16
            if name.is_absolute() or ".." in name.parts or stat.S_ISLNK(mode):
                raise RuntimeError(f"Unexpected wheel member: {entry.filename}")
            if entry.is_dir():
                continue
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(entry))
            destination.chmod(0o755 if mode & 0o111 else 0o644)


def needed(library: Path) -> set[str]:
    output = run(["objdump", "-p", str(library)], capture_output=True, text=True).stdout
    return {line.split()[1] for line in output.splitlines() if line.strip().startswith("NEEDED")}


def prune_qt(python: Path) -> None:
    """Keep the bindings the launcher uses, their plugins and the Qt libraries they need."""
    package = python / "PySide6"
    for name in QT_DROP:
        shutil.rmtree(package / name, ignore_errors=True)
    for path in list(package.glob("Qt*.*")):
        if path.name.split(".")[0] not in BINDINGS:
            path.unlink()
    if "QtQml" not in BINDINGS:
        for path in package.glob("libpyside6qml*"):
            path.unlink()
    for path in package.iterdir():
        if path.is_file() and path.suffix == "" and os.access(path, os.X_OK):
            path.unlink()  # designer, uic, rcc and other development tools
    plugins = package / "Qt/plugins"
    for folder in list(plugins.iterdir()):
        if folder.name not in PLUGIN_DIRS:
            shutil.rmtree(folder)
    for plugin in list((plugins / "platforms").iterdir()):
        if not plugin.name.startswith(PLATFORMS):
            plugin.unlink()
    for name in PLUGINS_DROP:
        (plugins / name).unlink(missing_ok=True)
    libraries = {path.name: path for path in (package / "Qt/lib").glob("*.so*")}
    pending = [*package.glob("*.so*"), *plugins.rglob("*.so")]
    keep: set[str] = set()
    while pending:
        for name in needed(pending.pop()):
            if name in libraries and name not in keep:
                keep.add(name)
                pending.append(libraries[name])
    for name, path in libraries.items():
        if name not in keep:
            path.unlink()


def payload(target: Path) -> None:
    listed = run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        capture_output=True,
    ).stdout.split(b"\0")
    for raw in listed:
        name = raw.decode()
        if not name or not (name.startswith(PAYLOAD_PARTS) or name in PAYLOAD_FILES):
            continue
        source = ROOT / name
        if source.is_symlink() or not source.is_file() or "__pycache__" in name:
            continue
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def prebuilt(target: Path) -> None:
    run([sys.executable, "tools/prepare_runtime.py"])
    run([sys.executable, "tools/prepare_native.py"])
    run(["make", "native-core-audio", "native-media-keys"])
    files = {}
    names = sorted({name for group in NATIVE_FILES.values() for name in group})
    dependencies = ROOT / ".local/runtime-dependencies"
    names += [
        str(path.relative_to(ROOT))
        for path in sorted(dependencies.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    ]
    for name in names:
        source = ROOT / name
        if source.is_symlink() or not source.is_file():
            raise RuntimeError(f"Prebuilt file missing: {name}")
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        files[name] = hashlib.sha256(source.read_bytes()).hexdigest()
    (target / "prebuilt.json").write_text(json.dumps({"files": files}, indent=2) + "\n")


def smoke(appdir: Path) -> None:
    """Start the packaged launcher offscreen with an empty home and render the icon."""
    with tempfile.TemporaryDirectory() as home:
        environment = {
            "HOME": home,
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "QT_QPA_PLATFORM": "offscreen",
        }
        script = (
            "import sys\n"
            "sys.path[:0] = sys.argv[1:3]\n"
            "from PySide6.QtGui import QImage, QPainter\n"
            "from PySide6.QtSvg import QSvgRenderer\n"
            "from launcher import backend, ui\n"
            "window = ui.smoke(backend.Paths.from_environment())\n"
            "image = QImage(256, 256, QImage.Format.Format_ARGB32)\n"
            "image.fill(0)\n"
            "painter = QPainter(image)\n"
            "QSvgRenderer(sys.argv[3]).render(painter)\n"
            "painter.end()\n"
            "assert image.save(sys.argv[4], 'PNG')\n"
            "print('Packaged launcher starts.')\n"
        )
        run(
            [
                "python3",
                "-I",
                "-c",
                script,
                str(appdir / "usr/lib/sdecklinux/python"),
                str(appdir / "usr/share/sdecklinux"),
                str(appdir / "sdecklinux.svg"),
                str(appdir / ".DirIcon"),
            ],
            env=environment,
        )


def build() -> Path:
    for tool in ("git", "make", "objdump", "mksquashfs"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"{tool} is missing (mksquashfs: package squashfs-tools).")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    if WORK.is_symlink():
        raise RuntimeError("Work directory symlink refused")
    shutil.rmtree(WORK, ignore_errors=True)
    appdir = WORK / "AppDir"
    share = appdir / "usr/share/sdecklinux"
    python = appdir / "usr/lib/sdecklinux/python"
    share.mkdir(parents=True)
    python.mkdir(parents=True)

    payload(share)
    prebuilt(share)
    for wheel in (fetch(SHIBOKEN), fetch(PYSIDE)):
        extract_wheel(wheel, python)
    prune_qt(python)
    runtime = fetch(RUNTIME)

    (appdir / "AppRun").write_text(APPRUN)
    (appdir / "AppRun").chmod(0o755)
    (appdir / "sdecklinux.desktop").write_text(DESKTOP)
    shutil.copyfile(ROOT / "launcher/sdecklinux.svg", appdir / "sdecklinux.svg")
    docs = appdir / "usr/share/doc/sdecklinux"
    docs.mkdir(parents=True)
    shutil.copyfile(ROOT / "LICENSE", docs / "LICENSE")
    (docs / "THIRD-PARTY.md").write_text(THIRD_PARTY)
    for name, text in LICENSE_TEXTS.items():
        if not text.is_file():
            raise RuntimeError(f"{text} is missing (Arch: package licenses).")
        shutil.copyfile(text, docs / f"{name}.txt")
    smoke(appdir)

    image = WORK / "image.squashfs"
    epoch = run(["git", "log", "-1", "--format=%ct"], capture_output=True, text=True).stdout
    run(
        ["mksquashfs", str(appdir), str(image), "-root-owned", "-noappend", "-comp", "zstd"],
        env={**os.environ, "SOURCE_DATE_EPOCH": epoch.strip()},
        stdout=subprocess.DEVNULL,
    )
    DIST.mkdir(exist_ok=True)
    output = DIST / f"SDeckLinux-{version}-x86_64.AppImage"
    with output.open("wb") as target:
        target.write(runtime.read_bytes())
        with image.open("rb") as source:
            shutil.copyfileobj(source, target)
    output.chmod(0o755)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_name(output.name + ".sha256").write_text(f"{digest}  {output.name}\n")
    print(f"Built {output.relative_to(ROOT)} ({output.stat().st_size // 1_000_000} MB)")
    return output


if __name__ == "__main__":
    try:
        build()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f"AppImage build failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
