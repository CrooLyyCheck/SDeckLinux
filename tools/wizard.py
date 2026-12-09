#!/usr/bin/env python3
"""Installation wizard: the official Stream Deck app in Wine, then DeckBridge.

Every decision is a dialog (kdialog, zenity, or plain terminal questions as a
fallback). The wizard only orchestrates the supported command-line installers:
installer/streamdeck-wine.sh and tools/setup.py. Administrator steps run only
after consent, through pkexec, which shows the desktop's own password window.
"""

from __future__ import annotations

import argparse
import html
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer/streamdeck-wine.sh"
DEPENDENCIES = ROOT / "installer/scripts/system-dependencies.sh"
SETUP = ROOT / "tools/setup.py"
FEATURE_TOOL = ROOT / "tools/features.py"
TITLE = "Stream Deck for Linux"
TERMS_URL = "https://www.corsair.com/us/en/s/terms-of-use"
CANCELLED = 3
FEATURES = (
    (
        "media-keys",
        "Media keys (System plugin): Play/Pause, Next, Previous, Stop, Mute and volume keys "
        "control Linux players and the output volume",
    ),
    (
        "volume-controller",
        "Elgato Volume Controller plugin: volume of applications and of the whole system",
    ),
    (
        "device-control",
        "Output/Input Device Control (Volume Controller): volume and mute of a chosen "
        "Linux audio device",
    ),
    (
        "audio-switcher",
        "Audio Switcher plugin: change the default Linux audio output "
        "(also turns on Device Control)",
    ),
)
NATIVE_FEATURES = {"media-keys", "device-control", "audio-switcher"}

WELCOME = """This wizard installs Stream Deck on Linux in two parts:

1. The official Elgato Stream Deck app for Windows. It is downloaded directly from Elgato and \
runs in its own Wine environment in your home folder.
2. DeckBridge, which connects the app with Linux: web links, audio and media keys.

The wizard asks before every important step. Installing missing system packages needs your \
administrator password; nothing else changes outside your home folder.

Progress is shown in the terminal window. Continue?"""
ALREADY_INSTALLED = """The Stream Deck app is already installed by this wizard's installer.

It stays as it is, together with your profiles and plugins. The wizard continues with \
DeckBridge."""
PACKAGES = """Stream Deck needs these system packages, which are not installed yet:

{packages}

They come from your distribution's official repositories. Installing them needs your \
administrator password; your desktop asks for it in a separate window.

Install them now?"""
PACKAGES_FAILED = """The system packages were not installed. Nothing else was changed.

If the package manager reported a download error, update the whole system first, then start \
the wizard again."""
UNSUPPORTED = """This Linux distribution is not handled automatically.

The wizard supports Fedora and Arch-based systems such as CachyOS. Install the commands \
listed in installer/README.md, then start the wizard again."""
DOWNLOAD = """The wizard now downloads the official Stream Deck 7.6.1 installer (about 220 MB) \
from Elgato and checks it.

Then it shows Elgato's license agreement from that installer."""
LICENSE_QUESTION = """Do you accept the Elgato End User License Agreement shown in the previous \
window?

Stream Deck is installed only if you accept it."""
LICENSE_FALLBACK = """The license text could not be read from the downloaded installer.

Elgato's terms for Stream Deck are published at:
{url}

Do you accept Elgato's terms?"""
DECLINED = """Nothing was installed.

The downloaded installer stays in ~/.cache/streamdeck-wine; you can delete that folder."""
FIREWALL = """Under Wine, the official Stream Deck 7.6.1 installer stops when it tries to add a \
Windows Firewall rule, a step that has no meaning on Linux.

The wizard can install from a local copy of Elgato's installer in which only that step is \
allowed to fail. Exactly one setting changes in the copy. The original download, Elgato's \
program files and your Linux firewall stay unchanged.

Without this workaround the installation is expected to fail."""
FEATURE_TEXT = """Choose optional DeckBridge features. You can run the wizard again later to \
change them.

Features marked as native build a small Windows helper first; this downloads a pinned \
compiler (about 85 MB) once."""
AUTOSTART = "Start Stream Deck automatically when you log in?"
FINISHED = """Installation complete.

Open Stream Deck from the application menu: "Stream Deck (Wine)". If Stream Deck was already \
running, quit it and open it again.

If your Stream Deck device is not detected, run streamdeck-wine-diagnose in a terminal.

Start Stream Deck now?"""
INSTALL_FAILED = """Stream Deck could not be installed.

The terminal window shows what happened. Logs are in ~/.local/state/streamdeck-wine/logs."""
SETUP_FAILED = """DeckBridge could not be installed.

The terminal window shows what happened. The Stream Deck app itself stays installed."""


