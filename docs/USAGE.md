# Usage

## Launcher

The launcher (`SDeckLinux-<version>-x86_64.AppImage`, or `make launcher` in a
checkout with the system PySide6) is a window over the same supported commands
as the wizard and the terminal. It never starts Wine just to show its pages: it
reads the installer's state files, and it asks the package manager, Elgato's
version feed and the process list only for reading. Every change runs one of
the commands below, with its output in the log pane.

- **Home** lists missing system packages (`system-dependencies.sh --list`) and
  installs them after approval (`--yes`, through `pkexec`). Installation stays
  disabled until they are present. It installs Stream Deck (license dialog
  first, then `install`), then DeckBridge (`tools/setup.py`), and opens or quits
  Stream Deck (`deckbridge streamdeck`, `streamdeck-wine.sh stop`).
- **Versions** lists verified versions and the newer ones from Elgato's feed,
  installs a newer one with `install --version V [--beta] --upgrade`, restores
  snapshots and switches Elgato's own update check. See
  [Stream Deck versions](#stream-deck-versions).
- **Plugins** switches the translation layer per plugin; the advanced view
  shows each setting. Changes are previewed, then saved with validation and a
  backup and applied by `tools/setup.py`. See
  [translation-layer switches](#translation-layer-switches).
- **Diagnostics** runs `streamdeck-wine.sh diagnose` and `deckbridge diagnose`
  and opens the log folder. Their output can contain device identifiers.
- **Settings** switches login autostart (`autostart-enable --approved`,
  `autostart-disable`) and, for the AppImage, its own application-menu entry.

The AppImage runs with the system Python 3.11+ and contains Qt for Python 6.12
(only the modules the window uses), DeckBridge with its WebSocket dependency and
its native helpers built in advance, and the installer. It contains no Elgato
software. Without FUSE, start it with `--appimage-extract-and-run`.

### Stream Deck versions

`installer/versions.json` lists the verified versions with the SHA256 of the
official MSI and of its firewall-workaround copy; 7.6.1.23033 is the default.
`streamdeck-wine.sh versions` adds the versions that Elgato's update feed offers
at the official download address. Such a version is **beta**: it installs only
with `--beta`, its MSI is checked structurally (product, manufacturer,
upgrade code, version and `StreamDeck.exe` entry) instead of by a pinned
digest, and the workaround copy may differ from the original by one byte only.

```bash
installer/streamdeck-wine.sh versions
installer/streamdeck-wine.sh install --version 8.0.0.24582 --beta --upgrade --allow-firewall-workaround
installer/streamdeck-wine.sh snapshots
installer/streamdeck-wine.sh restore-snapshot 20261209-015537-7.6.1.23033 --yes
```

Replacing an installed version needs `--upgrade` and a stopped Stream Deck. The
whole prefix is copied first (a reflink copy on btrfs, otherwise a full copy
after a free-space check) to `~/.local/share/streamdeck-wine/snapshots/`. If the
MSI fails, the snapshot is restored automatically. Older versions are refused,
because the MSI refuses downgrades; restore a snapshot instead. A restore keeps
the replaced prefix next to it, nothing is deleted.

Do not update from inside the Stream Deck app. Its updater runs the new MSI in
Wine, where the firewall step fails and the rollback leaves the old version
removed (observed with 8.0, see [STATUS](STATUS.md#launcher-versions-and-the-80-update-incident)).
`install` therefore sets the app's `background_check_for_update_disabled`
setting (`--keep-update-check` skips it); `update-check status|disable|enable`
changes it later, with a backup of `user.reg`. The menu's manual update check
still works and must not be used.

DeckBridge's native renderer preference is tied to the verified 7.6.1 binary
and stays off for other versions; other compatibility parts are untested there.

## Installation wizard

`install-wizard.sh`, or the `install-wizard.desktop` launcher next to it, runs
`tools/wizard.py` in a terminal window and asks each question in a dialog:
`kdialog` on KDE, `zenity` elsewhere, terminal questions as a fallback
(`--ui kdialog|zenity|terminal` selects one). The wizard only orchestrates the
supported commands described below, in this order:

1. `installer/scripts/system-dependencies.sh --list`; after the user approves
   the listed packages, `--yes` installs them through `pkexec`.
2. `installer/streamdeck-wine.sh license FILE` downloads and verifies the
   official MSI and extracts its license agreement. The silent MSI installation
   never shows it, so the wizard does, and continues only after the user accepts
   it. If the text cannot be read, the wizard links Elgato's published terms.
3. `installer/streamdeck-wine.sh install`, with `--allow-firewall-workaround`
   only after a separate question explaining it.
4. `tools/setup.py --features LIST` with the features chosen in a checklist.
5. Optional login autostart (`autostart-enable --approved`) and the first start.

An existing installation made by the installer is kept: the wizard then only
installs or updates DeckBridge and its features. A failed or declined step stops
the wizard without running the later ones. `--dry-run` prints each command
instead of running it; read-only checks still run.

## Translation-layer switches

`tools/features.py` is the one definition used by the wizard, the launcher and
the terminal. Features are grouped per plugin:

| Group | Feature | Setting |
| --- | --- | --- |
| Stream Deck app | `deep-links` | `[features] deep_links` |
| Stream Deck app | `webview-compatible` | `[compat.sdeck.webview]` software rendering, renderer sandbox off |
| Stream Deck app | `font-fallback` | `[compat.windows.fonts] enabled` |
| Elgato Volume Controller | `volume-controller` | `[compat.volume_controller] enabled`; needs `[audio] enabled`, `allow_write`, `allow_system_write` |
| Elgato Volume Controller | `device-control` | `[compat.windows.core_audio] enabled`; needs `[audio] enabled`, `allow_output_write`, `allow_input_write` |
| Audio Switcher | `audio-switcher` | `[compat.windows.core_audio] default_output`; needs `[audio] enabled`, `allow_default_output_write`; includes `device-control` |
| System plugin | `media-keys` | `[compat.windows.media_keys] enabled`; needs `[audio] enabled`, `allow_output_write` |

The three app features are on by default. `tools/setup.py --features LIST`
switches the named plugin features on and the other plugin features off (`none`
switches them all off); it does not change the app features.

```bash
tools/features.py --json                       # features and every key
tools/features.py --set media-keys=on deep-links=off
tools/features.py --set-key audio.allow_input_write=false
```

Switching a feature on also sets the audio permissions it needs; switching it
off clears only its own settings, permissions stay. A single key (the advanced
view, `--set-key`) follows DeckBridge's own rules: switching a key on also
switches on what it needs, and switching it off also switches off the keys that
need it, because DeckBridge refuses such a configuration. A feature whose own
setting is on but one of whose permissions is off is shown as partly on.

Comments, device lists and all other keys are preserved, the result must pass
the normal configuration validation, and the previous file is kept in
`~/.local/state/deckbridge/backups`. A configuration layout that cannot be edited
safely, such as dotted keys, is refused unchanged. Run `tools/setup.py` (the
launcher does) to apply a change; Stream Deck uses it after its next start.

## Building the AppImage

```bash
make appimage
```

`tools/build_appimage.py` needs `git`, `make`, `objdump`, `mksquashfs`
(`squashfs-tools`), the license texts in `/usr/share/licenses/spdx` (Arch:
`licenses`) and the native toolchain from `tools/prepare_native.py`. It downloads
Qt for Python 6.12.1 from PyPI and the AppImage runtime 20251108, each pinned by
URL, size and SHA256, into `.local/appimage-cache`. Only files tracked by git or
new and not ignored are packaged. The build starts the packaged launcher
offscreen before writing `dist/SDeckLinux-<version>-x86_64.AppImage` and its
`.sha256`.

## Standard installation

Run `make install` from this repository for an installation made by the bundled
[Wine installer](../installer/README.md) (`streamdeck-wine`). This is the normal install/update operation: it
prepares the isolated, hash-pinned dependencies and installs all host integration.
Python >= 3.11 and `make` must already be installed. `bash install.sh` is an alias
for the same installation flow, not an additional repair step.

Wine startup compatibility is built into DeckBridge's default behavior. Software
rendering is on and the WebEngine renderer sandbox is off for Stream Deck's
plugin pages. This reduces renderer isolation inside the app. No mode picker,
extra fix command or private TOML editing is required. Explicit existing
preferences are preserved; advanced overrides are documented below.
For the audited Stream Deck build, installation also manages its native software
renderer preference with private registry backups and reversible ownership.
It also supplies a shared Wine Arial fallback to existing Liberation Sans for
select-list labels, preserving custom aliases. Fontconfig (`fc-match`) and
Liberation Sans are prerequisites; no font download is performed.

The ordinary **Stream Deck (Wine)** menu icon uses DeckBridge automatically. Quit
an already running app after installation, then reopen it from the menu. The
installer does not enable autostart, install system packages or download Elgato
software.

The original menu entry is backed up, hash tracked and restored on deactivation.
Existing custom entries are preserved: installation stops rather than overwriting
them. Advanced users can use `--no-menu` below to leave a custom shortcut alone.

## Requirements and scope

DeckBridge integrates with an **official Stream Deck application under Wine**,
installed by the bundled `streamdeck-wine` [installer](../installer/README.md).
Only that installer downloads Elgato software (from Elgato's own URL) and creates
the owned Wine prefix; `make install` never does. The installer supports Fedora
(DNF) and Arch/CachyOS (pacman). The audited installation uses its layout. The
`deckbridge streamdeck` launcher requires its owned prefix/launcher; unsupported
layouts fail explicitly. Bridge installation still requires an explicitly
selected, audited prefix.

Runtime uses Python >= 3.11. The optional Volume Controller adapter uses pinned
`websockets` 17.4; the core uses the standard library. Host audio requires
`pw-dump`, `pactl` and PipeWire-Pulse. Native icons use existing system-Python
GI/GTK3/GdkPixbuf packages, with text fallback. Desktop integration uses existing
user tools including systemd, XDG tools and the KDE portal interface tested here.
`make install` installs no system packages; the wizard installs the missing ones
only after consent.

```bash
git clone https://github.com/CrooLyyCheck/SDeckLinux.git
cd SDeckLinux
make setup
make check
```

`make setup` creates an isolated development environment and verifies hash-pinned
dependencies, including a separate portable runtime dependency tree. `make check`
runs formatting, lint, byte compilation and hardware-free tests. Hardware/input/
audio mutation tests are separate and opt-in; see [TESTING.md](TESTING.md).
No GitHub Actions or external CI is configured.

## Manual installation

Supply the prefix you actually audited. This is the tested installer's layout,
not a universal default:

```bash
python3 tools/install.py --prefix "$HOME/.local/share/streamdeck-wine/prefix"
python3 tools/install.py --prefix "$HOME/.local/share/streamdeck-wine/prefix" --apply
deckbridge diagnose
deckbridge capabilities
```

The default is a dry-run. Applying creates user-owned runtime files, a private
`$XDG_CONFIG_HOME/deckbridge/config.toml`, a `systemd --user` service, a hidden
desktop entry and one MIME default key. Existing configuration is retained.
Remembered portal choices pointing to the old `streamdeck-wine` launcher are
updated for this scheme only, with their previous values saved in the private
installation manifest. Counters, thresholds and browser consent are preserved.
The previous MIME key and a private full-file backup are kept in
`$XDG_STATE_HOME/deckbridge`. Unowned or modified managed files block updates.
Updating restarts the daemon; do this outside an ongoing OAuth flow.

The built-in default is software rendering with the renderer sandbox disabled.
Omitting `--webview-mode` uses these defaults for fresh/older configurations and
preserves explicit existing preferences. `--webview-mode sandboxed` is an optional
override that restores sandboxing and automatic GPU selection;
it also restores the native renderer value previously managed by DeckBridge.
`--webview-mode compatible` resets an explicit override to the built-in mode.
Unrelated settings are preserved, and explicit changes keep a private backup.

The installer automatically hands over the known installer's unmodified menu
entry, retaining its name and icon. The original Wine launcher and its ownership
manifest remain intact. `--no-menu` leaves an unmanaged menu alone, or restores
an entry previously managed by DeckBridge. Unknown prefix layouts do not receive
automatic menu integration; standard installation requires the recognized layout.

Before regenerating menu entries with the separate original Wine installer,
restore the entry using `--no-menu --apply` (with the same `--prefix`) or deactivate
DeckBridge, then rerun standard installation afterwards. Ownership checks preserve an
entry managed by the other installer instead of silently overwriting it.

For callback forwarding, the original application must already be running in
the configured prefix. Forwarding requires exactly one instance; it never starts
a new instance when none is found. Use your browser's ordinary
external-application confirmation for `streamdeck://`. Never put real callback
URIs into shell history or diagnostic reports.

## Explicit native actions

Mappings start empty. Edit the private configuration to enable selected targets:

```toml
[applications]
editor = ["/usr/bin/kwrite"]

[urls]
elgato-docs = "https://docs.elgato.com/streamdeck/"
```

Use the absolute executable actually installed on your host. Then:

```bash
systemctl --user restart deckbridge
deckbridge launch editor
deckbridge open-url elgato-docs
```

The endpoint takes an alias, never plugin-supplied argv or a shell command.
Windows programs retain their existing Wine actions. For an **explicit new**
Stream Deck System → Open action, an individual `.cmd` can invoke an allowlisted
alias using Wine's existing Unix launcher:

```bat
@echo off
start /unix /home/YOUR_USER/.local/bin/deckbridge launch editor
```

Create that file in a dedicated prefix directory after a bounded backup, and
select it through the original application's UI. No existing profile or
`notepad.exe` association is changed by installation. This recipe is tested at
the Wine/host command boundary; physical-button acceptance is tracked separately.

## Volume Controller

See the [versioned compatibility notes](compat/plugins/volume-controller.md).
The original plugin and its dynamic profile remain unchanged. The adapter serves
its observed Audio Router protocol and lists native Linux applications, including
Flatpak streams. Configuration is opt-in; add these tables to the existing
private TOML file, then restart DeckBridge:

```toml
[audio]
enabled = true
allow_write = false
allow_system_write = false
allowed_apps = []

[compat.volume_controller]
enabled = true
display = "icons"
hide_event_streams = true
```

This example enables discovery with both write gates off. Set `allow_write = true`
to enable application control. `allowed_apps` restricts writes to the listed
application keys; an empty list allows all discovered writable applications.
Use `deckbridge audio list` to find actual keys. System output volume/mute has a
separate opt-in gate: `allow_system_write = true`. It controls only the current
default output and never changes routing. Input-device controls are outside this
adapter. Restart the bridge after editing configuration.

```bash
deckbridge audio list
```

Direct PipeWire streams without a PipeWire-Pulse control handle are visible but
read-only. Native application icons use existing Fedora GI/GTK3/GdkPixbuf packages
in a bounded worker, with the original text fallback if no named icon is found.
The original Auto profile adds its own label to an icon. Choose icon plus label
or text only, without changing vendor files:

```bash
deckbridge volume-controller display icons
deckbridge volume-controller display text
```

The command retains a private config backup and restarts the bridge. Event and
notification sounds such as libcanberra are hidden by default from this plugin;
set `hide_event_streams = false` to show them again. Host audio listing remains
complete. See the [compatibility notes](compat/plugins/volume-controller.md)
for supported actions and current limits.

## Optional Input/Output Device Control

The shared Core Audio feature is optional and defaults off. To opt in, enable
the native audio backend and `[compat.windows.core_audio] enabled = true` in the
private configuration, then run the normal `make install`. For this feature that
same install flow prepares the pinned portable compiler, builds the library,
installs the service integration and records the prefix-local COM change. No
separate repair or DLL-copy command is needed. Quit/reopen an already running
application after first enabling it or changing the native library.

The independent write permissions below control which device directions may be
changed; installation preserves them. Setting the compatibility preference back
to false and rerunning `make install` restores the exact stock COM registration
and removes unchanged owned native files. Full deactivation restores it as well.
No system Wine library is replaced. See [scope and limits](compat/windows/core-audio.md).

`deckbridge audio devices` reads native input/output endpoint inventory through
the private daemon. This is separate from application sessions and the existing
System action. The optional native commands are `audio device-volume DEVICE_ID
PERCENT` and `audio device-mute DEVICE_ID true|false`. They require independent
`[audio] allow_output_write` / `allow_input_write` gates (both default false).
`allowed_devices` can restrict writes to exact current endpoint IDs; empty means
all otherwise writable endpoints of the enabled direction. Monitor sources stay
read-only. These settings do not follow from `allow_system_write`.

With Core Audio enabled these capabilities back the original unmodified device
actions. Output volume has named/default user acceptance; input hardware and dials
still need separate acceptance. Python-only updates preserve unchanged DLL/token
inodes and restart the daemon; they do not require replacing the running app's library.
If an update repaired a COM registration that had reverted to Wine, quit/reopen
the app once: an existing plugin process can retain the old class factory.

### Optional default-output switching

`[compat.windows.core_audio] default_output = true` opts into the shared policy
class used by Audio Switcher. It requires `enabled = true` in the same table.
The normal installer builds and manages this class alongside the existing bridge;
full Quit/reopen is required when enabling/disabling it or replacing the DLL.

Routing additionally requires `[audio] allow_default_output_write = true`;
it defaults false independently of all volume permissions.
`allowed_default_outputs` can restrict exact IDs returned by `deckbridge audio
devices`. The native command is `deckbridge audio default-output DEVICE_ID`.
It changes the native output default and can affect default-following playback;
do not run it as an incidental test. Input and Communications routing are outside
this first scope. See [implementation and acceptance](compat/plugins/audio-switcher.md).

## Optional System media and volume keys

Stream Deck's built-in Multimedia actions send Windows media keys that never
leave Wine. To make them control native players and the default output, opt in:

```toml
[compat.windows.media_keys]
enabled = true
```

Then run `make install`, fully Quit the application and start it from the menu
entry (`deckbridge streamdeck`). Play/Pause, Previous, Next and Stop go to one
MPRIS player: a playing one first, then paused, then stopped. Mute and Volume
Down/Up change the native default output by two points per press, like Windows.
Volume keys additionally need the native audio backend and
`[audio] allow_output_write = true`. Setting `enabled = false` and rerunning
`make install` removes the helper. Scope, security boundary and diagnostics:
[media keys](compat/windows/media-keys.md).

If Output Device Control stops working after a Wine package update, start the
application once through the menu entry. The launcher repairs the Core Audio
registration before the start; `deckbridge diagnose` shows
`registration: deckbridge` when it is in place.

## Original plugin settings under Wine

The tested Wine setup uses process-local WebEngine options for renderer startup
and software composition, plus an installer-managed native surface preference
for the audited application build. These fixes are built into ordinary installation.
See the [WebEngine compatibility notes](compat/sdeck/webview.md) for the exact
scope and known limits.

`deckbridge streamdeck` delegates to the existing installer launcher. Its
built-in defaults apply automatically, including to older configurations that
omit the WebEngine section:

```toml
[compat.sdeck.webview]
renderer_sandbox = false
software_rendering = true
```

**The built-in mode removes a renderer isolation layer for HTML plugin pages;
they run with your account's permissions.** To opt out, set
`renderer_sandbox = true` and `software_rendering = false`, or use the manual installer's
`--webview-mode sandboxed` option. Explicit settings survive ordinary updates.

The menu icon already uses the same launch path. The direct `streamdeck-wine`
command bypasses the WebEngine environment flags but shares the prefix's native
renderer preference. After changing `software_rendering`, rerun standard
installation to synchronize or restore that native preference. Quit an existing
app before changing modes. Remote
debugging is not enabled. Settings belong to the main Auto/Manual Detection
action; generated +/- keys do not each have their own panel in this plugin build.

## Disable or remove integration

To disable only the installed Wine font alias, set:

```toml
[compat.windows.fonts]
enabled = false
```

Rerun `make install` and restart Stream Deck to restore the previous alias.
Ordinary updates preserve this explicit opt-out. Full deactivation also restores
the owned font alias, while preserving later user changes.

Disable just callback forwarding with `deep_links = false` in `[features]`, then
restart the service. Removing a native mapping disables that target.
Set `[compat.volume_controller] enabled = false` to disable just the plugin
adapter, `[audio] allow_write = false` for read-only application streams, and
`allow_system_write = false` independently to disable System control. To stop
audio integration entirely, turn both write gates off, disable the plugin
adapter, and set `[audio] enabled = false`. Restart the service after changes.

For full reversible deactivation:

```bash
python3 tools/install.py --deactivate
python3 tools/install.py --deactivate --apply
```

This stops/disables the daemon, restores its MIME default key if still selected,
restores owned portal choices, its unchanged menu entry and the original native
renderer value (or absence), and removes unchanged owned files.
User-modified files, configuration, backups,
the Wine prefix and the original Elgato installation remain. A changed MIME
default chosen by the user is preserved. The original `streamdeck-wine` launcher
continues to work independently.
