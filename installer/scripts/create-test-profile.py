#!/usr/bin/env python3
"""Build an additive native Stream Deck profile for supervised physical tests."""

import copy
import json
import os
import pathlib
import uuid
import zipfile

prefix = pathlib.Path(os.environ["WINEPREFIX"])
cache = (
    pathlib.Path(os.environ.get("XDG_CACHE_HOME", str(pathlib.Path.home() / ".cache")))
    / "streamdeck-wine"
)
if (
    prefix / ".streamdeck-installer-owned"
).read_text().strip() != f"streamdeck-wine installer v1:{os.getuid()}":
    raise SystemExit("Not an installer-owned Wine prefix")
cache.mkdir(parents=True, exist_ok=True)
bundle = cache / "Wine-Test.streamDeckProfile"
if bundle.exists():
    raise SystemExit(f"Test bundle already exists: {bundle}; preserving it")
profile, page = str(uuid.uuid4()), str(uuid.uuid4())
root = profile.upper() + ".sdProfile"
test_dir = prefix / "drive_c/streamdeck-wine-tests"
test_dir.mkdir(exist_ok=True)
bridge = test_dir / "linux-dialog.cmd"
text = (
    "@echo off\r\nstart /unix /usr/bin/kdialog --title "
    '"Stream Deck Wine" --msgbox "Stream Deck uruchomil program Linux. Test OK."\r\n'
)
if bridge.exists() and bridge.read_bytes() != text.encode():
    raise SystemExit("Existing test command was modified; preserving it")
bridge.write_bytes(text.encode())


def action(name, identifier, settings):
    return {
        "ActionID": str(uuid.uuid4()),
        "LinkedTitle": True,
        "Name": name,
        "Resources": None,
        "Settings": settings,
        "State": 0,
        "States": [
            {
                "FontFamily": "Liberation Sans",
                "FontSize": 12,
                "ShowTitle": True,
                "Title": name,
                "TitleAlignment": "bottom",
                "TitleColor": "#ffffff",
            }
        ],
        "UUID": identifier,
    }


actions = {
    "0,0": action(
        "Notepad", "com.elgato.streamdeck.system.open", {"path": r"C:\windows\system32\notepad.exe"}
    ),
    "1,0": action(
        "Linux OK",
        "com.elgato.streamdeck.system.open",
        {"path": r"C:\streamdeck-wine-tests\linux-dialog.cmd"},
    ),
    "2,0": action(
        "Tekst",
        "com.elgato.streamdeck.system.text",
        {"isSendingEnter": False, "pastedText": "STREAM DECK WINE OK"},
    ),
}
key = {
    "KeyCmd": False,
    "KeyCtrl": True,
    "KeyModifiers": 2,
    "KeyOption": False,
    "KeyShift": False,
    "NativeCode": 65,
    "QTKeyCode": 65,
    "VKeyCode": 65,
}
empty = {
    "KeyCmd": False,
    "KeyCtrl": False,
    "KeyModifiers": 0,
    "KeyOption": False,
    "KeyShift": False,
    "NativeCode": 146,
    "QTKeyCode": 33554431,
    "VKeyCode": -1,
}
actions["3,0"] = action(
    "Ctrl+A",
    "com.elgato.streamdeck.system.hotkey",
    {"Coalesce": True, "Hotkeys": [key] + [copy.deepcopy(empty) for _ in range(3)]},
)
umbrella = {
    "Device": {"Model": "20GBA9901", "UUID": ""},
    "Name": "Wine Test",
    "Pages": {"Current": page, "Default": page, "Pages": [page]},
    "Version": "3.0",
}
page_data = {
    "Controllers": [{"Actions": actions, "Type": "Keypad"}],
    "Icon": "",
    "Name": "Wine Test",
}
with zipfile.ZipFile(bundle, "x", zipfile.ZIP_DEFLATED) as z:
    z.writestr(root + "/manifest.json", json.dumps(umbrella))
    z.writestr(root + "/Profiles/" + page.upper() + "/manifest.json", json.dumps(page_data))
print(bundle)
print("Import this bundle through the original application. No existing profiles were edited.")
