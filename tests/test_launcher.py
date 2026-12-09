"""Launcher state readers and command builders; the window itself when Qt is available."""

import json
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from launcher import backend
from tests.test_features import DEFAULT as CONFIG
from tools import build_appimage

try:
    import PySide6  # noqa: F401

    QT = True
except ImportError:
    QT = False


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.paths = backend.Paths.from_environment({"HOME": str(self.home)})

    def install_app(self, version="7.6.1.23033"):
        self.paths.app.parent.mkdir(parents=True)
        self.paths.app.write_bytes(b"MZ")
        (self.paths.base / "installed.json").write_text(json.dumps({"ProductVersion": version}))

    def write_config(self):
        self.paths.bridge_config.parent.mkdir(parents=True)
        self.paths.bridge_config.write_text(CONFIG)
        self.paths.bridge_config.chmod(0o600)


class StateTests(Fixture):
    def test_paths_follow_absolute_xdg_variables_only(self):
        paths = backend.Paths.from_environment(
            {"HOME": "/h", "XDG_DATA_HOME": "/d", "XDG_CONFIG_HOME": "relative"}
        )
        self.assertEqual(paths.base, Path("/d/streamdeck-wine"))
        self.assertEqual(paths.bridge_config, Path("/h/.config/deckbridge/config.toml"))

    def test_installed_version_needs_the_application_and_a_valid_version(self):
        self.assertIsNone(backend.installed_version(self.paths))
        self.install_app()
        self.assertEqual(backend.installed_version(self.paths), "7.6.1.23033")
        (self.paths.base / "installed.json").write_text('{"ProductVersion": "7.6.1; x"}')
        self.assertIsNone(backend.installed_version(self.paths))

    def test_update_check_is_read_from_its_registry_section_only(self):
        self.paths.prefix.mkdir(parents=True)
        registry = self.paths.prefix / "user.reg"
        registry.write_text(
            "[Software\\\\Other] 1\n"
            '"background_check_for_update_disabled"="true"\n'
            "[Software\\\\Elgato Systems GmbH\\\\StreamDeck] 1796776346\n"
            "#time=1dd8774c443c4e4\n"
            '"hasBeenLaunchedBefore"="true"\n'
        )
        self.assertFalse(backend.update_check_disabled(self.paths))
        with registry.open("a") as stream:
            stream.write('"background_check_for_update_disabled"="true"\n')
        self.assertTrue(backend.update_check_disabled(self.paths))

    def test_symlinked_state_files_are_ignored(self):
        self.paths.base.mkdir(parents=True)
        target = self.home / "elsewhere.json"
        target.write_text('{"ProductVersion": "7.6.1.23033"}')
        (self.paths.base / "installed.json").symlink_to(target)
        self.assertIsNone(backend.read_small(self.paths.base / "installed.json"))

    def test_command_output_parsers_skip_log_lines(self):
        listing = {
            "default": "7.6.1.23033",
            "versions": [
                {"version": "8.0.0.24582", "verified": False, "channels": ["Manual"]},
                {"version": "bad", "verified": True, "channels": []},
            ],
        }
        output = "[2026-12-09T01:00:00+01:00] Version gate passed\n" + json.dumps(listing)
        default, entries = backend.parse_versions(output)
        self.assertEqual(default, "7.6.1.23033")
        self.assertEqual(entries, [backend.VersionEntry("8.0.0.24582", False, ("Manual",))])
        snapshots = "[log] line\n20261209-015537-7.6.1.23033\t7.6.1.23033\nbad\tline\n"
        self.assertEqual(
            backend.parse_snapshots(snapshots), [("20261209-015537-7.6.1.23033", "7.6.1.23033")]
        )
        self.assertEqual(
            backend.parse_packages("msitools\n7zip\nNot a package\n"), ["msitools", "7zip"]
        )

    def test_version_comparison(self):
        self.assertEqual(backend.compare("8.0.0.24582", "7.6.1.23033"), 1)
        self.assertEqual(backend.compare("7.6.1.23033", "7.6.1.23033"), 0)
        self.assertEqual(backend.compare("7.10.0.1", "7.9.9.9"), 1)


