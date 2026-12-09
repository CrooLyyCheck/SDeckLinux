"""Installation wizard flow with scripted answers; nothing is installed or elevated."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import wizard

ROOT = Path(__file__).resolve().parents[1]
LICENSE_SCRIPT = ROOT / "installer/scripts/extract-license.py"
spec = importlib.util.spec_from_file_location("extract_license", LICENSE_SCRIPT)
extract_license = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract_license)


class ScriptedDialogs(wizard.Dialogs):
    def __init__(self, answers=(), selection=("media-keys",)):
        self.answers = list(answers)
        self.selection = selection
        self.shown = []

    def info(self, text):
        self.shown.append(("info", text))

    def error(self, text):
        self.shown.append(("error", text))

    def ask(self, text, yes, no):
        answer = self.answers.pop(0)
        self.shown.append(("ask", yes, answer))
        return answer

    def document(self, path, heading):
        self.shown.append(("document", path.read_text()))

    def checklist(self, text, items):
        self.shown.append(("checklist", [(tag, selected) for tag, _label, selected in items]))
        return None if self.selection is None else list(self.selection)

    def questions(self):
        return [entry[1] for entry in self.shown if entry[0] == "ask"]


class FakeRunner(wizard.Runner):
    def __init__(self, home, codes=None, missing=(), current=()):
        super().__init__(dry_run=False)
        self.home = home
        self.codes = codes or {}
        self.missing = None if missing is None else list(missing)
        self.current = list(current)
        self.commands = []
        self.started = []

    def name(self, command):
        if command[0] == "bash":
            return Path(command[1]).name + ":" + command[2]
        return Path(command[1]).name

    def __call__(self, command):
        self.commands.append(self.name(command))
        name = self.name(command)
        if name == "system-dependencies.sh:--yes":
            self.missing = []
        if name == "streamdeck-wine.sh:license" and self.codes.get(name, 0) == 0:
            Path(command[3]).write_text("Synthetic license agreement\n")
        if name == "streamdeck-wine.sh:install" and self.codes.get(name, 0) == 0:
            install_fixture(self.home)
        return self.codes.get(name, 0)

    def query(self, command):
        name = self.name(command)
        if name == "system-dependencies.sh:--list":
            return None if self.missing is None else list(self.missing)
        if name == "features.py":
            return list(self.current)
        raise AssertionError(name)

    def start(self, command):
        self.started.append(command)


def install_fixture(home):
    prefix = home / "data/streamdeck-wine/prefix"
    executable = prefix / "drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe"
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text("fixture")
    (prefix / ".streamdeck-installer-owned").write_text("fixture")
    launcher = home / ".local/bin/streamdeck-wine"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text("fixture")


class WizardFlowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        environment = patch.dict(
            os.environ,
            {"XDG_DATA_HOME": str(self.home / "data"), "XDG_CONFIG_HOME": str(self.home / "cfg")},
        )
        environment.start()
        self.addCleanup(environment.stop)
        quiet = patch("tools.wizard.stage")
        quiet.start()
        self.addCleanup(quiet.stop)

    def wizard(self, dialogs, **runner):
        self.runner = FakeRunner(self.home, **runner)
        return wizard.Wizard(dialogs, self.runner, home=self.home)

    def test_fresh_installation_asks_every_consent_in_order(self):
        # welcome, packages, license, firewall workaround, autostart, start now
        dialogs = ScriptedDialogs([True, True, True, True, False, True])
        result = self.wizard(dialogs, missing=["msitools", "7zip"]).run()
        self.assertEqual(result, 0)
        self.assertEqual(
            dialogs.questions(),
            [
                "Continue",
                "Install packages",
                "I accept",
                "Use the workaround (recommended)",
                "Start at login",
                "Start now",
            ],
        )
        self.assertIn(("document", "Synthetic license agreement\n"), dialogs.shown)
        self.assertEqual(
            self.runner.commands,
            [
                "system-dependencies.sh:--yes",
                "streamdeck-wine.sh:license",
                "streamdeck-wine.sh:install",
                "setup.py",
            ],
        )
        self.assertEqual(
            self.runner.started, [[str(self.home / ".local/bin/streamdeck-wine"), "--menu"]]
        )

    def test_declined_license_installs_nothing(self):
        dialogs = ScriptedDialogs([True, False])
        self.assertEqual(self.wizard(dialogs).run(), wizard.CANCELLED)
        self.assertEqual(self.runner.commands, ["streamdeck-wine.sh:license"])
        self.assertFalse(any(entry[0] == "checklist" for entry in dialogs.shown))

    def test_declined_packages_stop_before_download(self):
        dialogs = ScriptedDialogs([True, False])
        self.assertEqual(self.wizard(dialogs, missing=["wine"]).run(), wizard.CANCELLED)
        self.assertEqual(self.runner.commands, [])

    def test_unsupported_distribution_stops_with_explanation(self):
        dialogs = ScriptedDialogs([True])
        self.assertEqual(self.wizard(dialogs, missing=None).run(), 1)
        self.assertEqual(dialogs.shown[-1], ("error", wizard.UNSUPPORTED))
        self.assertEqual(self.runner.commands, [])

    def test_unreadable_license_falls_back_to_published_terms(self):
        # welcome, open terms?, accept terms, workaround, autostart, start now
        dialogs = ScriptedDialogs([True, False, True, False, False, False])
        result = self.wizard(dialogs, codes={"streamdeck-wine.sh:license": 3}).run()
        self.assertEqual(result, 0)
        self.assertEqual(dialogs.questions()[1:3], ["Open terms", "I accept"])
        self.assertFalse(any(entry[0] == "document" for entry in dialogs.shown))
        self.assertIn("streamdeck-wine.sh:install", self.runner.commands)

    def test_failed_download_reports_error_and_stops(self):
        dialogs = ScriptedDialogs([True])
        result = self.wizard(dialogs, codes={"streamdeck-wine.sh:license": 1}).run()
        self.assertEqual(result, 1)
        self.assertEqual(self.runner.commands, ["streamdeck-wine.sh:license"])

    def test_failed_installation_does_not_configure_deckbridge(self):
        dialogs = ScriptedDialogs([True, True, True])
        result = self.wizard(dialogs, codes={"streamdeck-wine.sh:install": 1}).run()
        self.assertEqual(result, 1)
        self.assertEqual(dialogs.shown[-1], ("error", wizard.INSTALL_FAILED))
        self.assertNotIn("setup.py", self.runner.commands)

    def test_existing_installation_keeps_app_and_preselects_current_features(self):
        install_fixture(self.home)
        autostart = self.home / "cfg/autostart/streamdeck-wine.desktop"
        autostart.parent.mkdir(parents=True)
        autostart.write_text("fixture")
        bridge = self.home / ".local/bin/deckbridge"
        bridge.write_text("fixture")
        dialogs = ScriptedDialogs([True, True], selection=["audio-switcher", "unknown"])
        result = self.wizard(dialogs, current=["media-keys"]).run()
        self.assertEqual(result, 0)
        self.assertEqual(dialogs.shown[1], ("info", wizard.ALREADY_INSTALLED))
        checklist = next(entry[1] for entry in dialogs.shown if entry[0] == "checklist")
        self.assertEqual(dict(checklist)["media-keys"], True)
        self.assertEqual(dict(checklist)["audio-switcher"], False)
        self.assertEqual(self.runner.commands, ["setup.py"])
        self.assertEqual(self.runner.started, [[str(bridge), "streamdeck"]])

    def test_setup_receives_exact_feature_selection(self):
        install_fixture(self.home)
        dialogs = ScriptedDialogs([True, False, False], selection=[])
        with patch.object(FakeRunner, "__call__", autospec=True, return_value=0) as call:
            self.wizard(dialogs).run()
        command = call.call_args_list[0].args[1]
        self.assertEqual(command[1:], [str(wizard.SETUP), "--features", "none"])

    def test_cancelled_feature_choice_stops(self):
        install_fixture(self.home)
        dialogs = ScriptedDialogs([True], selection=None)
        self.assertEqual(self.wizard(dialogs).run(), wizard.CANCELLED)
        self.assertEqual(self.runner.commands, [])

    def test_root_is_refused(self):
        with patch("os.getuid", return_value=0), patch("builtins.print"):
            self.assertEqual(wizard.main(["--ui", "terminal"]), 1)


class LauncherTests(unittest.TestCase):
    def test_desktop_entry_starts_the_wizard_next_to_it_in_a_terminal(self):
        entry = (ROOT / "install-wizard.desktop").read_text().splitlines()
        self.assertIn("Terminal=true", entry)
        self.assertIn(
            'Exec=sh -c "exec \\\\"\\\\$(dirname \\\\"\\\\$0\\\\")/install-wizard.sh\\\\"" %k',
            entry,
        )

    def test_launchers_are_executable(self):
        for name in ("install-wizard.sh", "install-wizard.desktop", "tools/wizard.py"):
            self.assertTrue(os.access(ROOT / name, os.X_OK), name)


class DryRunTests(unittest.TestCase):
    def test_dry_run_prints_without_running(self):
        runner = wizard.Runner(dry_run=True)
        with patch("subprocess.run") as run, patch("builtins.print") as output:
            self.assertEqual(runner(["bash", "installer/streamdeck-wine.sh", "install"]), 0)
            runner.start(["streamdeck-wine"])
        run.assert_not_called()
        printed = " ".join(str(call.args[0]) for call in output.call_args_list)
        self.assertIn("bash installer/streamdeck-wine.sh install", printed)


FAKE_DIALOG = """#!{python}
import json, os, sys
with open(os.environ["DIALOG_RECEIPT"], "a") as receipt:
    receipt.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write(os.environ.get("DIALOG_OUTPUT", ""))
