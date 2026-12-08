"""Exercise menu delegation with fake executables, never the real Wine prefix."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "installer/streamdeck-wine.sh"


class MenuLaunchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sdeck menu ")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.base = self.home / "data/streamdeck-wine"
        self.prefix = self.base / "prefix"
        self.app = self.prefix / "drive_c/Program Files/Elgato/StreamDeck/StreamDeck.exe"
        self.app.parent.mkdir(parents=True)
        self.app.write_text("fixture only")
        owner = f"streamdeck-wine installer v1:{os.getuid()}"
        (self.base / ".installer-owner").write_text(owner)
        (self.prefix / ".streamdeck-installer-owned").write_text(owner)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.receipt = self.home / "receipt.jsonl"
        self.env = {
            key: value for key, value in os.environ.items() if not key.startswith("QTWEBENGINE_")
        }
        self.env.update(
            {
                "HOME": str(self.home),
                "XDG_DATA_HOME": str(self.home / "data"),
                "XDG_STATE_HOME": str(self.home / "state"),
                "XDG_CACHE_HOME": str(self.home / "cache"),
                "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
                "MENU_TEST_RECEIPT": str(self.receipt),
                "MENU_TEST_SCRIPT": str(SCRIPT),
                "STREAMDECK_OS_RELEASE": str(self.os_release("fedora", "")),
            }
        )
        self.executable(self.bin / "rpm", "#!/bin/sh\nexit 0\n")
        self.executable(
            self.bin / "wine",
            f"#!{sys.executable}\n"
            + """
import json, os, pathlib, sys
if sys.argv[1:] == ["--version"]:
    print("wine-11.20 (Staging)")
else:
    with pathlib.Path(os.environ["MENU_TEST_RECEIPT"]).open("a") as output:
        output.write(json.dumps({
            "target": "wine", "args": sys.argv[1:],
            "sandbox": os.environ.get("QTWEBENGINE_DISABLE_SANDBOX"),
            "chromium": os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS"),
            "prefix": os.environ.get("WINEPREFIX"),
        }) + "\\n")
""",
        )

    def os_release(self, identifier, like):
        path = self.home / f"os-release-{identifier}"
        path.write_text(f'ID={identifier}\nID_LIKE="{like}"\n')
        return path

    def executable(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o700)

    def bridge(self):
        self.executable(
            self.home / ".local/bin/deckbridge",
            f"#!{sys.executable}\n"
            + """
import json, os, pathlib, sys
with pathlib.Path(os.environ["MENU_TEST_RECEIPT"]).open("a") as output:
    output.write(json.dumps({"target": "bridge", "args": sys.argv[1:]}) + "\\n")
env = dict(os.environ)
env["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
env["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"
os.execve("/usr/bin/bash", ["bash", os.environ["MENU_TEST_SCRIPT"], "launch"], env)
""",
        )

    def run_launch(self, *args):
        result = subprocess.run(  # noqa: S603 - fixed bash and repository launcher, fake tools first
            ["/usr/bin/bash", str(SCRIPT), "launch", *args],
            check=False,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        receipts = (
            [json.loads(line) for line in self.receipt.read_text().splitlines()]
            if self.receipt.exists()
            else []
        )
        return result, receipts

    def test_menu_delegates_once_and_preserves_child_webview_options(self):
        self.bridge()
        result, receipts = self.run_launch("--menu")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([r["target"] for r in receipts], ["bridge", "wine"])
        self.assertEqual(receipts[0]["args"], ["streamdeck"])
        self.assertEqual(receipts[1]["args"], [str(self.app)])
        self.assertEqual(receipts[1]["sandbox"], "1")
        self.assertEqual(receipts[1]["chromium"], "--disable-gpu")
        self.assertEqual(receipts[1]["prefix"], str(self.prefix))

    def test_menu_without_bridge_keeps_original_wine_launch(self):
        result, receipts = self.run_launch("--menu")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([r["target"] for r in receipts], ["wine"])
        self.assertEqual(receipts[0]["args"], [str(self.app)])
        self.assertIsNone(receipts[0]["sandbox"])
        self.assertIsNone(receipts[0]["chromium"])

    def test_direct_launch_keeps_arguments_and_does_not_delegate(self):
        self.bridge()
        result, receipts = self.run_launch("fixture-argument")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([r["target"] for r in receipts], ["wine"])
        self.assertEqual(receipts[0]["args"], [str(self.app), "fixture-argument"])
        self.assertIsNone(receipts[0]["sandbox"])

    def test_arch_version_check_asks_pacman_for_the_wine_owner(self):
        self.env["STREAMDECK_OS_RELEASE"] = str(self.os_release("cachyos", "arch"))
        self.executable(
            self.bin / "pacman",
            f"#!{sys.executable}\n"
            + """
import json, os, pathlib, sys
with pathlib.Path(os.environ["MENU_TEST_RECEIPT"]).open("a") as output:
    output.write(json.dumps({"target": "pacman", "args": sys.argv[1:]}) + "\\n")
print(sys.argv[-1] + " is owned by wine 11.23-1.1")
""",
        )
        result, receipts = self.run_launch()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([r["target"] for r in receipts], ["pacman", "wine"])
        self.assertEqual(receipts[0]["args"], ["-Qo", str(self.bin / "wine")])
        self.assertIn("is owned by wine 11.23-1.1", result.stdout)

    def test_menu_rejects_unexpected_arguments_before_starting_anything(self):
        self.bridge()
        result, receipts = self.run_launch("--menu", "unexpected")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(receipts, [])


if __name__ == "__main__":
    unittest.main()
