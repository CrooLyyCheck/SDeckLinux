"""Stream Deck version selection: pinned verified versions, beta only from Elgato's feed."""

import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer/streamdeck-wine.sh"
spec = importlib.util.spec_from_file_location("versions", ROOT / "installer/scripts/versions.py")
versions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(versions)

PREFIX = "https://edge.elgato.com/egc/windows/sd/"


def feed_entry(version, url=None):
    return {"Version": version, "fileURL": url or f"{PREFIX}Stream_Deck_{version}.msi"}


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.data = versions.catalog()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.feed = Path(self.temp.name) / "feed.json"

    def write_feed(self, **channels):
        self.feed.write_text(json.dumps(channels))
        return self.feed

    def test_default_is_the_verified_pinned_version(self):
        result = versions.resolve(self.data, "default", False, None)
        self.assertEqual(result["VERSION"], self.data["default"])
        self.assertEqual(result["VERIFIED"], "1")
        self.assertEqual(result["MSI_URL"], f"{PREFIX}Stream_Deck_{result['VERSION']}.msi")
        self.assertRegex(result["MSI_SHA256"], "^[0-9a-f]{64}$")
        self.assertRegex(result["WORKAROUND_SHA256"], "^[0-9a-f]{64}$")

    def test_unverified_version_needs_beta_approval(self):
        feed = self.write_feed(Manual=feed_entry("8.0.0.24582"))
        with self.assertRaisesRegex(ValueError, "--beta"):
            versions.resolve(self.data, "8.0.0.24582", False, feed)
        result = versions.resolve(self.data, "8.0.0.24582", True, feed)
        self.assertEqual(result["VERIFIED"], "0")
        self.assertEqual(result["MSI_SHA256"], "")

    def test_beta_must_be_offered_by_the_feed_with_the_official_url(self):
        feed = self.write_feed(Manual=feed_entry("8.0.0.24582", "https://example.com/sd.msi"))
        with self.assertRaisesRegex(ValueError, "not offered"):
            versions.resolve(self.data, "8.0.0.24582", True, feed)
        with self.assertRaises(ValueError):
            versions.resolve(self.data, "8.0.0.24582", True, None)

    def test_malformed_versions_are_refused(self):
        for value in ("8.0", "8.0.0.1;x", "../8.0.0.1", "8.0.0.1 "):
            with self.subTest(value=value), self.assertRaises(ValueError):
                versions.resolve(self.data, value, True, self.write_feed())

    def test_listing_merges_verified_and_feed_newest_first(self):
        feed = self.write_feed(
            Automatic=feed_entry("7.6.1.23033"),
            Manual=feed_entry("8.0.0.24582"),
            Broken={"Version": "9.0.0.1"},
            Other="not an entry",
        )
        listing = versions.listing(self.data, feed)
        self.assertEqual(
            listing["versions"],
            [
                {"version": "8.0.0.24582", "verified": False, "channels": ["Manual"]},
                {"version": "7.6.1.23033", "verified": True, "channels": ["Automatic"]},
            ],
        )

    def test_oversized_feed_is_refused(self):
        self.feed.write_bytes(b" " * (versions.FEED_LIMIT + 1))
        with self.assertRaises(ValueError):
            versions.feed_channels(self.data, self.feed)

    def test_command_line_prints_assignments_and_fails_closed(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(versions.main(["resolve", "default"]), 0)
        self.assertIn("VERIFIED=1", output.getvalue().splitlines())
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(versions.main(["resolve", "8.0.0.24582"]), 1)

    def test_installer_refuses_an_unverified_version_without_beta(self):
        home = Path(self.temp.name) / "home"
        home.mkdir()
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("XDG_", "STREAMDECK_"))
        }
        env.update({"HOME": str(home), "XDG_CACHE_HOME": str(home / "cache")})
        result = subprocess.run(  # noqa: S603 - fixed bash and repository installer
            ["/usr/bin/bash", str(INSTALLER), "install", "--version", "8.0.0.24582"],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--beta", result.stdout + result.stderr)
        self.assertFalse((home / "cache/downloads").exists())


if __name__ == "__main__":
    unittest.main()