class CommandTests(Fixture):
    def test_install_command_carries_only_explicit_options(self):
        command = backend.install_command("8.0.0.24582", True, True, True)
        self.assertEqual(command[:3], ["bash", str(backend.INSTALLER), "install"])
        self.assertEqual(
            command[3:],
            ["--version", "8.0.0.24582", "--beta", "--upgrade", "--allow-firewall-workaround"],
        )
        self.assertNotIn("--beta", backend.install_command("7.6.1.23033", False, False, False))

    def test_untrusted_values_never_reach_a_command(self):
        with self.assertRaises(ValueError):
            backend.install_command("8.0.0.1 --allow-admin", True, False, False)
        with self.assertRaises(ValueError):
            backend.restore_command("../prefix")
        with self.assertRaises(ValueError):
            backend.menu_entry('/apps/x"; rm', "/icon.svg")

    def test_launch_prefers_deckbridge_when_installed(self):
        self.assertEqual(backend.launch_command(self.paths)[2], "launch")
        self.paths.bridge.parent.mkdir(parents=True)
        self.paths.bridge.write_text("#!/bin/sh\n")
        self.paths.bridge.chmod(0o700)
        self.assertEqual(backend.launch_command(self.paths), [str(self.paths.bridge), "streamdeck"])

    def test_menu_entry_is_recognized_by_its_marker(self):
        self.paths.menu_entry.parent.mkdir(parents=True)
        self.paths.menu_entry.write_text("[Desktop Entry]\nName=Other\n")
        self.assertFalse(backend.menu_entry_ours(self.paths))
        self.paths.menu_entry.write_text(backend.menu_entry("/apps/SDeckLinux.AppImage", "/i.svg"))
        self.assertTrue(backend.menu_entry_ours(self.paths))


class ConfigTests(Fixture):
    def test_write_config_validates_backs_up_and_detects_concurrent_changes(self):
        self.write_config()
        features = backend.feature_registry()
        original = backend.read_config(self.paths)
        updated = features.apply_states(original, {"media-keys": True})
        self.assertTrue(backend.write_config(self.paths, original, updated))
        self.assertIn("media-keys", features.enabled(self.paths.bridge_config.read_text()))
        backups = list((self.paths.state / "deckbridge/backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual(stat.S_IMODE(self.paths.bridge_config.stat().st_mode), 0o600)
        with self.assertRaisesRegex(ValueError, "changed meanwhile"):
            backend.write_config(self.paths, original, updated)


class AppImageTests(unittest.TestCase):
    def test_wheel_extraction_refuses_paths_outside_the_target(self):
        with tempfile.TemporaryDirectory() as folder:
            wheel = Path(folder) / "bad.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("../escape.py", "")
            with self.assertRaises(RuntimeError):
                build_appimage.extract_wheel(wheel, Path(folder) / "target")
            self.assertFalse((Path(folder) / "escape.py").exists())

    def test_app_run_isolates_python_and_checks_its_version(self):
        self.assertIn("python3 -I ", build_appimage.APPRUN)
        self.assertIn("sys.version_info < (3, 11)", build_appimage.APPRUN)

    def test_downloads_are_pinned(self):
        for item in (build_appimage.SHIBOKEN, build_appimage.PYSIDE, build_appimage.RUNTIME):
            self.assertTrue(item.url.startswith("https://"))
            self.assertRegex(item.sha256, "^[0-9a-f]{64}$")


@unittest.skipUnless(QT, "Qt for Python is not installed")
class WindowTests(Fixture):
    def setUp(self):
        super().setUp()
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from launcher import ui

        self.ui = ui

    def test_window_without_installation(self):
        window = self.ui.smoke(self.paths)
        self.assertTrue(window.home.install.isVisible() or not window.isVisible())
        self.assertFalse(window.home.launch.isEnabled())
        self.assertTrue(window.plugins.missing.isVisibleTo(window.plugins))

    def test_plugin_switches_preview_without_writing(self):
        self.install_app()
        self.write_config()
        before = self.paths.bridge_config.read_text()
        window = self.ui.smoke(self.paths)
        plugins = window.plugins
        plugins.toggle_feature("volume-controller", True)
        self.assertTrue(plugins.key_boxes["audio.allow_write"].isChecked())
        self.assertTrue(plugins.apply.isEnabled())
        plugins.toggle_key("audio.enabled", False)
        self.assertFalse(plugins.feature_boxes["volume-controller"].isChecked())
        plugins.reload()
        self.assertFalse(plugins.apply.isEnabled())
        self.assertEqual(self.paths.bridge_config.read_text(), before)


if __name__ == "__main__":
    unittest.main()
