"""The launcher window: status, versions, translation-layer switches, diagnostics, settings."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QIcon, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from launcher import backend

ICON = backend.ROOT / "launcher/sdecklinux.svg"
SECTIONS = {
    "features": "Stream Deck app",
    "compat.sdeck.webview": "Plugin settings pages (WebEngine)",
    "compat.windows.fonts": "Fonts",
    "audio": "Audio backend and permissions",
    "compat.volume_controller": "Elgato Volume Controller",
    "compat.windows.core_audio": "Windows Core Audio bridge",
    "compat.windows.media_keys": "Media keys",
}
BETA_WARNING = (
    "Stream Deck {version} has not been verified with SDeckLinux.\n\n"
    "It comes from Elgato's own update feed and its installer is checked, but plugins "
    "and DeckBridge features may not work with it yet. The Wine prefix is copied "
    "first, so you can return to the current version under Versions > Snapshots.\n\n"
    "Install the beta version?"
)
UPGRADE_NOTE = (
    "Stream Deck {current} will be replaced by {version}.\n\n"
    "A snapshot of the whole Wine prefix (profiles and settings included) is taken "
    "first. If the installation fails, the snapshot is restored automatically.\n\n"
    "Continue?"
)
FIREWALL_TIP = (
    "Elgato's installer adds a Windows Firewall rule. Wine has no Windows Firewall, "
    "so that step fails and aborts the installation. The workaround uses a local copy "
    "of the installer in which only this step may fail. The original installer and the "
    "application files are not changed, and your Linux firewall is not touched."
)


def version_text() -> str:
    try:
        return tomllib.loads((backend.ROOT / "pyproject.toml").read_text())["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "unknown"


class Jobs(QObject):
    """Runs commands one after another; only one sequence at a time."""

    busy = Signal(bool)
    output = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.process: QProcess | None = None
        self.steps: list[tuple[str, list[str]]] = []
        self.callback: Callable[[bool, int], None] | None = None

    @property
    def running(self) -> bool:
        return self.process is not None

    def run(
        self,
        steps: list[tuple[str, list[str]]],
        callback: Callable[[bool, int], None] | None = None,
    ) -> bool:
        if self.process is not None or not steps:
            return False
        self.steps = list(steps)
        self.callback = callback
        self.busy.emit(True)
        self._next()
        return True

    def _next(self) -> None:
        label, argv = self.steps.pop(0)
        self.output.emit(f"\n=== {label}\n")
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        self.process = process
        process.start(argv[0], argv[1:])

    def _read(self) -> None:
        if self.process is not None:
            self.output.emit(bytes(self.process.readAllStandardOutput()).decode(errors="replace"))

    def _error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.output.emit("The command could not be started.\n")
            self._finished(-1, QProcess.ExitStatus.CrashExit)

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        if self.process is None:
            return
        self._read()
        self.process.deleteLater()
        self.process = None
        ok = status == QProcess.ExitStatus.NormalExit and code == 0
        if ok and self.steps:
            self._next()
            return
        self.steps = []
        if not ok:
            self.output.emit(f"Failed (exit code {code}).\n")
        self.busy.emit(False)
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(ok, code)


def query(parent: QObject, argv: list[str], callback: Callable[[int, str], None]) -> None:
    """Run a read-only command in the background and hand its standard output over."""
    process = QProcess(parent)
    done = []

    def finish(code: int) -> None:
        if done:
            return
        done.append(True)
        output = bytes(process.readAllStandardOutput()).decode(errors="replace")
        process.deleteLater()
        callback(code, output)

    process.finished.connect(
        lambda code, status: finish(code if status == QProcess.ExitStatus.NormalExit else -1)
    )
    process.errorOccurred.connect(
        lambda error: finish(-1) if error == QProcess.ProcessError.FailedToStart else None
    )
    process.start(argv[0], argv[1:])


def heading(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * 1.5)
    font.setBold(True)
    label.setFont(font)
    return label


def note(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def confirm(parent: QWidget, title: str, text: str) -> bool:
    answer = QMessageBox.question(
        parent,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes


class LicenseDialog(QDialog):
    def __init__(self, parent: QWidget, version: str, text: str | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Elgato license agreement: Stream Deck {version}")
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(
            note(
                "Stream Deck is Elgato's software. Installing it means accepting Elgato's "
                "license agreement. SDeckLinux only downloads it from Elgato's server."
            )
        )
        body = QPlainTextEdit()
        body.setReadOnly(True)
        body.setPlainText(
            text
            if text
            else "The license text could not be read from the installer.\n\n"
            f"Read Elgato's terms before you continue:\n{backend.TERMS_URL}"
        )
        layout.addWidget(body, 1)
        link = QLabel(f'<a href="{backend.TERMS_URL}">Elgato terms of use (web page)</a>')
        link.setOpenExternalLinks(True)
        layout.addWidget(link)
        self.workaround = QCheckBox("Use the Wine firewall workaround (recommended)")
        self.workaround.setChecked(True)
        self.workaround.setToolTip(FIREWALL_TIP)
        layout.addWidget(self.workaround)
        buttons = QDialogButtonBox()
        accept = buttons.addButton("I accept, install", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        accept.setDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class HomePage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.main = window
        layout = QVBoxLayout(self)
        layout.addWidget(heading("SDeckLinux"))
        layout.addWidget(
            note("Elgato Stream Deck on Linux: the official app in Wine, with DeckBridge.")
        )

        self.banner = QFrame()
        self.banner.setFrameShape(QFrame.Shape.StyledPanel)
        banner = QHBoxLayout(self.banner)
        self.banner_text = note("")
        banner.addWidget(self.banner_text, 1)
        self.packages = QPushButton("Install packages…")
        self.packages.clicked.connect(window.install_dependencies)
        banner.addWidget(self.packages)
        self.banner.hide()
        layout.addWidget(self.banner)

        app = QGroupBox("Stream Deck application (Elgato, in Wine)")
        box = QVBoxLayout(app)
        self.app_status = note("")
        box.addWidget(self.app_status)
        row = QHBoxLayout()
        self.install = QPushButton("Install…")
        self.install.clicked.connect(lambda: window.start_install(None, False))
        self.launch = QPushButton("Open Stream Deck")
        self.launch.clicked.connect(window.launch)
        self.stop = QPushButton("Quit Stream Deck")
        self.stop.clicked.connect(window.stop)
        for button in (self.install, self.launch, self.stop):
            row.addWidget(button)
        row.addStretch(1)
        box.addLayout(row)
        layout.addWidget(app)

        bridge = QGroupBox("DeckBridge (Linux integration for plugins)")
        box = QVBoxLayout(bridge)
        self.bridge_status = note("")
        box.addWidget(self.bridge_status)
        row = QHBoxLayout()
        self.bridge_install = QPushButton("Install DeckBridge")
        self.bridge_install.clicked.connect(window.install_bridge)
        self.plugins = QPushButton("Plugins and features…")
        self.plugins.clicked.connect(lambda: window.show_page(2))
        row.addWidget(self.bridge_install)
        row.addWidget(self.plugins)
        row.addStretch(1)
        box.addLayout(row)
        layout.addWidget(bridge)
        layout.addStretch(1)

    def update_state(
        self, state: backend.AppState, missing: list[str] | None, running: bool
    ) -> None:
        busy = self.main.jobs.running
        if missing:
            self.banner_text.setText(
                "Missing system packages: "
                + ", ".join(missing)
                + ".\nThey are needed to download, check and install Stream Deck. "
                "Your administrator password is requested in a system window."
            )
            self.banner.show()
        elif missing is None:
            self.banner_text.setText(
                "Could not check the system packages on this distribution. "
                "See installer/README.md for the list."
            )
            self.packages.hide()
            self.banner.show()
        else:
            self.banner.hide()
        if state.version is None:
            self.app_status.setText("Not installed.")
        else:
            verified = self.main.verified(state.version)
            self.app_status.setText(
                f"Installed: {state.version} ({'verified' if verified else 'beta'})"
                + (" — running" if running else "")
                + (
                    ""
                    if state.update_check_disabled
                    else "\nElgato's own update check is active: do not update from inside the app."
                )
            )
        self.install.setVisible(state.version is None)
        self.install.setEnabled(not busy and not missing)
        self.launch.setEnabled(not busy and state.installed and not running)
        self.stop.setEnabled(not busy and state.installed and running)
        self.bridge_status.setText(
            "Installed." if state.bridge_installed else "Not installed. Plugins need DeckBridge."
        )
        self.bridge_install.setText(
            "Repair DeckBridge" if state.bridge_installed else "Install DeckBridge"
        )
        self.bridge_install.setEnabled(not busy and state.installed)
        self.plugins.setEnabled(state.bridge_installed)


class VersionsPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.main = window
        self.entries: list[backend.VersionEntry] = []
        self.shown: tuple | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(heading("Versions"))
        layout.addWidget(
            note(
                "Verified versions were tested with SDeckLinux and their installer is pinned "
                "by checksum. Newer versions from Elgato's update feed are offered as beta."
            )
        )
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Version", "Status", "Elgato channel", "Installed"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.itemSelectionChanged.connect(self.selection_changed)
        layout.addWidget(self.table, 2)
        row = QHBoxLayout()
        self.refresh_button = QPushButton("Check for versions")
        self.refresh_button.clicked.connect(self.refresh)
        self.install = QPushButton("Install selected version…")
        self.install.clicked.connect(self.install_selected)
        self.status = note("")
        row.addWidget(self.refresh_button)
        row.addWidget(self.install)
        row.addWidget(self.status, 1)
        layout.addLayout(row)

        self.update_check = QCheckBox(
            "Block the Stream Deck app's own update check (recommended: updates go through here)"
        )
        self.update_check.setToolTip(
            "Elgato's in-app update replaces the app inside Wine, where it fails and can "
            "leave Stream Deck uninstalled. Updates through SDeckLinux take a snapshot first."
        )
        self.update_check.clicked.connect(self.toggle_update_check)
        layout.addWidget(self.update_check)

        snapshots = QGroupBox("Snapshots (copies of the Wine prefix taken before an update)")
        box = QVBoxLayout(snapshots)
        self.snapshots = QListWidget()
        box.addWidget(self.snapshots)
        row = QHBoxLayout()
        self.restore = QPushButton("Restore selected snapshot…")
        self.restore.clicked.connect(self.restore_selected)
        row.addWidget(self.restore)
        row.addStretch(1)
        box.addLayout(row)
        layout.addWidget(snapshots, 1)

    def refresh(self) -> None:
        self.status.setText("Asking Elgato's update feed…")
        self.refresh_button.setEnabled(False)

        def done(code: int, output: str) -> None:
            self.refresh_button.setEnabled(True)
            try:
                if code != 0:
                    raise ValueError
                _default, self.entries = backend.parse_versions(output)
                self.status.setText("")
            except ValueError:
                self.status.setText("The version list could not be read.")
            self.main.versions_known(self.entries)
            self.fill()

        query(self, backend.installer("versions"), done)
        query(
            self,
            backend.installer("snapshots"),
            lambda code, output: self.fill_snapshots(
                backend.parse_snapshots(output) if code == 0 else []
            ),
        )

    def fill(self) -> None:
        current = self.main.state.version
        shown = (tuple(self.entries), current)
        if shown == self.shown:
            self.update_buttons()
            return
        self.shown = shown
        self.table.setRowCount(len(self.entries))
        for row, entry in enumerate(self.entries):
            values = (
                entry.version,
                "Verified" if entry.verified else "Beta",
                ", ".join(entry.channels),
                "Yes" if entry.version == current else "",
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.selection_changed()

    def fill_snapshots(self, snapshots: list[tuple[str, str]]) -> None:
        self.snapshots.clear()
        for name, version in snapshots:
            item = QListWidgetItem(f"{name[:8]} {name[9:15]} — Stream Deck {version}")
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.snapshots.addItem(item)
        self.update_buttons()

    def selected(self) -> backend.VersionEntry | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self.entries[rows[0].row()] if rows else None

    def selection_changed(self) -> None:
        self.update_buttons()

    def update_buttons(self) -> None:
        busy = self.main.jobs.running
        entry = self.selected()
        current = self.main.state.version
        allowed = entry is not None and (
            current is None or backend.compare(entry.version, current) > 0
        )
        self.install.setEnabled(not busy and allowed and not self.main.missing)
        if (
            entry is not None
            and current is not None
            and backend.compare(entry.version, current) < 0
        ):
            self.install.setToolTip("Older versions are reached by restoring a snapshot.")
        else:
            self.install.setToolTip("")
        self.restore.setEnabled(not busy and self.snapshots.currentItem() is not None)
        self.update_check.setEnabled(not busy and self.main.state.installed)
        self.update_check.setChecked(self.main.state.update_check_disabled)

    def install_selected(self) -> None:
        entry = self.selected()
        if entry is not None:
            self.main.start_install(entry.version, not entry.verified)

    def restore_selected(self) -> None:
        item = self.snapshots.currentItem()
        if item is None:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if not confirm(
            self,
            "Restore snapshot",
            f"Replace the current Wine prefix with snapshot {name}?\n\n"
            "The current prefix is kept next to it, nothing is deleted.",
        ):
            return
        self.main.stop_then(
            [("Restoring the snapshot", backend.restore_command(name))], refresh_versions=True
        )

    def toggle_update_check(self, checked: bool) -> None:
        self.main.stop_then(
            [("Changing the update check", backend.update_check_command(checked))],
        )


class PluginsPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.main = window
        self.features = backend.feature_registry()
        self.original: str | None = None
        self.working: str | None = None
        self.feature_boxes: dict[str, QCheckBox] = {}
        self.key_boxes: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(heading("Plugins and features"), 1)
        self.advanced = QCheckBox("Advanced view")
        self.advanced.toggled.connect(self.show_advanced)
        top.addWidget(self.advanced)
        layout.addLayout(top)
        layout.addWidget(
            note(
                "Turn the translation layer on or off for each plugin. Each switch also "
                "grants only the audio permissions it needs. The advanced view shows every "
                "single setting; turning one off also turns off what depends on it."
            )
        )
        self.missing = note("DeckBridge is not installed yet. Install it on the Home page.")
        layout.addWidget(self.missing)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.content = QVBoxLayout(content)
        for group, title in self.features.GROUPS.items():
            box = QGroupBox(title)
            inner = QVBoxLayout(box)
            for name, feature in self.features.FEATURES.items():
                if feature.group != group:
                    continue
                check = QCheckBox(feature.title + ("  [native helper]" if feature.native else ""))
                check.setToolTip(self.feature_tip(feature))
                check.clicked.connect(lambda checked, name=name: self.toggle_feature(name, checked))
                inner.addWidget(check)
                self.feature_boxes[name] = check
            self.content.addWidget(box)

        self.advanced_box = QGroupBox("Advanced: individual settings")
        inner = QVBoxLayout(self.advanced_box)
        section = None
        for key, entry in self.features.KEYS.items():
            if entry.section != section:
                section = entry.section
                label = QLabel(SECTIONS.get(section, section))
                font = label.font()
                font.setBold(True)
                label.setFont(font)
                inner.addWidget(label)
            check = QCheckBox(f"{entry.title}   ({key})")
            tip = f"Default: {'on' if entry.default else 'off'}"
            if entry.depends:
                tip += "\nNeeds: " + ", ".join(entry.depends)
            check.setToolTip(tip)
            check.clicked.connect(lambda checked, key=key: self.toggle_key(key, checked))
            inner.addWidget(check)
            self.key_boxes[key] = check
        self.advanced_box.hide()
        self.content.addWidget(self.advanced_box)
        self.content.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        row = QHBoxLayout()
        self.pending = note("")
        row.addWidget(self.pending, 1)
        self.discard = QPushButton("Discard")
        self.discard.clicked.connect(self.reload)
        self.apply = QPushButton("Apply")
        self.apply.clicked.connect(self.apply_changes)
        row.addWidget(self.discard)
        row.addWidget(self.apply)
        layout.addLayout(row)
        self.reload()

    def feature_tip(self, feature) -> str:
        lines = [f"{key} = {str(value).lower()}" for key, value in feature.on]
        if feature.requires:
            lines.append("Permissions: " + ", ".join(feature.requires))
        if feature.implies:
            lines.append("Also turns on: " + ", ".join(feature.implies))
        return "\n".join(lines)

    def show_advanced(self, shown: bool) -> None:
        self.advanced_box.setVisible(shown)

    def reload(self) -> None:
        self.original = backend.read_config(self.main.paths)
        self.working = self.original
        self.render()

    def render(self) -> None:
        available = self.working is not None
        self.missing.setVisible(not available)
        state = self.features.describe(self.working) if available else None
        original = self.features.describe(self.original) if available else None
        for name, check in self.feature_boxes.items():
            check.setEnabled(available and not self.main.jobs.running)
            if state is None:
                continue
            feature = self.features.FEATURES[name]
            own = all(state["keys"][key] is value for key, value in feature.on)
            partial = own and not state["features"][name]
            check.setTristate(partial)
            check.setCheckState(
                Qt.CheckState.PartiallyChecked
                if partial
                else Qt.CheckState.Checked
                if state["features"][name]
                else Qt.CheckState.Unchecked
            )
            if partial:
                check.setToolTip(self.feature_tip(feature) + "\nSome permissions are off.")
            self.mark(check, state["features"][name] != original["features"][name])
        for key, check in self.key_boxes.items():
            check.setEnabled(available and not self.main.jobs.running)
            if state is None:
                continue
            value = state["keys"][key]
            check.setChecked(value is True)
            self.mark(check, value != original["keys"][key])
        changed = available and self.working != self.original
        self.pending.setText("Unsaved changes." if changed else "")
        self.apply.setEnabled(changed and not self.main.jobs.running)
        self.discard.setEnabled(changed)

    @staticmethod
    def mark(check: QCheckBox, changed: bool) -> None:
        font = check.font()
        font.setItalic(changed)
        check.setFont(font)

    def change(self, transform: Callable[[str], str]) -> None:
        if self.working is None:
            return
        try:
            self.working = transform(self.working)
        except (ValueError, tomllib.TOMLDecodeError) as error:
            QMessageBox.warning(self, "Change refused", str(error))
        self.render()

    def toggle_feature(self, name: str, checked: bool) -> None:
        self.change(lambda text: self.features.apply_states(text, {name: checked}))

    def toggle_key(self, key: str, checked: bool) -> None:
        self.change(lambda text: self.features.set_keys(text, {key: checked}))

    def apply_changes(self) -> None:
        if self.original is None or self.working is None:
            return
        try:
            backend.write_config(self.main.paths, self.original, self.working)
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, "Settings not saved", str(error))
            return
        except Exception as error:
            QMessageBox.warning(self, "Settings not saved", f"Invalid configuration: {error}")
            return
        self.reload()

        def done(ok: bool, _code: int) -> None:
            self.main.refresh()
            if ok:
                message = "Settings applied."
                if self.main.is_running:
                    message += " Quit and reopen Stream Deck to use them."
                self.main.statusBar().showMessage(message, 15000)
            else:
                QMessageBox.warning(
                    self,
                    "DeckBridge",
                    "The settings were saved, but applying them failed. See the log below.",
                )

        self.main.jobs.run([("Applying DeckBridge settings", backend.setup_command())], done)


class DiagnosticsPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.main = window
        layout = QVBoxLayout(self)
        layout.addWidget(heading("Diagnostics"))
        layout.addWidget(
            note(
                "The checks only read the system. Their output can contain device "
                "identifiers and paths of your home folder: review it before sharing."
            )
        )
        row = QHBoxLayout()
        self.check = QPushButton("Run checks")
        self.check.clicked.connect(self.run_checks)
        logs = QPushButton("Open log folder")
        logs.clicked.connect(self.open_logs)
        row.addWidget(self.check)
        row.addWidget(logs)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)

    def run_checks(self) -> None:
        steps = [
            (f"Check {index + 1}", command)
            for index, command in enumerate(backend.diagnose_commands(self.main.paths))
        ]
        self.main.jobs.run(steps)

    def open_logs(self) -> None:
        folder = self.main.paths.logs
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            self.main.statusBar().showMessage("No logs yet.", 5000)


class SettingsPage(QWidget):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.main = window
        layout = QVBoxLayout(self)
        layout.addWidget(heading("Settings"))
        self.autostart = QCheckBox("Start Stream Deck when I log in")
        self.autostart.clicked.connect(self.toggle_autostart)
        layout.addWidget(self.autostart)
        self.menu = QCheckBox("Show SDeckLinux in the application menu")
        self.menu.clicked.connect(self.toggle_menu)
        layout.addWidget(self.menu)
        about = QGroupBox("About")
        box = QVBoxLayout(about)
        box.addWidget(
            note(
                f"SDeckLinux {version_text()} — MIT license.\n\n"
                "The Stream Deck application is Elgato's software under Elgato's own "
                "license. It is not part of SDeckLinux: the installer downloads it from "
                "Elgato's server and checks it before installing.\n\n"
                "The AppImage contains Qt for Python (LGPL-3.0); its license texts are "
                "included in the package."
            )
        )
        layout.addWidget(about)
        layout.addStretch(1)

    def update_state(self, state: backend.AppState) -> None:
        busy = self.main.jobs.running
        self.autostart.setChecked(state.autostart)
        self.autostart.setEnabled(not busy and state.installed)
        self.menu.setChecked(backend.menu_entry_ours(self.main.paths))
        appimage = os.environ.get("APPIMAGE", "")
        self.menu.setEnabled(bool(appimage) or self.menu.isChecked())
        if not appimage:
            self.menu.setToolTip("Available when SDeckLinux runs as an AppImage.")

    def toggle_autostart(self, checked: bool) -> None:
        self.main.jobs.run(
            [("Changing autostart", backend.autostart_command(checked))],
            lambda _ok, _code: self.main.refresh(),
        )

    def toggle_menu(self, checked: bool) -> None:
        paths = self.main.paths
        try:
            if checked:
                icon = paths.data / "sdecklinux/sdecklinux.svg"
                icon.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                shutil.copyfile(ICON, icon)
                text = backend.menu_entry(os.environ.get("APPIMAGE", ""), str(icon))
                if paths.menu_entry.exists() and not backend.menu_entry_ours(paths):
                    raise ValueError("Another menu entry with this name exists; preserved.")
                paths.menu_entry.parent.mkdir(parents=True, exist_ok=True)
                paths.menu_entry.write_text(text)
                paths.menu_entry.chmod(0o600)
            elif backend.menu_entry_ours(paths):
                paths.menu_entry.unlink()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Menu entry", str(error))
        self.update_state(self.main.state)


class MainWindow(QMainWindow):
    def __init__(self, paths: backend.Paths | None = None, background: bool = True) -> None:
        super().__init__()
        self.paths = paths or backend.Paths.from_environment()
        self.state = backend.app_state(self.paths)
        self.missing: list[str] | None = []
        self.is_running = False
        self.verified_versions = {"7.6.1.23033"}
        self.jobs = Jobs(self)
        self.setWindowTitle("SDeckLinux")
        if ICON.is_file():
            self.setWindowIcon(QIcon(str(ICON)))
        self.resize(1000, 720)

        self.nav = QListWidget()
        self.nav.setFixedWidth(180)
        for title, icon in (
            ("Home", "go-home"),
            ("Versions", "system-software-update"),
            ("Plugins", "preferences-plugin"),
            ("Diagnostics", "dialog-information"),
            ("Settings", "preferences-system"),
        ):
            self.nav.addItem(QListWidgetItem(QIcon.fromTheme(icon), title))
        self.pages = QStackedWidget()
        self.home = HomePage(self)
        self.versions = VersionsPage(self)
        self.plugins = PluginsPage(self)
        self.diagnostics = DiagnosticsPage(self)
        self.settings = SettingsPage(self)
        for page in (self.home, self.versions, self.plugins, self.diagnostics, self.settings):
            self.pages.addWidget(page)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setFont(QFont("monospace"))
        self.log.setPlaceholderText("Output of installations and checks appears here.")
        top = QWidget()
        row = QHBoxLayout(top)
        row.addWidget(self.nav)
        row.addWidget(self.pages, 1)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self.log)
        splitter.setSizes([520, 200])
        self.setCentralWidget(splitter)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setMaximumWidth(160)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)

        self.jobs.output.connect(self.append_log)
        self.jobs.busy.connect(self.busy_changed)
        self.nav.setCurrentRow(0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll_running)
        self.background = background
        self.refresh()
        if background:
            # Reads only: the package check, Elgato's version feed, the process list.
            self.timer.start(5000)
            self.check_dependencies()
            self.versions.refresh()

    # State

    def verified(self, version: str) -> bool:
        return version in self.verified_versions

    def versions_known(self, entries: list[backend.VersionEntry]) -> None:
        self.verified_versions |= {entry.version for entry in entries if entry.verified}
        self.update_pages()

    def refresh(self) -> None:
        self.state = backend.app_state(self.paths)
        self.poll_running()
        self.update_pages()

    def update_pages(self) -> None:
        self.home.update_state(self.state, self.missing, self.is_running)
        self.versions.fill()
        self.settings.update_state(self.state)
        self.plugins.render()

    def poll_running(self) -> None:
        if not self.state.installed or not self.background:
            return

        def done(code: int, output: str) -> None:
            running = code == 0 and backend.running(output)
            if running != self.is_running:
                self.is_running = running
                self.update_pages()

        query(self, [sys.executable, str(backend.PROCESS_STATUS)], done)

    def check_dependencies(self) -> None:
        def done(code: int, output: str) -> None:
            self.missing = backend.parse_packages(output) if code == 0 else None
            self.update_pages()

        query(self, backend.dependencies_list_command(), done)

    def busy_changed(self, busy: bool) -> None:
        self.progress.setVisible(busy)
        self.update_pages()

    def append_log(self, text: str) -> None:
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        self.log.insertPlainText(text)
        self.log.ensureCursorVisible()

    def show_page(self, index: int) -> None:
        self.nav.setCurrentRow(index)

    # Actions

    def install_dependencies(self) -> None:
        if not self.missing:
            return
        if not confirm(
            self,
            "Install system packages",
            "These packages will be installed with your distribution's package manager:\n\n"
            + "\n".join(self.missing)
            + "\n\nA system window asks for your administrator password.",
        ):
            return
        self.jobs.run(
            [("Installing system packages", backend.dependencies_install_command())],
            lambda _ok, _code: self.check_dependencies(),
        )

    def stop_then(self, steps: list[tuple[str, list[str]]], refresh_versions: bool = False) -> None:
        """Quit Stream Deck first when it runs (after asking), then run the steps."""
        if self.is_running:
            if not confirm(self, "Stream Deck is running", "Quit Stream Deck to continue?"):
                self.update_pages()
                return
            steps = [("Quitting Stream Deck", backend.installer("stop")), *steps]

        def done(_ok: bool, _code: int) -> None:
            self.refresh()
            self.check_dependencies()
            if refresh_versions:
                self.versions.refresh()

        self.jobs.run(steps, done)

    def start_install(self, version: str | None, beta: bool) -> None:
        if self.missing:
            self.install_dependencies()
            return
        version = version or "7.6.1.23033"
        current = self.state.version
        if beta and not confirm(self, "Beta version", BETA_WARNING.format(version=version)):
            return
        if current is not None and not confirm(
            self, "Update Stream Deck", UPGRADE_NOTE.format(current=current, version=version)
        ):
            return
        folder = Path(tempfile.mkdtemp(prefix="sdecklinux-license-"))
        target = folder / "license.txt"
        steps = [
            (
                "Downloading and checking the official installer from Elgato",
                backend.license_command(version, beta, target),
            )
        ]

        def ready(ok: bool, code: int) -> None:
            text = target.read_text(errors="replace") if ok and target.is_file() else None
            shutil.rmtree(folder, ignore_errors=True)
            if not ok and code != 3:
                QMessageBox.warning(
                    self,
                    "Download failed",
                    "The official installer could not be downloaded or checked. See the log below.",
                )
                return
            dialog = LicenseDialog(self, version, text)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            install = backend.install_command(
                version, beta, current is not None, dialog.workaround.isChecked()
            )
            steps = [(f"Installing Stream Deck {version}", install)]
            if not self.state.bridge_installed:
                steps.append(("Installing DeckBridge", backend.setup_command()))
            self.stop_then(steps, refresh_versions=True)

        self.jobs.run(steps, ready)

    def install_bridge(self) -> None:
        self.jobs.run(
            [("Installing DeckBridge", backend.setup_command())],
            lambda _ok, _code: (self.refresh(), self.plugins.reload()),
        )

    def launch(self) -> None:
        command = backend.launch_command(self.paths)
        if QProcess.startDetached(command[0], command[1:])[0]:
            self.statusBar().showMessage("Starting Stream Deck…", 10000)
        else:
            QMessageBox.warning(self, "Stream Deck", "Stream Deck could not be started.")

    def stop(self) -> None:
        self.jobs.run(
            [("Quitting Stream Deck", backend.installer("stop"))],
            lambda _ok, _code: self.refresh(),
        )

    def closeEvent(self, event) -> None:
        if self.jobs.running and not confirm(
            self,
            "Operation in progress",
            "An operation is still running. Closing now can leave it unfinished. Close anyway?",
        ):
            event.ignore()
            return
        event.accept()


def run(argv: list[str], bundled: bool = False) -> int:
    theme_set = False
    if bundled and "QT_QPA_PLATFORMTHEME" not in os.environ:
        # The bundled Qt cannot load the desktop's own theme plugin; the portal
        # still provides light/dark preference and file dialogs.
        os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"
        theme_set = True
    app = QApplication(argv)
    if theme_set:
        del os.environ["QT_QPA_PLATFORMTHEME"]
    if bundled:
        app.setStyle("Fusion")
    app.setApplicationName("SDeckLinux")
    app.setDesktopFileName("sdecklinux")
    window = MainWindow()
    window.show()
    return app.exec()


def smoke(paths: backend.Paths) -> MainWindow:
    """The window without background queries (used by the tests)."""
    QApplication.instance() or QApplication([])
    return MainWindow(paths, background=False)