class Dialogs:
    """Questions shown to the user; every method blocks until answered."""

    def info(self, text: str) -> None:
        raise NotImplementedError

    def error(self, text: str) -> None:
        raise NotImplementedError

    def ask(self, text: str, yes: str, no: str) -> bool:
        raise NotImplementedError

    def document(self, path: Path, heading: str) -> None:
        raise NotImplementedError

    def checklist(self, text: str, items: Sequence[tuple[str, str, bool]]) -> list[str] | None:
        """Return the selected tags, or None when cancelled."""
        raise NotImplementedError


class Kdialog(Dialogs):
    def __init__(self, binary: str) -> None:
        self.binary = binary

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - fixed dialog program, no shell
            [self.binary, "--title", TITLE, *arguments],
            capture_output=True,
            text=True,
            check=False,
        )

    def info(self, text: str) -> None:
        self.run("--msgbox", text)

    def error(self, text: str) -> None:
        self.run("--error", text)

    def ask(self, text: str, yes: str, no: str) -> bool:
        return self.run("--yes-label", yes, "--no-label", no, "--yesno", text).returncode == 0

    def document(self, path: Path, heading: str) -> None:
        self.run("--textbox", str(path), "900", "650")

    def checklist(self, text: str, items: Sequence[tuple[str, str, bool]]) -> list[str] | None:
        arguments = ["--separate-output", "--checklist", text]
        for tag, label, selected in items:
            arguments.extend([tag, label, "on" if selected else "off"])
        result = self.run(*arguments)
        if result.returncode != 0:
            return None
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]


class Zenity(Dialogs):
    def __init__(self, binary: str) -> None:
        self.binary = binary

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - fixed dialog program, no shell
            [self.binary, "--title", TITLE, *arguments],
            capture_output=True,
            text=True,
            check=False,
        )

    def info(self, text: str) -> None:
        self.run("--info", "--no-markup", "--width", "560", "--text", text)

    def error(self, text: str) -> None:
        self.run("--error", "--no-markup", "--width", "560", "--text", text)

    def ask(self, text: str, yes: str, no: str) -> bool:
        result = self.run(
            "--question",
            "--no-markup",
            "--width",
            "560",
            "--ok-label",
            yes,
            "--cancel-label",
            no,
            "--text",
            text,
        )
        return result.returncode == 0

    def document(self, path: Path, heading: str) -> None:
        self.run("--text-info", "--filename", str(path), "--width", "900", "--height", "650")

    def checklist(self, text: str, items: Sequence[tuple[str, str, bool]]) -> list[str] | None:
        arguments = [
            "--list",
            "--checklist",
            "--width",
            "900",
            "--height",
            "420",
            "--text",
            html.escape(text),
            "--column",
            "Use",
            "--column",
            "Id",
            "--column",
            "Feature",
            "--hide-column",
            "2",
            "--print-column",
            "2",
            "--separator",
            "\n",
        ]
        for tag, label, selected in items:
            arguments.extend(["TRUE" if selected else "FALSE", tag, label])
        result = self.run(*arguments)
        if result.returncode != 0:
            return None
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]


