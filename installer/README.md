# Stream Deck installer for Wine (Fedora, Arch/CachyOS)

Installs and launches the official Elgato Stream Deck for Windows x64
`7.6.1.23033` in an isolated, installer-owned Wine prefix, for the MK.2
`0fd9:0080`. It does not install a replacement for the Elgato application and
ships no vendor binaries: the MSI is downloaded from Elgato's own URL.

DeckBridge (the rest of this repository) builds on this installation. Commands
below run from the repository root.

## Running and logs

After installation, choose **Stream Deck (Wine)** from the KDE menu or run:

```bash
streamdeck-wine
streamdeck-wine-diagnose
```

The menu entry uses `streamdeck-wine --menu`. When DeckBridge is installed, the
start is handed to `deckbridge streamdeck`, which applies the stored WebEngine
preferences needed for plugin settings and the opt-in compatibility features.
Without DeckBridge it starts the original application through Wine. Plain
`streamdeck-wine` keeps the direct start. Before switching modes, quit the
running application with **Quit** in the tray; closing the window does not end
the process.

The commands live in `$HOME/.local/bin`. Diagnostics record the Wine version,
the application process (also after its thread is renamed to `CrBrowserMain`),
USB, ACLs, `hidraw`, Winebus entries and recent errors. Button reports are not
read.

Installation and launch logs: `$HOME/.local/state/streamdeck-wine/logs`.
Application log:
`$HOME/.local/share/streamdeck-wine/prefix/drive_c/users/$USER/AppData/Roaming/Elgato/StreamDeck/logs/StreamDeck.log`.

### Privacy of diagnostic data

Diagnostics can contain the account name, home paths, device identifiers and
system information. Keep logs, screenshots, profiles, prefix copies and
machine-specific reports outside the repository, and remove private data before
sharing diagnostics. `.gitignore` also excludes local logs, profiles and `.env`
files.

Stop only this prefix, for example after a hang:

```bash
installer/streamdeck-wine.sh stop
```

Verbose mode, after quitting the running instance:

```bash
STREAMDECK_WINE_DEBUG='+timestamp,+pid,fixme-all,trace+hid,trace+plugplay' installer/streamdeck-wine.sh launch
```

## Installing or reinstalling

```bash
installer/streamdeck-wine.sh diagnose
installer/streamdeck-wine.sh repo-check
```

The package manager is chosen from `/etc/os-release`. `fedora` in `ID` or
`ID_LIKE` selects RPM/DNF. `arch` (for example CachyOS, `ID_LIKE=arch`) selects
pacman. Other distributions make `repo-check` and dependency installation fail
explicitly. On Arch, `repo-check` reads only the local pacman sync database and
does not refresh it, because a refresh belongs to a full system upgrade.

Review `installer/scripts/system-dependencies.sh` before the administrator step.
It checks for missing commands and installs only the missing packages:

- **Fedora:** DNF from the `fedora` and `updates` repositories only, with
  signature checks.
- **Arch/CachyOS:** `pkexec pacman -S --needed` (the KDE password dialog; `sudo`
  when `pkexec` is unavailable). Packages come from the repositories in
  `pacman.conf`, with pacman's signature checks and transaction prompt. There is
  no `-y`, to avoid a partial upgrade. If a download fails, run a full system
  upgrade first. Packages: `wine`, `curl`, `python`, `usbutils`, `acl`,
  `msitools`, `icoutils`, `ripgrep`, `binutils`, `util-linux`, `fontconfig`,
  `ttf-liberation`, `7zip`, `make`, `pipewire`, `libpulse`. The AUR is not used.

Administrator rights cover only the package manager or the separately approved
udev rule. `msitools` and `icoutils` are needed only for a fresh installation
(MSI validation and icon extraction). `7zip` reads the MSI for the license text
and the firewall workaround; `make`, `pw-dump` and `pactl` are used by DeckBridge.

`system-dependencies.sh --list` prints the missing packages and changes nothing.
The installation wizard shows that list and, after the user approves it, runs
`--yes`: it always elevates through `pkexec` and passes `--noconfirm` (pacman) or
`-y` (DNF), so the package manager does not ask a second time in the terminal.

The MSI installs silently, so its license page is never shown. Read it first:

```bash
installer/streamdeck-wine.sh license ~/streamdeck-license.txt
```

This downloads and verifies the MSI like `download`, then writes the license
agreement embedded in it as plain text. 7-Zip reads the MSI string table; the
MSI stays unchanged. Exit code 3 means that the MSI was verified but its text
could not be read. The installation wizard shows this text and installs only
after the user accepts it.

After approving the dependency installation:

```bash
installer/streamdeck-wine.sh install --allow-admin
```

