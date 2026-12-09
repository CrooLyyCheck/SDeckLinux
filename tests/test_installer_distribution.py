"""Package-manager selection with fake executables; nothing is installed or elevated."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "installer"
DEPENDENCIES = ROOT / "scripts/system-dependencies.sh"
LAUNCHER = ROOT / "streamdeck-wine.sh"
COMMANDS = (
    "wine wineboot wineserver curl python3 lsusb getfacl msiinfo wrestool rg objdump flock "
    "fc-match make 7z pw-dump pactl"
).split()
RECORDER = (
    "import json, os, pathlib, sys\n"
    "with pathlib.Path(os.environ['DIST_TEST_RECEIPT']).open('a') as output:\n"
    "    record = {'target': pathlib.Path(sys.argv[0]).name, 'args': sys.argv[1:]}\n"
    "    output.write(json.dumps(record) + '\\n')\n"
)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sdeck dist ")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.receipt = self.home / "receipt.jsonl"

    def os_release(self, identifier, like=""):
        path = self.home / f"os-release-{identifier}"
        path.write_text(f'NAME="Fixture"\nID={identifier}\nID_LIKE="{like}"\n')
        return path

    def fake(self, name, body="", code=0):
        path = self.bin / name
        path.write_text(f"#!{sys.executable}\n{RECORDER}{body}\nsys.exit({code})\n")
        path.chmod(0o700)
        return path

    def receipts(self):
        if not self.receipt.exists():
            return []
        return [json.loads(line) for line in self.receipt.read_text().splitlines()]


class SystemDependenciesTests(Fixture):
    def run_script(self, release, present=COMMANDS, *options):
        for command in present:
            self.fake(command)
        env = {
            "PATH": str(self.bin),
            "HOME": str(self.home),
            "DIST_TEST_RECEIPT": str(self.receipt),
            "STREAMDECK_OS_RELEASE": str(release),
        }
        return subprocess.run(  # noqa: S603 - fixed bash and repository script, fake tools only
            ["/usr/bin/bash", str(DEPENDENCIES), *options],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def elevations(self):
        return [r for r in self.receipts() if r["target"] in ("pkexec", "sudo")]

    def test_cachyos_installs_missing_packages_through_pkexec_pacman(self):
        pacman = self.fake("pacman")
        self.fake("pkexec")
        missing = {"msiinfo", "wrestool"}
        result = self.run_script(
            self.os_release("cachyos", "arch"),
            [c for c in COMMANDS if c not in missing],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.elevations(),
            [
                {
                    "target": "pkexec",
                    "args": [str(pacman), "-S", "--needed", "--", "msitools", "icoutils"],
                }
            ],
        )
        queries = [r["args"] for r in self.receipts() if r["target"] == "pacman"]
        self.assertEqual(queries, [["-Qq", "ttf-liberation"]])
        self.assertIn("Administrator operation: pkexec", result.stdout)

    def test_arch_requests_wine_once_and_missing_font(self):
        self.fake("pacman", code=1)
        self.fake("pkexec")
        wine = {"wine", "wineboot", "wineserver"}
        result = self.run_script(self.os_release("arch"), [c for c in COMMANDS if c not in wine])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.elevations()[0]["args"][1:],
            ["-S", "--needed", "--", "wine", "ttf-liberation"],
        )

    def test_arch_without_pkexec_falls_back_to_sudo(self):
        pacman = self.fake("pacman")
        self.fake("sudo")
        result = self.run_script(
            self.os_release("cachyos", "arch"),
            [c for c in COMMANDS if c != "rg"],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.elevations(),
            [{"target": "sudo", "args": [str(pacman), "-S", "--needed", "--", "ripgrep"]}],
        )

    def test_fedora_keeps_dnf_with_fedora_repositories(self):
        self.fake("rpm", code=1)
        self.fake("sudo")
        result = self.run_script(self.os_release("fedora"), [c for c in COMMANDS if c != "msiinfo"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.elevations(),
            [
                {
                    "target": "sudo",
                    "args": [
                        "dnf",
                        "--repo=fedora",
                        "--repo=updates",
                        "install",
                        "msitools",
                        "liberation-sans-fonts",
                    ],
                }
            ],
        )

    def test_complete_system_needs_no_administrator(self):
        self.fake("pacman")
        self.fake("pkexec")
        result = self.run_script(self.os_release("cachyos", "arch"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("All required commands are installed.", result.stdout)
        self.assertEqual(self.elevations(), [])

    def test_list_prints_missing_packages_without_elevation(self):
        self.fake("pacman")
        self.fake("pkexec")
        present = [c for c in COMMANDS if c not in {"msiinfo", "7z", "pactl"}]
        result = self.run_script(self.os_release("cachyos", "arch"), present, "--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["msitools", "7zip", "libpulse"])
        self.assertEqual(self.elevations(), [])

    def test_list_on_complete_system_prints_nothing(self):
        self.fake("pacman")
        result = self.run_script(self.os_release("cachyos", "arch"), COMMANDS, "--list")
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_approved_arch_install_uses_pkexec_without_second_prompt(self):
        pacman = self.fake("pacman")
        self.fake("pkexec")
        self.fake("sudo")
        present = [c for c in COMMANDS if c != "msiinfo"]
        result = self.run_script(self.os_release("cachyos", "arch"), present, "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.elevations(),
            [
                {
                    "target": "pkexec",
                    "args": [str(pacman), "-S", "--needed", "--noconfirm", "--", "msitools"],
                }
            ],
        )

    def test_approved_fedora_install_uses_pkexec_and_fedora_repositories(self):
        self.fake("rpm")
        dnf = self.fake("dnf")
        self.fake("pkexec")
        present = [c for c in COMMANDS if c != "make"]
        result = self.run_script(self.os_release("fedora"), present, "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.elevations(),
            [
                {
                    "target": "pkexec",
                    "args": [str(dnf), "--repo=fedora", "--repo=updates", "install", "-y", "make"],
                }
            ],
        )

    def test_approved_install_without_pkexec_fails_without_elevation(self):
        self.fake("pacman")
        self.fake("sudo")
        present = [c for c in COMMANDS if c != "msiinfo"]
        result = self.run_script(self.os_release("cachyos", "arch"), present, "--yes")
        self.assertEqual(result.returncode, 1)
        self.assertIn("pkexec is required", result.stderr)
        self.assertEqual(self.elevations(), [])

    def test_unknown_option_is_refused(self):
        self.fake("pkexec")
        result = self.run_script(self.os_release("cachyos", "arch"), COMMANDS, "--force")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.elevations(), [])

    def test_unknown_distribution_fails_without_running_anything(self):
        self.fake("pkexec")
        self.fake("sudo")
        result = self.run_script(self.os_release("ubuntu", "debian"), [])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unsupported distribution", result.stderr)
        self.assertEqual(self.receipts(), [])


class RepoCheckTests(Fixture):
    def run_launcher(self, release, *args):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("XDG_", "STREAMDECK_"))
        }
        env.update(
            {
                "HOME": str(self.home),
                "XDG_DATA_HOME": str(self.home / "data"),
                "XDG_STATE_HOME": str(self.home / "state"),
                "XDG_CACHE_HOME": str(self.home / "cache"),
                "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
                "DIST_TEST_RECEIPT": str(self.receipt),
                "STREAMDECK_OS_RELEASE": str(release),
            }
        )
        return subprocess.run(  # noqa: S603 - fixed bash and repository launcher, fake tools first
            ["/usr/bin/bash", str(LAUNCHER), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def test_arch_repo_check_reads_local_pacman_database(self):
        self.fake(
            "pacman",
            "info = 'Repository      : {}\\nName            : wine\\nVersion         : {}\\n'\n"
            "if sys.argv[1] == '-Si':\n"
            "    print(info.format('cachyos-extra-znver4', '11.23-1.1'))\n"
            "    print(info.format('extra', '11.23-1'))\n"
            "elif sys.argv[1:] == ['-Q']:\n"
            "    print('acl 2.4.0-1\\nwine 11.23-1.1\\nwinetricks 20260125-2')\n",
        )
        result = self.run_launcher(self.os_release("cachyos", "arch"), "repo-check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("cachyos-extra-znver4/wine 11.23-1.1\nextra/wine 11.23-1\n", result.stdout)
        self.assertIn("wine 11.23-1.1\nwinetricks 20260125-2", result.stdout)
        calls = [r["args"] for r in self.receipts()]
        self.assertEqual(calls[0][0], "-Si")
        self.assertNotIn("-Sy", [arg for call in calls for arg in call])
        self.assertFalse(any(r["target"] in ("pkexec", "sudo") for r in self.receipts()))

    def test_unknown_distribution_repo_check_fails_explicitly(self):
        result = self.run_launcher(self.os_release("ubuntu", "debian"), "repo-check")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsupported package manager", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