sys.exit(int(os.environ.get("DIALOG_CODE", "0")))
"""


class DialogBackendTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.receipt = self.root / "receipt.jsonl"

    def fake(self, name, code=0, output=""):
        path = self.root / name
        path.write_text(FAKE_DIALOG.format(python=sys.executable))
        path.chmod(0o700)
        patcher = patch.dict(
            os.environ,
            {
                "DIALOG_RECEIPT": str(self.receipt),
                "DIALOG_CODE": str(code),
                "DIALOG_OUTPUT": output,
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return str(path)

    def arguments(self):
        import json

        return [json.loads(line) for line in self.receipt.read_text().splitlines()]

    def test_kdialog_yes_no_uses_custom_labels(self):
        dialogs = wizard.Kdialog(self.fake("kdialog", code=1))
        self.assertFalse(dialogs.ask("Question?", "I accept", "I do not accept"))
        self.assertEqual(
            self.arguments(),
            [
                [
                    "--title",
                    wizard.TITLE,
                    "--yes-label",
                    "I accept",
                    "--no-label",
                    "I do not accept",
                    "--yesno",
                    "Question?",
                ]
            ],
        )

    def test_kdialog_checklist_returns_selected_tags(self):
        dialogs = wizard.Kdialog(self.fake("kdialog", output="media-keys\naudio-switcher\n"))
        selected = dialogs.checklist("Pick", [("media-keys", "Keys", True), ("x", "X", False)])
        self.assertEqual(selected, ["media-keys", "audio-switcher"])
        self.assertEqual(
            self.arguments()[0][2:],
            [
                "--separate-output",
                "--checklist",
                "Pick",
                "media-keys",
                "Keys",
                "on",
                "x",
                "X",
                "off",
            ],
        )

    def test_kdialog_cancelled_checklist_is_none(self):
        dialogs = wizard.Kdialog(self.fake("kdialog", code=1))
        self.assertIsNone(dialogs.checklist("Pick", [("a", "A", False)]))

    def test_zenity_question_disables_markup(self):
        dialogs = wizard.Zenity(self.fake("zenity"))
        self.assertTrue(dialogs.ask("<b>&</b>", "Yes", "No"))
        arguments = self.arguments()[0]
        self.assertIn("--no-markup", arguments)
        self.assertEqual(arguments[arguments.index("--text") + 1], "<b>&</b>")

    def test_zenity_checklist_prints_hidden_tags(self):
        dialogs = wizard.Zenity(self.fake("zenity", output="media-keys\n"))
        self.assertEqual(
            dialogs.checklist("A & B", [("media-keys", "Keys", False)]), ["media-keys"]
        )
        arguments = self.arguments()[0]
        self.assertEqual(arguments[arguments.index("--text") + 1], "A &amp; B")
        self.assertEqual(arguments[-3:], ["FALSE", "media-keys", "Keys"])

    def test_terminal_answers(self):
        answers = iter(["maybe", "y", "1 2", ""])
        dialogs = wizard.Terminal(read=lambda _prompt: next(answers))
        with patch("builtins.print"):
            self.assertTrue(dialogs.ask("Question?", "Yes", "No"))
            selected = dialogs.checklist("Pick", [("a", "A", True), ("b", "B", False)])
        self.assertEqual(selected, ["b"])

    def test_terminal_end_of_input_means_no(self):
        def closed(_prompt):
            raise EOFError

        dialogs = wizard.Terminal(read=closed)
        with patch("builtins.print"):
            self.assertFalse(dialogs.ask("Question?", "Yes", "No"))
            self.assertIsNone(dialogs.checklist("Pick", [("a", "A", True)]))


class LicenseExtractionTests(unittest.TestCase):
    RTF = (
        rb"{\rtf1\ansi\ansicpg1252\uc1\deff0{\fonttbl{\f0 Times New Roman;}}"
        rb"{\colortbl;\red0\green0\blue0;}{\*\generator Fixture;}"
        rb"{\info{\title Hidden}}\pard\b End User License Agreement\b0\par "
        rb"Caf\'e9 " + b"\x5cu8220?quoted\x5cu8221?"
        rb" text\tab with \{braces\} and \\ backslash.\par "
        rb"{\field{\*\fldinst HYPERLINK \"https://example.invalid\"}{\fldrslt visible link}}\line "
        rb"Line two}"
    )

    def test_rtf_to_text_keeps_only_visible_text(self):
        text = extract_license.rtf_to_text(self.RTF)
        self.assertEqual(
            text,
            "End User License Agreement\n\n"
            "Café “quoted” text\twith {braces} and \\ backslash.\n\n"
            "visible link\nLine two\n",
        )

    def test_find_rtf_returns_one_complete_document(self):
        strings = b"ProductName" + self.RTF + b"Stream Deck"
        self.assertEqual(extract_license.find_rtf(strings), self.RTF)
        with self.assertRaises(ValueError):
            extract_license.find_rtf(strings + self.RTF)
        with self.assertRaises(ValueError):
            extract_license.find_rtf(self.RTF[:-1])

    def test_short_or_unrelated_text_is_not_accepted_as_license(self):
        with patch.object(
            extract_license.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0, stdout=rb"{\rtf1 Hello}"),
        ):
            with self.assertRaises(ValueError):
                extract_license.license_text(Path("/nonexistent.msi"))

    def test_command_writes_private_text_file(self):
        body = rb"{\rtf1\ansi License agreement terms.\par " + b"x" * 300 + b"}"
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "license.txt"
            msi = Path(folder) / "fixture.msi"
            msi.write_bytes(b"fixture")
            with (
                patch.object(
                    extract_license.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 0, stdout=b"pool" + body),
                ) as run,
                patch.object(sys, "argv", ["extract-license.py", str(msi), str(output)]),
                patch("builtins.print"),
            ):
                self.assertEqual(extract_license.main(), 0)
            self.assertEqual(run.call_args.args[0][:4], ["7z", "x", "-so", "--"])
            self.assertTrue(output.read_text().startswith("License agreement terms."))
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