The installer requires Wine >= 11.16. It also audits the installed `user32`,
`dnsapi`, `winebus` and `hidclass` modules with `installer/scripts/audit-wine.py`.
It compares their SHA256 with the installed package metadata: RPM on Fedora, the
pacman `mtree` on Arch. It also records evidence of the implementations needed
for Wine bug #59891. The audit runs offline and neither downloads nor changes
anything.

Arch and CachyOS ship Wine's PE modules without symbol tables. The audit then
locates functions without debug files:

- exported functions through the PE export table;
- the static `xfer_completion` through the `__func__` name that Wine's TRACE
  macros compile into the module;
- function extents through the x64 `.pdata` table.

A function that cannot be located unambiguously fails the audit instead of
passing. Audited Wine builds are listed in the
[compatibility tables](../docs/COMPATIBILITY.md#installer-and-wine-builds).
A different compiler or code layout in a future release may need new analysis.
A physical device test remains necessary.

The installer creates a marked x64 prefix,
`$HOME/.local/share/streamdeck-wine/prefix`, configured as Windows 11. An
existing directory or prefix without the ownership marker stops the operation.
Existing prefixes are never adopted or emptied. Rerunning the installer does not
reinstall an application that is already managed and present in the requested
version.

### Versions, upgrades and snapshots

Without `--version` the installer uses the default verified version from
`installer/versions.json` (7.6.1.23033). A verified version must match the
pinned SHA256 of its MSI and of its firewall-workaround copy. Other versions are
accepted only with `--beta`, and only when Elgato's update feed offers them at
`https://edge.elgato.com/egc/windows/sd/Stream_Deck_<version>.msi`; their MSI is
validated structurally (`validate-msi.py MSI VERSION`: product, manufacturer,
the Stream Deck upgrade code, version, x64 template and the `StreamDeck.exe`
file row) and `prepare-firewall-workaround.py` applies the same single-byte
checks without a pinned digest. Commands:

- `versions` prints the verified and feed versions as JSON.
- `download|license|install --version V [--beta]` select a version.
- `install --upgrade` replaces an installed version. Stream Deck must be
  stopped. The prefix is copied to `snapshots/<time>-<old version>` first
  (reflink when the file system supports it, otherwise a full copy after a free
  space check) and restored automatically when the MSI fails. Downgrades are
  refused.
- `snapshots` lists them; `restore-snapshot NAME --yes` swaps one back in and
  keeps the replaced prefix as `replaced-<time>`. Snapshots and replaced
  prefixes stay until you delete them by hand.
- `update-check status|disable|enable` controls the application's own
  background update check (the `background_check_for_update_disabled`
  setting). `install` disables it unless `--keep-update-check` is given; each
  change keeps a verified copy of `user.reg` in the state backups. The in-app
  updater must not be used under Wine: the MSI major upgrade removes the old
  version first, its firewall step fails, and Wine's rollback does not restore
  the old version.

### Two required workarounds

1. **Fonts:** without Tahoma, Chromium can recurse during font initialization.
   The installer sets the installed Liberation Sans in six window metrics of
   this prefix, keeping the user's own non-Tahoma settings. The original metrics
   are backed up to
   `$HOME/.local/state/streamdeck-wine/backups/windowmetrics-before-liberation.reg`.
   EXE and DLL code stays unchanged.
2. **MSI:** the official MSI fails with Windows Firewall error `0x80004001`.
   The installer retries with the documented `DISABLEROLLBACK=1`, keeping logs.
   For this version, disabling rollback alone was not sufficient.

Optional, separately approved MSI workaround:

```bash
installer/streamdeck-wine.sh install --allow-firewall-workaround
```

This switch approves running a local copy of the MSI with
`Wix5FirewallException.Attributes: 0 -> 1` (**IgnoreFailure**). The copy's
Authenticode signature becomes invalid; the original stays untouched. Exactly
one metadata byte changes. All other tables and embedded streams, including
CAB/EXE/DLL, are compared and stay identical. The workaround does not change the
system firewall, SELinux or Wayland permissions, and is limited to the exactly
verified 7.6.1.23033 file.

Original source:
[MSI on edge.elgato.com](https://edge.elgato.com/egc/windows/sd/Stream_Deck_7.6.1.23033.msi).
The official [update feed](https://gc-updates.elgato.com/windows/sd-update/final/app-version-check.json)
confirmed the version and URL. ProductName, Manufacturer, ProductVersion, MSI
architecture and the StreamDeck.exe version in the File table are also checked.

SHA256 of the downloaded original:

```text
a42157fa5a44f1bc0426e7aa0fa25856206bfc811f5162d3f283704172b7b3cf
```

The checksum documents the downloaded bytes; it is not an independent checksum
published by the vendor. The URL, HTTP headers, metadata, SHA256 and the local
copy's audit are kept in `$HOME/.cache/streamdeck-wine`.

## USB and udev

Fedora 44 gives the MK.2 `ID_AV_PRODUCTION_CONTROLLER=1` and `TAG=uaccess`.
CachyOS also gives it `uaccess`, so no udev rule is needed there. Diagnostics
check the user's ACL and open the matching `/dev/hidraw*` for reading and
writing. The hidraw number can change after replugging.

`installer/udev/70-streamdeck-mk2-wine.rules` is a minimal optional fallback for
`0fd9:0080` only and is not installed automatically. It introduces no `0666` or
global HID permissions. If access is missing on another machine, after reviewing
the rule and approving the administrator step:

```bash
bash installer/udev/configure-hid.sh --allow-admin
```

The script keeps an existing different rule, reloads udev, triggers only the
matching hidraw and checks access again. The rule sorts before
`73-seat-late.rules`, which applies the active user's ACL.

Close any application holding the device through libusb. If the interface still
has no `usbhid` afterwards, replug the MK.2. Diagnostics identify the USB owner;
the installer does not stop other applications automatically.

## Kernel and anti-cheat

The installer and DeckBridge need no kernel modules, DKMS packages or changes to
security settings. This keeps them compatible with kernels such as
`linux-cachyos-eac` (lockdown, enforced module signatures) and with Easy
Anti-Cheat.

## KDE Wayland and the diagnostic profile

Final tests ran in a KDE **Wayland** session through Wine's `winex11.drv` on
XWayland. The session was not switched to X11.

The **Wine Test** profile (`installer/scripts/create-test-profile.py`) contains
Notepad, a KDE message, typing text and Ctrl+A. It was added as a new profile
folder in the private prefix, keeping the default profile. Importing through the
GUI showed a white DirectComposition dialog, so the diagnostic profile was added
while the application was closed, without changing existing profiles.

The Linux OK action opens `C:\streamdeck-wine-tests\linux-dialog.cmd`, which runs:

```bat
start /unix /usr/bin/kdialog --title "Stream Deck Wine" --msgbox "Stream Deck uruchomil program Linux. Test OK."
```

This is a confirmed way to start specific Linux programs from an Open action.
Ctrl+A works in Wine's Notepad but not in a native KDE Wayland dialog. No uinput
key injection was configured and session security was not changed. The
[GlobalShortcuts portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html)
registers application shortcuts; it does not turn Windows `SendInput` into
general Wayland keyboard access. DeckBridge's opt-in
[media-key bridge](../docs/compat/windows/media-keys.md) covers the System
plugin's media and volume keys without such access.

## Optional autostart

A template is prepared at
`$HOME/.local/share/streamdeck-wine/autostart-template.desktop`. KDE autostart
**stays disabled** until you explicitly agree:

```bash
installer/streamdeck-wine.sh autostart-enable --approved
```

`autostart-disable` removes that entry again, only if it is unchanged.

## Uninstallation

```bash
streamdeck-wine-uninstall --yes
```

This removes the application through its exact MSI ProductCode, plus the
unchanged launcher, icon and autostart files this installer created. Modified
user files are kept. The prefix, profiles, helper scripts, cache and logs are
kept; there is no automatic `rm -rf` of data. Before MSI removal, profiles,
settings and the registry are copied to `backups/before-uninstall.*` next to the
logs. Missing profile files are restored after the MSI, without overwriting kept
files. System packages stay, because other programs may use them.

If the optional udev rule was installed on another machine, removing it needs a
separate administrator approval:

```bash
streamdeck-wine-uninstall --yes --allow-admin
```

The uninstaller was not run on the working installation during acceptance.
Its syntax and the protection of unmanaged directories were checked; final
functional tests ran on the kept, working application.

## Tests

`make check` in the repository root includes the installer: shell syntax, Ruff
and the `tests/test_installer_*.py` suites. They use fake `pacman`, `pkexec`,
`sudo`, `rpm` and `wine` commands. They install no packages, request no
privileges and never touch the prefix. Audit tests only read the installed Wine
modules and modify copies in a temporary directory.

## Technical sources

- [Elgato Stream Deck 7.6.1 release notes](https://help.elgato.com/hc/en-us/articles/52643738310417-Elgato-Stream-Deck-7-6-1-Release-Notes).
- [Wine bug #59891 in the WineHQ archive](https://list.winehq.org/hyperkitty/list/wine-bugs%40list.winehq.org/message/C3NOMI7IDKJUYHHPSJAJOS47Q3IIJVC6/).
- [WiX IgnoreFailure](https://docs.firegiant.com/wix/schema/firewall/firewallexception/).
- [Windows font initialization in Chromium](https://chromium.googlesource.com/chromium/src/+/HEAD/ui/gfx/system_fonts_win.cc).
