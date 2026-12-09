# Compatibility

Experimental. Status as of **2026-12-09**. The current baseline is **CachyOS
(`linux-cachyos-eac` 7.3), KDE Plasma 6.8.4 / Wayland, Wine 11.23 (CachyOS
build, non-staging), Stream Deck 7.6.1.23033, PipeWire 1.6.12 / WirePlumber
0.5.19, and Stream Deck MK.2**. The earlier audited baseline was Fedora 44, KDE
Plasma 6.7.5, Wine 11.20 Staging and PipeWire 1.6.10. Other environments are untested.

On CachyOS the application, MK.2, Volume Controller's Auto mixer, Output Device
Control and the System media/volume keys were observed again. Rows without a
CachyOS note rest on the Fedora observations. No kernel module, DKMS package or
security change is used, so the anti-cheat kernel configuration is unaffected.

[Application](#stream-deck-application) ·
[Basic functions](#basic-stream-deck-functions) · [Plugins](#plugins) ·
[Installer and Wine builds](#installer-and-wine-builds)

## Status legend

- 🟢 **Verified** — the stated behavior was observed on the tested setup.
- 🟡 **Partial** — only the listed paths are verified; limitations apply.
- ⚪ **Untested** — no functional acceptance recorded.
- 🔴 **Not implemented / Unavailable** — the feature is not provided.

The first column uses the dots defined above. Detailed observations and test
boundaries are in [STATUS.md](STATUS.md).

## Stream Deck application

| Status | Area | Scope / limitations |
| :---: | --- | --- |
| 🟢 | Startup and main GUI | Original Windows application through the existing Wine installation. |
| 🟢 | `streamdeck://` callbacks | Browser/portal handoff to an existing same-prefix instance; encoded and Unicode contents supported. |
| 🟢 | Marketplace OAuth | Account linking in the original application. |
| 🟡 | Marketplace installation | Volume Controller installation; other downloads and updates are untested. |
| 🟢 | Existing profiles and resources | Preserved in the original application; the bridge does not rewrite profiles. |
| 🟡 | Plugin settings / property inspector | Auto panel/Step Size and visible Output Device Control lists; shared Wine font fallback is built into installation. Manual/device actions require separate behavioral acceptance. |
| 🟢 | Notification popup rendering | User-confirmed after applying the application's native software-renderer preference; included in standard installation for the audited build. [Evidence](STATUS.md#resolved-notification-rendering-after-windows-backup-import). |
| 🟢 | Bridge installation and removal | User-only integration with reversible, scoped MIME/portal, menu and native renderer preference changes. |
| 🟡 | Core Audio registration after Wine updates | A Wine package change makes the prefix run `wineboot --update`, which restored Wine's own COM registration and broke Output Device Control on CachyOS. The launcher now runs a pending update first and re-applies only the owned registration before start; `deckbridge diagnose` shows its state. Unit-tested; the live start reported `current`, and the automatic repair path awaits the next Wine package update. [Details](compat/windows/core-audio.md#wine-updates). |
| 🔴 | In-app application update | Under Wine the update MSI removes the installed version and then fails; observed with 8.0.0.24582. The installer turns off the background update check (its effect is not yet observed). [Details](STATUS.md#launcher-versions-and-the-80-update-incident). |
| 🟡 | Upgrades through the installer | `install --version V --beta --upgrade` with a prefix snapshot: 7.6.1 → 8.0.0.24582 and the snapshot restore verified in an isolated prefix. |
| ⚪ | Stream Deck 8.0.0.24582 (beta) | Installs; startup, device, plugins and DeckBridge untested. |

## Basic Stream Deck functions

| Status | Function | Scope / limitations |
| :---: | --- | --- |
| 🟢 | MK.2 USB/HID connection | Device access and connection through the original application. |
| 🟡 | Key images and physical buttons | Volume Controller's dynamic Auto profile; other actions require separate testing. |
| 🟡 | Profile loading | Existing profiles and dynamic Auto profile; navigation, folders and switching are not exhaustively tested. |
| 🟡 | Virtual Stream Deck | Startup window identified by the user; virtual key actions and shortcuts remain untested. |
| 🟡 | Launching native Linux applications | Allowlisted CLI/Wine handoff; physical GUI-launch action untested. |
| ⚪ | Opening allowlisted URLs | Provider implemented; physical action/browser behavior untested. |
| ⚪ | Original Wine hotkey actions | Desktop-wide shortcuts require separate testing. |
| 🔴 | Native Wayland hotkeys, text and clipboard injection | No native input backend. |
| 🟢 | System Multimedia: Play/Pause, Previous, Next | Optional [media-key bridge](compat/windows/media-keys.md) controls one MPRIS player (Playing > Paused > Stopped). User-confirmed on CachyOS. Stop is implemented but untested. |
| 🟢 | System Multimedia: Mute, Volume Down, Volume Up | Same bridge; native default output, Windows semantics (2 points per press, unmute on change). Requires the native audio backend and output write permission. User-confirmed on CachyOS. |
| ⚪ | Multi Actions and automatic profile switching | No functional coverage. |
| ⚪ | Other device models, dials, touchscreens and hotplug | Current device coverage is limited to MK.2. |
| 🔴 | Volume-change feedback sound | Not provided. |

## Plugins

| Status | Plugin | Version | Scope / limitations |
| :---: | --- | --- | --- |
| 🟡 | Elgato Volume Controller | `2.0.5.201` | Auto app discovery, app/System output volume, icons/text and event-stream filtering. With optional shared [Core Audio support](compat/windows/core-audio.md), Output Device Control works for a selected Virtuoso output and Default; isolated volume/mute/restore passed. On CachyOS, Default and an NVIDIA GPU audio output were confirmed after the COM registration repair; the Auto mixer worked unchanged. Faster response confirmed by the user after optimization/restart; exact timing measured at the API boundary. Input hardware, physical mute, Manual Detection and dials remain unverified. [Details and limits](compat/plugins/volume-controller.md). |
| ⚪ | Elgato Tutorial | `1.0.4.3` | No functional coverage. |
| 🟡 | Audio Switcher / Audio Devices | `3.2.0.90` | Set Audio Device → Output / Default switches to the selected Virtuoso Wireless output, confirmed through the original key and native readback. Native monitor names appear in the original list. Multiple physical monitors, Toggle, switching back and independent key-indicator behavior remain unverified. Input and Communications routing are unsupported. [Scope](compat/plugins/audio-switcher.md). |
| ⚪ | Other plugins / versions | — | Other consumers of the shared Core Audio boundary and other plugin versions require separate acceptance. |

Volume Controller uses an exact version/hash contract. Direct PipeWire streams
without Pulse handles are read-only. Settings UI requires the
[WebEngine workaround](USAGE.md#original-plugin-settings-under-wine). Protocol
limits and the startup edge with no enumerated applications are documented in the
[plugin compatibility notes](compat/plugins/volume-controller.md).
Stream Deck Icon Library is an asset bundle and is not counted as plugin support.

## Installer and Wine builds

| Status | Item | Scope / limitations |
| :---: | --- | --- |
| 🟢 | Fedora 44, Wine 11.20 Staging x64 | Original installation; #59891 static audit passed using symbols; MK.2 works. |
| 🟡 | Arch/CachyOS installer paths | Package selection, `pkexec pacman -S --needed`, `repo-check` and diagnostics verified with fake tools and read-only on CachyOS. A fresh installation on CachyOS has not been run; the working prefix was migrated from Fedora. |
| 🟢 | CachyOS `wine 11.23-1.1` (`cachyos-extra-znver4`, non-staging) | #59891 static audit passed on stripped modules (export table, `__func__` name, `.pdata`); pacman `mtree` digests match; MK.2 works. |
| 🟡 | Installation wizard | Dialog order, consents, license extraction and commands verified with scripted dialogs, a stand-in `kdialog` and dry runs on CachyOS. The license text was read from the 7.6.1 MSI cached in the working prefix. The `.desktop` launcher starts the wizard next to it through KDE and GLib. A real fresh installation through the wizard, `zenity` and Fedora have not been run. |
| 🟡 | Launcher (AppImage) | Builds; starts offscreen and through FUSE on CachyOS; pages verified offscreen. Not yet used on the desktop for an installation, upgrade or plugin change; Fedora untested. |
| ⚪ | Other distributions and Wine builds | Not handled by the installer; dependency installation fails explicitly. |

Details: [installer](../installer/README.md).
