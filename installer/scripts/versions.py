#!/usr/bin/env python3
"""Which official Stream Deck MSI to install, and how to verify it.

Verified versions are pinned in installer/versions.json with the SHA256 of the
official MSI and of its firewall-workaround copy. Other versions come only from
Elgato's own update feed, are installed only with an explicit --beta approval,
and are checked structurally instead of by a pinned digest.

  versions.py resolve VERSION|default [--beta] [--feed FILE]
      key=value lines for the installer; fails for unknown or unsafe input
  versions.py list [--feed FILE]
      JSON for the launcher: verified versions and the feed channels
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / "versions.json"
VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,6}")
DIGEST = re.compile(r"[0-9a-f]{64}")
FEED_LIMIT = 256 * 1024


def catalog(path: Path = CATALOG) -> dict:
    data = json.loads(path.read_text())
    if data.get("schema") != 1 or not VERSION.fullmatch(data.get("default", "")):
        raise ValueError("Unsupported version catalog")
    for version, entry in data["verified"].items():
        if not VERSION.fullmatch(version) or not all(
            DIGEST.fullmatch(entry.get(key, "")) for key in ("msi_sha256", "workaround_sha256")
        ):
            raise ValueError("Invalid verified version entry")
    return data


def msi_url(data: dict, version: str) -> str:
    return f"{data['download_prefix']}Stream_Deck_{version}.msi"


def feed_channels(data: dict, feed: Path | None) -> dict[str, str]:
    """Channel name -> version, keeping only entries that use the official URL."""
    if feed is None or not feed.is_file():
        return {}
    raw = feed.read_bytes()
    if len(raw) > FEED_LIMIT:
        raise ValueError("Oversized update feed")
    channels = {}
    for name, entry in json.loads(raw).items():
        if not isinstance(entry, dict) or not isinstance(name, str) or len(name) > 32:
            continue
        version = entry.get("Version")
        if (
            isinstance(version, str)
            and VERSION.fullmatch(version)
            and entry.get("fileURL") == msi_url(data, version)
        ):
            channels[name] = version
    return channels


def key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def resolve(data: dict, requested: str, beta: bool, feed: Path | None) -> dict[str, str]:
    version = data["default"] if requested == "default" else requested
    if not VERSION.fullmatch(version):
        raise ValueError("Invalid version")
    verified = data["verified"].get(version)
    if verified is None:
        if not beta:
            raise ValueError(f"{version} is not verified; it needs the explicit --beta approval")
        if version not in feed_channels(data, feed).values():
            raise ValueError(f"{version} is not offered by Elgato's update feed")
    return {
        "VERSION": version,
        "MSI_NAME": f"Stream_Deck_{version}.msi",
        "MSI_URL": msi_url(data, version),
        "MSI_SHA256": verified["msi_sha256"] if verified else "",
        "WORKAROUND_SHA256": verified["workaround_sha256"] if verified else "",
        "VERIFIED": "1" if verified else "0",
    }


def listing(data: dict, feed: Path | None) -> dict:
    channels = feed_channels(data, feed)
    versions = set(data["verified"]) | set(channels.values())
    return {
        "default": data["default"],
        "versions": [
            {
                "version": version,
                "verified": version in data["verified"],
                "channels": sorted(name for name, value in channels.items() if value == version),
            }
            for version in sorted(versions, key=key, reverse=True)
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    resolve_parser = commands.add_parser("resolve")
    resolve_parser.add_argument("version")
    resolve_parser.add_argument("--beta", action="store_true")
    resolve_parser.add_argument("--feed", type=Path)
    list_parser = commands.add_parser("list")
    list_parser.add_argument("--feed", type=Path)
    args = parser.parse_args(argv)
    try:
        data = catalog()
        if args.command == "resolve":
            for name, value in resolve(data, args.version, args.beta, args.feed).items():
                print(f"{name}={value}")
        else:
            print(json.dumps(listing(data, args.feed), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Version selection failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