class Terminal(Dialogs):
    def __init__(self, read: Callable[[str], str] = input) -> None:
        self.read = read

    def line(self, prompt: str) -> str | None:
        try:
            return self.read(prompt)
        except EOFError:
            return None

    def info(self, text: str) -> None:
        print("\n" + text)
        self.line("Press Enter to continue. ")

    def error(self, text: str) -> None:
        print("\nERROR: " + text, file=sys.stderr)

    def ask(self, text: str, yes: str, no: str) -> bool:
        print("\n" + text)
        while True:
            answer = self.line(f"[y] {yes} / [n] {no}: ")
            if answer is None:
                return False
            answer = answer.strip().lower()
            if answer in {"y", "yes"}:
                return True
            if answer in {"n", "no"}:
                return False

    def document(self, path: Path, heading: str) -> None:
        print(f"\n===== {heading} =====\n")
        print(path.read_text(encoding="utf-8", errors="replace"))
        print(f"===== End of {heading} =====")

    def checklist(self, text: str, items: Sequence[tuple[str, str, bool]]) -> list[str] | None:
        selected = {tag for tag, _label, chosen in items if chosen}
        print("\n" + text)
        while True:
            for number, (tag, label, _chosen) in enumerate(items, 1):
                print(f"  {number}. [{'x' if tag in selected else ' '}] {label}")
            answer = self.line("Numbers to switch on/off (for example 1 3), Enter to confirm: ")
            if answer is None:
                return None
            if not answer.strip():
                return [tag for tag, _label, _chosen in items if tag in selected]
            for word in answer.replace(",", " ").split():
                if word.isdigit() and 1 <= int(word) <= len(items):
                    selected ^= {items[int(word) - 1][0]}


def choose_dialogs(kind: str) -> Dialogs:
    graphical = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    kdialog, zenity = shutil.which("kdialog"), shutil.which("zenity")
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    if kind == "kdialog" or (kind == "auto" and graphical and kdialog and "GNOME" not in desktop):
        if not kdialog:
            raise RuntimeError("kdialog is not installed")
        return Kdialog(kdialog)
    if kind == "zenity" or (kind == "auto" and graphical and zenity):
        if not zenity:
            raise RuntimeError("zenity is not installed")
        return Zenity(zenity)
    if kind == "auto" and graphical and kdialog:
        return Kdialog(kdialog)
    if kind in {"terminal", "auto"} and sys.stdin.isatty():
        return Terminal()
    raise RuntimeError("No dialog program found: install kdialog or zenity, or use a terminal")


class Runner:
    """Runs the supported installers with fixed arguments; prints every command."""

    def __init__(self, dry_run: bool) -> None:
        self.dry_run = dry_run

    def __call__(self, command: Sequence[str]) -> int:
        print("\n$ " + shlex.join(command), flush=True)
        if self.dry_run:
            print("(dry run: not executed)", flush=True)
            return 0
        return subprocess.run(command, cwd=ROOT, check=False).returncode  # noqa: S603

    def query(self, command: Sequence[str]) -> list[str] | None:
        """Read-only query; runs even in a dry run. Returns output lines or None."""
        result = subprocess.run(  # noqa: S603 - fixed read-only helper
            command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=60
        )
        if result.returncode != 0:
            return None
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    def start(self, command: Sequence[str]) -> None:
        print("\n$ " + shlex.join(command), flush=True)
        if not self.dry_run:
            subprocess.Popen(  # noqa: S603 - fixed launcher, detached from the wizard
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )


def stage(text: str) -> None:
    print(f"\n==> {text}", flush=True)


