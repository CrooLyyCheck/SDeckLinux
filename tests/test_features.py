"""Named feature switches edit only their own keys of the private configuration."""

import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from deckbridge.config import load
from tools import features
from tools.setup import setup

PREFIX = "/home/user/.local/share/streamdeck-wine/prefix"
DEFAULT = f"""version = 1
[wine]
prefix = "{PREFIX}"
executable = "{PREFIX}/drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe"
command = "/usr/bin/wine"
[features]
deep_links = true
[applications]
[urls]
[compat.sdeck.webview]
renderer_sandbox = false
software_rendering = true
[compat.windows.fonts]
enabled = true
[compat.windows.core_audio]
enabled = false
default_output = false
[compat.windows.media_keys]
enabled = false
"""


APP = {"deep-links", "webview-compatible", "font-fallback"}


class FeatureTextTests(unittest.TestCase):
    def test_default_configuration_has_only_app_features(self):
        self.assertEqual(features.enabled(DEFAULT), APP)
        self.assertEqual(set(features.describe(DEFAULT)["keys"]), set(features.KEYS))

    def test_media_keys_add_their_switch_and_output_permission(self):
        data = tomllib.loads(features.apply(DEFAULT, {"media-keys"}))
        self.assertIs(data["compat"]["windows"]["media_keys"]["enabled"], True)
        self.assertEqual(data["audio"], {"enabled": True, "allow_output_write": True})
        self.assertIs(data["compat"]["windows"]["core_audio"]["enabled"], False)

    def test_audio_switcher_implies_device_control(self):
        text = features.apply(DEFAULT, {"audio-switcher"})
        self.assertEqual(features.enabled(text) - APP, {"audio-switcher", "device-control"})
        audio = tomllib.loads(text)["audio"]
        self.assertTrue(audio["allow_default_output_write"])
        self.assertTrue(audio["allow_input_write"])

    def test_every_feature_together_is_a_valid_configuration(self):
        text = features.apply(DEFAULT, set(features.FEATURES))
        self.assertEqual(features.enabled(text), set(features.FEATURES))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(text)
            path.chmod(0o600)
            config = load(path)
        self.assertTrue(config.volume_controller)
        self.assertTrue(config.windows_core_audio and config.windows_default_output)
        self.assertTrue(config.windows_media_keys)
        self.assertTrue(config.audio.allow_system_write and config.audio.allow_output_write)

    def test_disabling_turns_switches_off_and_keeps_permissions(self):
        everything = features.apply(DEFAULT, set(features.FEATURES))
        text = features.apply(everything, {"media-keys"})
        data = tomllib.loads(text)
        self.assertEqual(features.enabled(text) - APP, {"media-keys"})
        self.assertIs(data["compat"]["volume_controller"]["enabled"], False)
        self.assertIs(data["compat"]["windows"]["core_audio"]["default_output"], False)
        self.assertIs(data["audio"]["allow_system_write"], True)

    def test_comments_and_unrelated_keys_are_preserved(self):
        original = DEFAULT.replace(
            "[compat.windows.media_keys]\n", "# my note\n[compat.windows.media_keys]\n"
        )
        original += '\n[audio]\nallowed_apps = ["firefox"]\nenabled = false\n'
        text = features.apply(original, {"volume-controller"})
        self.assertIn("# my note\n[compat.windows.media_keys]\n", text)
        data = tomllib.loads(text)
        self.assertEqual(data["audio"]["allowed_apps"], ["firefox"])
        self.assertIs(data["audio"]["enabled"], True)
        self.assertEqual(text.count("[audio]"), 1)
        self.assertEqual(tomllib.loads(features.apply(text, {"volume-controller"})), data)

    def test_unsupported_layout_is_refused(self):
        dotted = (
            DEFAULT.replace("[compat.windows.media_keys]\nenabled = false\n", "")
            + "[compat]\nwindows.media_keys.enabled = false\n"
        )
        with self.assertRaises(ValueError):
            features.apply(dotted, {"media-keys"})

    def test_checklist_selection_keeps_app_features(self):
        text = features.apply_states(DEFAULT, {"deep-links": False})
        text = features.apply(text, {"media-keys"})
        self.assertEqual(
            features.enabled(text), {"media-keys", "webview-compatible", "font-fallback"}
        )

    def test_sandboxed_webview_mode(self):
        text = features.apply_states(DEFAULT, {"webview-compatible": False})
        webview = tomllib.loads(text)["compat"]["sdeck"]["webview"]
        self.assertEqual(webview, {"renderer_sandbox": True, "software_rendering": False})
        self.assertNotIn("webview-compatible", features.enabled(text))

    def test_switching_a_key_off_switches_off_its_dependents(self):
        everything = features.apply(DEFAULT, set(features.FEATURES))
        text = features.set_keys(everything, {"audio.enabled": False})
        keys = features.describe(text)["keys"]
        self.assertEqual(
            [key for key, value in keys.items() if value and features.KEYS[key].depends],
            [],
        )
        self.assertFalse(keys["compat.volume_controller.enabled"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(text)
            path.chmod(0o600)
            load(path)

    def test_switching_a_key_on_switches_on_its_dependencies(self):
        text = features.set_keys(DEFAULT, {"compat.windows.core_audio.default_output": True})
        keys = features.describe(text)["keys"]
        self.assertTrue(keys["compat.windows.core_audio.enabled"] and keys["audio.enabled"])
        self.assertFalse(keys["audio.allow_default_output_write"])

    def test_conflicting_key_changes_are_refused(self):
        with self.assertRaises(ValueError):
            features.set_keys(DEFAULT, {"audio.enabled": False, "audio.allow_write": True})
        with self.assertRaises(ValueError):
            features.set_keys(DEFAULT, {"audio.unknown": True})

    def test_parse_names(self):
        self.assertEqual(features.parse("none"), set())
        self.assertEqual(
            features.parse("media-keys, audio-switcher"),
            {"media-keys", "audio-switcher", "device-control"},
        )
        with self.assertRaises(ValueError):
            features.parse("media-keys,everything")


class ConfigureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "config.toml"
        self.config.write_text(DEFAULT)
        self.config.chmod(0o600)
        self.backups = self.root / "backups"

    def test_change_keeps_private_backup_of_previous_file(self):
        self.assertTrue(features.configure(self.config, {"media-keys"}, self.backups))
        self.assertEqual(features.enabled(self.config.read_text()) - APP, {"media-keys"})
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        (backup,) = self.backups.iterdir()
        self.assertEqual(backup.read_text(), DEFAULT)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_unchanged_selection_writes_nothing(self):
        self.assertFalse(features.configure(self.config, set(), self.backups))
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.config.read_text(), DEFAULT)

    def test_symlink_and_invalid_result_are_refused_without_change(self):
        link = self.root / "link.toml"
        link.symlink_to(self.config)
        with self.assertRaises(ValueError):
            features.configure(link, {"media-keys"}, self.backups)
        broken = DEFAULT.replace('command = "/usr/bin/wine"', 'command = "wine"')
        self.config.write_text(broken)
        with self.assertRaises(Exception):  # noqa: B017 - DeckBridge validation error
            features.configure(self.config, {"media-keys"}, self.backups)
        self.assertEqual(self.config.read_text(), broken)
        self.assertEqual(
            sorted(p.name for p in self.root.iterdir()), sorted(["config.toml", "link.toml"])
        )

    def test_show_lists_enabled_features(self):
        self.config.write_text(features.apply(DEFAULT, {"media-keys"}))
        with (
            patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "home-config")}),
            patch("builtins.print") as output,
        ):
            target = self.root / "home-config/deckbridge/config.toml"
            target.parent.mkdir(parents=True)
            target.write_text(self.config.read_text())
            self.assertEqual(features.main(["--show"]), 0)
        printed = [call.args[0] for call in output.call_args_list]
        self.assertEqual(printed, sorted(APP | {"media-keys"}))

    def test_command_line_switches_features_and_keys_with_backup(self):
        environment = {
            "XDG_CONFIG_HOME": str(self.root / "c"),
            "XDG_STATE_HOME": str(self.root / "s"),
        }
        target = self.root / "c/deckbridge/config.toml"
        target.parent.mkdir(parents=True)
        target.write_text(DEFAULT)
        target.chmod(0o600)
        with patch.dict(os.environ, environment), patch("builtins.print"):
            arguments = ["--set", "media-keys=on", "--set-key", "features.deep_links=false"]
            self.assertEqual(features.main(arguments), 0)
            self.assertEqual(features.main(["--set", "everything=on"]), 1)
        state = features.describe(target.read_text())
        self.assertTrue(state["features"]["media-keys"])
        self.assertFalse(state["keys"]["features.deep_links"])
        self.assertEqual(len(list((self.root / "s/deckbridge/backups").iterdir())), 1)