class Wizard:
    def __init__(self, dialogs: Dialogs, runner: Runner, home: Path | None = None) -> None:
        self.ui = dialogs
        self.runner = runner
        self.home = home or Path.home()
        environment = os.environ
        self.data = Path(environment.get("XDG_DATA_HOME") or self.home / ".local/share")
        self.config = Path(environment.get("XDG_CONFIG_HOME") or self.home / ".config")

    @property
    def prefix(self) -> Path:
        return self.data / "streamdeck-wine/prefix"

    def streamdeck_installed(self) -> bool:
        marker = self.prefix / ".streamdeck-installer-owned"
        executable = self.prefix / "drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe"
        launcher = self.home / ".local/bin/streamdeck-wine"
        return (
            marker.is_file()
            and not marker.is_symlink()
            and executable.is_file()
            and launcher.is_file()
        )

    def run(self) -> int:
        if not self.ui.ask(WELCOME, "Continue", "Cancel"):
            return CANCELLED
        if self.streamdeck_installed():
            self.ui.info(ALREADY_INSTALLED)
        else:
            result = self.dependencies() or self.install_streamdeck()
            if result:
                return result
        return self.deckbridge() or self.finish()

    def dependencies(self) -> int:
        stage("Checking system packages")
        missing = self.runner.query(["bash", str(DEPENDENCIES), "--list"])
        if missing is None:
            self.ui.error(UNSUPPORTED)
            return 1
        if not missing:
            return 0
        listing = "\n".join("  • " + package for package in missing)
        if not self.ui.ask(PACKAGES.format(packages=listing), "Install packages", "Cancel"):
            return CANCELLED
        stage("Installing system packages (administrator password requested)")
        if self.runner(["bash", str(DEPENDENCIES), "--yes"]) != 0:
            self.ui.error(PACKAGES_FAILED)
            return 1
        if not self.runner.dry_run and self.runner.query(["bash", str(DEPENDENCIES), "--list"]):
            self.ui.error("Some system packages are still missing. Nothing else was changed.")
            return 1
        return 0

    def accept_license(self) -> int:
        self.ui.info(DOWNLOAD)
        stage("Downloading the official Stream Deck installer from Elgato")
        with tempfile.TemporaryDirectory(prefix="streamdeck-license-") as directory:
            text = Path(directory) / "license.txt"
            code = self.runner(["bash", str(INSTALLER), "license", str(text)])
            if self.runner.dry_run:
                text.write_text("(dry run) Elgato's license agreement is shown here.\n")
            if code == 0 and text.is_file():
                self.ui.document(text, "Elgato End User License Agreement")
                question = LICENSE_QUESTION
            elif code == 3:
                if self.ui.ask(
                    "Open Elgato's terms in your web browser?", "Open terms", "Skip"
                ) and shutil.which("xdg-open"):
                    self.runner.start(["xdg-open", TERMS_URL])
                question = LICENSE_FALLBACK.format(url=TERMS_URL)
            else:
                self.ui.error(
                    "The Stream Deck installer could not be downloaded or verified. Check "
                    "the internet connection and try again."
                )
                return 1
        if not self.ui.ask(question, "I accept", "I do not accept"):
            self.ui.info(DECLINED)
            return CANCELLED
        return 0

    def install_streamdeck(self) -> int:
        result = self.accept_license()
        if result:
            return result
        command = ["bash", str(INSTALLER), "install"]
        if self.ui.ask(FIREWALL, "Use the workaround (recommended)", "Try without it"):
            command.append("--allow-firewall-workaround")
        stage("Installing the official Stream Deck app in Wine (several minutes)")
        if self.runner(command) != 0 or not (self.runner.dry_run or self.streamdeck_installed()):
            self.ui.error(INSTALL_FAILED)
            return 1
        return 0

    def deckbridge(self) -> int:
        current = set(self.runner.query([sys.executable, str(FEATURE_TOOL), "--show"]) or ())
        items = [
            (tag, label + (" [native]" if tag in NATIVE_FEATURES else ""), tag in current)
            for tag, label in FEATURES
        ]
        selected = self.ui.checklist(FEATURE_TEXT, items)
        if selected is None:
            return CANCELLED
        known = {tag for tag, _label in FEATURES}
        chosen = sorted(tag for tag in selected if tag in known)
        stage("Installing DeckBridge")
        command = [sys.executable, str(SETUP), "--features", ",".join(chosen) or "none"]
        if self.runner(command) != 0:
            self.ui.error(SETUP_FAILED)
            return 1
        return 0

    def finish(self) -> int:
        autostart = self.config / "autostart/streamdeck-wine.desktop"
        if not autostart.exists() and self.ui.ask(AUTOSTART, "Start at login", "No"):
            if self.runner(["bash", str(INSTALLER), "autostart-enable", "--approved"]) != 0:
                self.ui.error("Automatic start could not be enabled; everything else is ready.")
        if self.ui.ask(FINISHED, "Start now", "Close"):
            bridge = self.home / ".local/bin/deckbridge"
            if bridge.is_file():
                self.runner.start([str(bridge), "streamdeck"])
            else:
                self.runner.start([str(self.home / ".local/bin/streamdeck-wine"), "--menu"])
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="Show the steps without running them"
    )
    parser.add_argument("--ui", choices=("auto", "kdialog", "zenity", "terminal"), default="auto")
    args = parser.parse_args(argv)
    if os.getuid() == 0:
        print("Run the wizard as your desktop user, not as root.", file=sys.stderr)
        return 1
    try:
        dialogs = choose_dialogs(args.ui)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    try:
        result = Wizard(dialogs, Runner(args.dry_run)).run()
    except KeyboardInterrupt:
        return CANCELLED
    if result == CANCELLED:
        print("\nThe wizard was cancelled.")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