class SetupFeatureTests(unittest.TestCase):
    def test_first_installation_creates_config_before_applying_features(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            prefix = home / "data/streamdeck-wine/prefix"
            app = prefix / "drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe"
            app.parent.mkdir(parents=True)
            app.write_text("fixture")
            (prefix / ".streamdeck-installer-owned").write_text(
                f"streamdeck-wine installer v1:{os.getuid()}"
            )
            launcher = home / ".local/bin/streamdeck-wine"
            launcher.parent.mkdir(parents=True)
            launcher.write_text("fixture")
            launcher.chmod(0o700)
            config = home / "config/deckbridge/config.toml"

            def run(command, **_options):
                if str(command[1]).endswith("tools/install.py") and not config.exists():
                    config.parent.mkdir(parents=True)
                    config.write_text(DEFAULT.replace(PREFIX, str(prefix)))
                    config.chmod(0o600)

            environment = {
                "XDG_DATA_HOME": str(home / "data"),
                "XDG_CONFIG_HOME": str(home / "config"),
                "XDG_STATE_HOME": str(home / "state"),
            }
            with (
                patch("pathlib.Path.home", return_value=home),
                patch.dict(os.environ, environment),
                patch("tools.setup.subprocess.run", side_effect=run) as runner,
            ):
                self.assertEqual(setup(features={"media-keys"}), 0)
            commands = [call.args[0] for call in runner.call_args_list]
            self.assertEqual(commands[0], ["make", "setup"])
            self.assertTrue(str(commands[1][1]).endswith("tools/install.py"))
            self.assertEqual(commands[3], ["/usr/bin/make", "native-media-keys"])
            self.assertEqual(commands[-1], commands[1])
            self.assertEqual(features.enabled(config.read_text()) - APP, {"media-keys"})
            self.assertEqual(len(list((home / "state/deckbridge/backups").iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
