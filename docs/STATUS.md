# Status — 2026-12-09, Europe/Warsaw

## Launcher, versions and the 8.0 update incident

### The 8.0 update incident

The user accepted the in-app update from 7.6.1.23033 to 8.0.0.24582. The setup
ended with "Setup Wizard ended prematurely" and Stream Deck was gone from the
prefix. The 8.0 MSI is a major upgrade: it removes the installed version first,
then its WiX firewall custom action fails under Wine (`0x80004001` → 1603), and
Wine's rollback does not bring the old product back. The downloaded 8.0 MSI and
the affected prefix files were backed up privately; 7.6.1 was reinstalled with
the bundled installer and the firewall workaround, and `deckbridge diagnose`
again reported the application, Core Audio registration, the MK.2 HID node and
the media keys as ready. The user has not yet confirmed the app on the device.

Installer defects found while restoring it, now fixed:

- The registry check after the MSI looked up a literal `$code` key: inside
  double quotes `\$code` kept the dollar sign. It now uses `\\$code`.
- Wine and Elgato services started by the MSI inherited the install lock
  (fd 9) and kept it, so every later run reported "Another install/uninstall
  operation is running". All Wine calls now close fd 9.
- A reinstall refused the menu entry that DeckBridge had taken over; such an
  entry is now kept unchanged.
- A fresh account without `~/.local/share` failed to create the installation
  folder; the parents are now created.
- The Wine version check resolved the package owner of `./wine` once `wine`
  became a shell function; it now uses the executable on `PATH`.

### Stream Deck versions and upgrades

Observed, in a temporary `HOME` with the real MSIs and Wine 11.23 on CachyOS
(never the working prefix):

- `install` of the default 7.6.1.23033: pinned MSI digest, workaround digest,
  registration `DisplayVersion 7.6.1.23033`.
- `install --version 8.0.0.24582 --beta --upgrade --allow-firewall-workaround`:
  the feed offered 8.0 as `Manual` with the official address; the structural
  MSI validation, a reflink snapshot and the workaround copy passed, and the
  registry and `StreamDeck.exe` then reported 8.0.0.24582. The 8.0 MSI has the
  same firewall table and upgrade code as 7.6.1.
- `snapshots` and `restore-snapshot NAME --yes` returned the prefix to 7.6.1
  (registry, `installed.json` and `StreamDeck.exe`), keeping the replaced one;
  a following `install` of 7.6.1 did not run the MSI again.
- Without `--beta`, 8.0 is refused before anything is downloaded (test).

Not observed: Stream Deck 8.0 starting, the device, plugins or DeckBridge with
8.0, and the automatic restore after a failed upgrade MSI (only its code path).

### Elgato's own update check

`StreamDeck.exe` keeps its settings in `HKCU\Software\Elgato Systems
GmbH\StreamDeck`. The string `background_check_for_update_disabled` sits among
that group's keys (`NUMBER_OF_LAUNCH`, `hasBeenLaunchedBefore`,
`msg_box_quit_dont_show_again`), whose booleans are stored as `"true"`.
`update-check disable` wrote it in the temporary prefix and, with a verified
copy of `user.reg`, in the working prefix; `status`/`enable` read and removed it.
That the application honours it, and that no update prompt appears, has not
been observed yet. No Elgato binary is changed.

### Launcher and AppImage

The launcher (Qt for Python) and `tools/build_appimage.py` are new. Observed:

- `make appimage` built a 33 MB image. It contains no `*.token`, log, `.env`,
  configuration or home path; Qt for Python is reduced to QtCore, QtGui,
  QtWidgets and QtSvg with the libraries they and the xcb/Wayland plugins need.
- The packaged launcher started offscreen during the build. The `.AppImage`
  itself ran through FUSE for 25 seconds in an empty `HOME` without errors and
  fetched only Elgato's version feed.
- Offscreen renderings of Home (missing packages block installation) and
  Versions (8.0 as beta) with the bundled Qt; Plugins with the working
  configuration, including the advanced view and the cascade from
  `audio.enabled`, without writing it.

Not observed: the window on the real KDE session, an installation, upgrade,
restore or plugin change started from the launcher, `pkexec` from the launcher,
the AppImage menu entry, Fedora, and other desktops.

## Installation wizard

`install-wizard.sh` / `install-wizard.desktop` start a dialog-driven wizard
([usage](USAGE.md#installation-wizard)) that joins the Wine installer and the
DeckBridge installation for users without terminal experience. It adds no new
installation logic. New pieces: `system-dependencies.sh --list/--yes`, the
installer's `license` command and named feature switches for `tools/setup.py`.

Observed evidence on CachyOS:

- `extract-license.py` read the license agreement from the Stream Deck
  `7.6.1.23033` MSI kept in the working prefix's Windows Installer cache. The
  string table holds exactly one RTF document; the converted text has no RTF
  syntax left. The text stays local; neither it nor the MSI is committed.
- Dry runs with a stand-in `kdialog` walked both paths: the working
  installation (kept; only DeckBridge and features) and an empty data/config
  directory (packages, download and license, firewall question, installation,
  features, autostart, start). The real read-only package check listed
  `msitools` and `icoutils` as missing on this host.
- `install-wizard.desktop` passes `desktop-file-validate`. Launched through
  `gio launch` and `kioclient exec`, it started the script next to it from a
  folder whose name contains a space.
- Hardware-free tests cover the dialog order, declined and failed steps,
  feature preselection and editing, `kdialog`/`zenity` arguments, terminal
  answers, RTF conversion and the dependency modes.

Not yet observed: a real fresh installation through the wizard, real `pkexec`
package installation with `--noconfirm`/`-y`, real `kdialog` and `zenity`
windows, and Fedora.

## CachyOS migration

The working installation moved from Fedora 44 to CachyOS with the existing
prefix, profiles and DeckBridge configuration.

| Item | Observed state |
| --- | --- |
| Host | CachyOS, kernel `7.3.7-2-cachyos-eac` (lockdown integrity, enforced module signatures), KDE Plasma `6.8.4`, Wayland |
| Wine | `wine 11.23-1.1` from `cachyos-extra-znver4` (non-staging); PE modules without symbol tables |
| Audio | PipeWire `1.6.12`, WirePlumber `0.5.19` |
| Device | MK.2 `0fd9:0080` with distribution `uaccess`; no project udev rule |
| Toolchain | Python `3.14.10`; MinGW from the pinned portable toolchain only |

No kernel module, DKMS package, udev rule or security setting was added.

### Output Device Control: registration reverted by the Wine update

Reported: Volume Controller's Output Device Control changed nothing for Default
or a selected NVIDIA GPU output, while the Auto mixer worked. The prefix registry
showed Wine's stock `InprocServer32` for the MMDevice class instead of the owned
bridge. The prefix's `.update-timestamp` no longer matched the new package's
`wine.inf`, so the first start ran `wineboot --update`, which re-registered
Wine's DLLs. After a SHA256-verified backup of the changed prefix files, the
owned registration was re-applied through the installer's activation path. After
restarting the application, the user confirmed control of both Default and the
NVIDIA output.

To prevent a silent repeat, the launcher now runs a pending prefix update itself
and re-applies only a stock Wine value before the application starts.
`deckbridge diagnose` reports the registration state. The first live start after
the change printed `registration: current`. The repair path is unit-tested and
will first run live at the next Wine update. Details:
[Core Audio, Wine updates](compat/windows/core-audio.md#wine-updates).

### System Multimedia keys

Reported: Play/Pause, Previous and Next from the System plugin did nothing. The
Fedora baseline had no coverage of these keys. A probe confirmed that Wine
delivers the application's `SendInput` media keys to a low-level hook in another
process of the same prefix, flagged as injected. The new opt-in
[media-key bridge](compat/windows/media-keys.md)
([ADR 0006](adr/0006-media-key-bridge.md)) forwards them as fixed command
numbers. The daemon sends transport keys to one MPRIS player and volume keys to
the native default output.

The first deployment covered transport keys. The user confirmed Play/Pause,
Previous and Next, and reported that Mute and Volume Down/Up still did nothing.
After Windows volume-key semantics were added and redeployed, the user confirmed
all six keys. `deckbridge diagnose` showed 18 commands, 0 failed and 0 rejected.
Stop was not pressed. Each deployment was preceded by a verified backup of the
installed runtime and configuration. **205 hardware-free tests pass.**

### Log noise and imported paths

Stream Deck repeatedly calls `WTSQuerySessionInformationW` with class 25
(`WTSSessionInfoEx`) while checking whether the active console user is the
current user. Wine does not implement this class (Staging does not either), so
the call returns FALSE. The application treats that as the same user and runs
the action. The log entries are harmless; nothing was patched.

Some profile paths imported from Windows keep the previous account name
spelling. Wine resolves them case-insensitively, so they were left unchanged.

### Installer port and Wine audit

The installer, previously the separate private `streamdeck-linux` repository,
now lives in [`installer/`](../installer/README.md) and is covered by `make check`
(22 additional tests). It selects DNF or pacman from `/etc/os-release`. On Arch-like systems, dependencies are installed through
`pkexec pacman -S --needed` without a partial upgrade, and `repo-check` reads the
local sync database. Diagnostics list pacman packages. The #59891 static audit
verifies module digests against the pacman `mtree`. It locates functions in the
stripped CachyOS modules through the PE export table, the `__func__` debug-name
string and `.pdata`. All four checks pass on `wine 11.23-1.1`, offline. During
the investigation, `objdump` queried the configured public debuginfod servers
with the three module build IDs and found no debug files; the audit now disables
debuginfod. `msitools` and `icoutils` are not installed on this host. They are
needed only for a fresh MSI installation.

## Native endpoint display names

Audio Switcher's list previously displayed Wine's cached GPU/controller name,
although native metadata included the attached HDMI monitor. The shared read-only
property-store wrapper now returns the current native description for
`PKEY_Device_FriendlyName`. A per-node `node.nick` leads the description when
available, so an attached display name appears before the shared GPU model.
Device IDs, exact mapping, other properties and writable stores retain Wine's
behavior. Default aliases and unavailable metadata fall back to Wine names.

Synthetic tests cover multiple ports on one controller, different monitor names
and duplicate display labels without merging endpoint identities. A real Wine
COM probe verified seven property stores, including five exact native labels and
two fallback aliases, plus identity/refcount/volume callback checks. The user
confirmed the original list now includes LG. Follow-up removes the duplicate
nickname from the controller suffix and collapses Wine's repeated outer
Speakers/Microphone wrappers in unavailable-name readback, leaving IDs, cached
registry values and the plugin's unavailable status unchanged. The regression
probe also verified all 15 unavailable entries: 41 reads, zero writes.
**183 hardware-free tests pass**. The guided update restarted the application,
preserved configuration and issued no audio setter. The user confirmed the
original plugin's refreshed list shows LG once and a single Speakers wrapper
for the unavailable entry. Multiple physical monitors remain untested.

## Audio Devices: Set Audio Device output switching accepted

The installed Audio Switcher 3.2.0.90 contract was audited against its pinned
AudioDeviceLib source. Shared `IPolicyConfigVista` support now implements Output
Default selection, native default readback and physical-endpoint change
notifications. Input/Communications writes and unrelated policy methods are
explicitly unsupported. The backend/CLI expose `audio.output.default` with a
separate default-off permission and optional output-ID allowlist.

The native library and dedicated policy probe build with warnings-as-errors.
Real Wine COM reads identify the physical native default with correct interface
identity/lifetime. A memory-only test passed selection, getter, matching Windows
callback and restoration; its two RPC writes invoked zero host setters. The
native defaults were unchanged. The original volume COM probe still passes.
Policy COM registration/readback/rollback restored its original absence on the
real prefix, without audio mutations. **179 hardware-free tests pass**.

After the authorized app shutdown, the guided update installed the new library,
enabled the separate policy/routing gates and restarted Stream Deck. The original
Audio Switcher process maps the current installed library, and its service is
listening without rejected requests or monitor failure. The update itself issued
no routing command. In the separately authorized manual test, the user selected
Output / Default and the current Virtuoso Wireless entry, pressed the original
Set Audio Device key and confirmed successful switching. A native read observed
Virtuoso Wireless as the default, with one bridge write and zero rejected
requests. Toggle, switching back, independent key-indicator behavior, Input and
Communications are not established by this test. Details:
[Audio Switcher scope](compat/plugins/audio-switcher.md),
[ADR 0005](adr/0005-default-output-policy.md).

## Installed Core Audio controls and latency follow-up

The shared Core Audio boundary is integrated into the standard installer and
user daemon behind `[compat.windows.core_audio].enabled`, default off. Opted-in
updates automatically prepare the hash-pinned isolated compiler, build the DLL,
install hash-tracked private files and manage the single prefix-local COM factory.
The original application, plugin and Wine DLL files remain unchanged. The local
preference is enabled for button-driven input/output control; that does not
authorize automatic hardware/microphone mutation tests.

Wine 11.20's combase opens the prefix's Machine Classes hive directly, so HKCU
registration was ineffective. Installation now journals the exact stock
`InprocServer32` strings in that owned prefix and restores them on opt-out or
deactivation. A real rollback probe observed the original Wine factory again;
reapplying the bridge restored actual native readback. A registered COM probe
passed identity/callback/lifetime checks, and restarting the installed daemon
delivered a real Windows resynchronization notification with no setters.
Unknown custom registrations remain preserved. An enabled update repairs a
registration only if it exactly matches the recorded stock values again.

The user confirmed Output Device Control works with both a selected Virtuoso
output and Default, then reported slow response compared with Auto Detection.
Profiling found repeated whole-process searches and repeated native inventories.
The fix keeps 16 candidate process IDs but rechecks socket ownership, UID, exact
prefix and mapped DLL for every connection. Read snapshots expire after 250 ms
and native events invalidate them earlier; event bursts are coalesced. Setters
force fresh lookup/readback and retain backend identity, permission and balance
checks. Default writes additionally require the selected endpoint to remain default.
Unchanged installed files retain their inodes, preserving mapped-library identity
across Python-only updates.

On the same real x64 COM read-only probe, disabling these optimizations took
3332.3 ms for 30 reads/120 native commands; enabling them took 562.1 ms for the
same 30 reads with four commands. Median peer verification fell from 82.9 to
2.7 ms. These are aggregate probe timings, not measured physical-key latency.
The Windows synthetic-event probe also passed with zero host setters.
After the cache changes, the unchanged original addon again passed 25%/mute/restore
on the isolated null output (four writes, 42 reads), preserving unrelated audio.
The fixture was removed. Registered reads and daemon-restart callback recovery
also passed after installation; private config and unchanged DLL/token inodes
were preserved. **163 hardware-free tests pass**. An already running plugin had
kept Wine's stock factory after the registration repair and sent no writes to
the bridge. After the required one-time app restart, the user confirmed that the
same Output Device Control key worked and responded faster. Exact physical-key
latency was not measured. Input-device writes, physical mute and dials remain
separate acceptance boundaries.

## Initial Core Audio implementation and isolated output acceptance

The native endpoint backend and private IPC/CLI are implemented:
`audio.devices.list`, `audio.device.volume`, `audio.device.mute`. Input/output
writes default off independently of the existing System/application gates.
The initial inventory found Virtuoso. At this stage the installed runtime exposed
read-only inventory, with private configuration byte-identical. That milestone
had **141 hardware-free tests**; installed integration is recorded above.

The compiled Windows library implements the MMDevice enumerator factory,
collection/device/endpoint wrappers, scalar/mute API and exact Wine GUID-to-native
name mapping. A real COM probe read nine endpoints (including the isolated
fixture), observed actual levels down to about 60%, passed nine `IUnknown`
identity checks and balanced unload/refcount checks. Its transport saw 18 reads,
zero writes and zero rejected peers. A process-local activation context also let
the original unchanged Volume Controller addon read those actual levels. No
persistent COM registration or vendor-file change was needed.

Windows callback registration/removal and event delivery are now implemented.
The latest read-only COM run, after the fixture expired, passed seven identity
and callback-lifecycle checks with 21 reads and zero writes. A separate run
delivered a real Windows callback for a memory-only simulated native change;
no host volume setter was invoked. Hardware-free tests also verify setter context
GUIDs, default-alias notification, event deduplication and monitor-loss behavior.
Unsupported methods fail explicitly. The later deployment and reconnect results
are recorded above. Details and developer commands:
[Core Audio scope](compat/windows/core-audio.md).
After separate explicit user approval, the original unchanged addon passed
25% → mute → restoration on a fresh isolated null output. Both its Windows
readback and the native channel/mute snapshot confirmed restoration. The backend
allowlist admitted only that output; every input and other output was blocked.
The run made four write requests and 33 reads. Surviving unrelated streams,
other sinks and default devices were unchanged, and the holder removed the
fixture afterwards. No automatic hardware/microphone volume test was performed.

## Manual Detection and device-list follow-up

Read-only calls through the unchanged Windows device addon enumerated seven
active Wine endpoints (four inputs, three outputs) and both default roles. An
isolated SDK fixture running the unchanged plugin received Manual Detection's
application data and both device lists. No key/dial/audio mutation was sent.
The real Manual inspector also contained valid application options; the user
confirmed that its expanded popup appeared blank.

Popup capture showed backgrounds/highlights without labels. A live DOM comparison
changing only Arial to Liberation Sans immediately rendered the original labels;
a color-only comparison did not. Selection indices were unchanged and temporary
styles restored. Additional Qt Quick software rendering was ineffective and is
not included. No new Core Audio shim or plugin protocol is required for this issue.

Shared Wine font fallback is now implemented in `compat/windows/fonts.py`, with
bounded registry helpers shared by the native surface preference manager.
Installation/update and deactivation own the single Arial alias reversibly, with
verified backups, journal recovery, explicit opt-out and user-override preservation.
The local installation passed, kept private configuration byte-identical and
verified readback. **114 hardware-free tests pass**. The user confirmed visible
names in normal use and supplied the Output Device Control panel. The normal
process has no debugger, Qt Quick trial or diagnostic flags. Manual audio actions
and individual input-list visual acceptance remain separate gates.

Before the Core Audio implementation, Output Device Control did nothing,
including with Virtuoso selected. In
Wine 11.20, `AEV_SetMasterVolumeLevelScalar` returns `E_NOTIMPL`, its getter returns
constant 1.0, and mute is stored only in the wrapper. Read-only original-addon
observations returned 1.0 on all seven endpoints. Enumeration does not establish
control; the Audio Router System setter uses a different boundary.
No device setter was invoked automatically. Shared Core Audio endpoint support
is the next implementation boundary; see [ADR 0004](adr/0004-core-audio-endpoint-boundary.md).
An isolated SHA-256-verified llvm-mingw compiler now builds the optional x64 COM
probe (`make native-probe`) without system packages. The real Wine run returned
seven readable endpoints with scalar minimum/maximum 1.0 and zero setters called.
This validates the development ABI path, not a working control shim.

## Delivered scope

Installed: same-user capability daemon, diagnostic CLI, reversible desktop
`streamdeck://` ingress, explicit native launch providers and a reusable PipeWire
application-audio backend. Marketplace OAuth passed a real flow. The unchanged
**Volume Controller 2.0.5.201** now connects to its versioned Audio Router adapter,
lists native/Flatpak apps and controls a real native stream from the MK.2 dynamic
Auto profile. After the fixture test, the user separately authorized normal
control of other applications; that configuration is active. No automated volume
changes were made to those apps. System output control now has a separate opt-in gate, enabled at user request;
see the follow-up evidence below.

Acceptance is bounded: CLI volume/mute/restore and physical 100% → 95% passed on
the isolated native fixture. Hardware mute, manual actions, dials and other device
models remain untested. New bridge-native GUI actions and Wayland input remain
separate roadmap gates. Full Windows Core Audio compatibility is not claimed.

## Built-in Wine startup and menu integration

The user confirmed the original panel became visible after restarting from the
ordinary menu through DeckBridge. The original fault was a menu entry bypassing
its renderer settings. The accepted process had both required flags and no remote
debugger.

The fixes are now runtime defaults and part of ordinary installation/update:
software rendering on, renderer sandbox off. Fresh config templates include both
settings; older config files without this section inherit them without rewriting
unrelated preferences. Explicit opt-outs remain respected. `make install`
detects the existing Wine app and installs dependencies, runtime and menu handoff
in one flow. The earlier separate mode-selection dialog has been removed.

Hardware-free acceptance executes the generated menu from a fresh ordinary
installation, with no mode flag or config editing, and observes both flags at a
fixture launcher. Tests also cover older config migration, explicit opt-out
preservation, custom entries, reinstall and menu restoration. Current suite:
**106 hardware-free tests**, including native renderer ownership/rollback coverage.
No audio mutation or new OAuth flow is involved.

The prior installer was already applied on the audited workstation; its private
configuration remained byte-identical, including audio preferences. Safe evidence
is private in `guided-menu-install.json`. The unchanged menu integration and
previously accepted native-panel result remain separate from the automated
fixture coverage. No new physical interaction is inferred from test exit status.

The standard `make install` flow was subsequently run without a mode flag or
interaction. It completed menu/runtime integration, kept private configuration
byte-identical and left the audio backend ready with one original plugin client
connected. Installed module hashes match ownership records. Safe evidence is
private in `builtin-startup-install.json`.

## Follow-up: system volume, icons and property inspectors

### Resolved: notification rendering after Windows backup import

The user reported a large blank secondary window and a blank notification popup
after importing an expanded Windows profile backup. The main key-grid interface
still renders. The secondary Stream Deck window was captured as a white,
frameless surface. Wine repeatedly reports DirectComposition RGBA-to-BGRA surface
conversion failures. Earlier QtWebEngine child crashes were also observed.

Three process-local trials did not fix the reported windows: Qt Quick software
backend, Qt's legacy D3D swapchain, and disabling Chromium DirectComposition.
The ineffective flags and temporary logging rules were removed from the launch
helper; these trials were not published as working compatibility.

Inspection of the original application's startup code identified its own
QSettings boolean `platform_render_surface_enabled`, defaulting to true. Its
enabled branch sets QWidget RHI/Direct3D and the disabled branch selects the
software graphics API. The setting was absent in the existing application key.
After a verified private registry/application-settings backup, a scoped
`REG_DWORD 0` was written under
`HKCU\Software\Elgato Systems GmbH\StreamDeck` and read back through Wine.
After restarting, the user confirmed the result was correct and identified the
large extra window as **Virtual Stream Deck**. It is an application feature, not
an unwanted process/window to suppress. Virtual Deck actions remain untested.
The original application now reports `RasterSurface`; the new Wine log contains
no DirectComposition errors. Native-window acceptance is recorded separately
from the earlier failed flag trials.

Normal installation/update now manages this single preference for the audited
application version/hash, under `compat/sdeck/webview/native_renderer.py`.
Bounded verified registry backups precede Wine access; a journal retains the
original typed value or absence before writing. Deactivation or installation
with `software_rendering = false` restores that original state if still owned.
User changes are preserved, and unrecognized application builds are not modified.
Vendor binaries, profiles and plugins remain unchanged.

The standard `make install` flow passed on the audited workstation with this
manager included. Private configuration, original launcher, vendor executable
and profile JSON hashes stayed unchanged; managed runtime hashes match and the
bridge service is active. The original absent value from the accepted trial is
retained in installation ownership for eventual rollback.

The separate missing-plugin dialog names SimHub Input Trigger from the imported
profile; its content renders normally and has not been removed or patched.

The user confirmed normal per-app control, and requested system control, native
icons with a display preference, event-sound filtering and missing inspector UI.
The previously deliberate global-write restriction is superseded by a separate
`audio.allow_system_write` gate (default false, enabled here for user-driven use).
The new setter selects the current named default sink, validates its server/
serial/index/default identity before the write, preserves channel balance and
never changes routing. No automatic global-volume test was performed.

Native icons are resolved through installed XDG desktop metadata and GTK/GdkPixbuf
in a bounded system-Python worker. Fluxer, Spotify and Helium produced valid
96×96 PNGs (3861/4021/4889 bytes); the actual original client subsequently received
two icons. `display = "icons"` uses the original client's icon plus label;
`display = "text"` uses its text fallback. `deckbridge volume-controller display
icons|text` edits only the private host preference, retains a backup and restarts
the bridge. No vendor assets or application profiles are patched.

`hide_event_streams = true` filters event/notification-role streams (including
libcanberra) from this plugin's view while leaving host discovery intact. The
new contract tests cover event churn, native PNG responses, text selection,
system action scope/races and the original client's post-enumeration System
rekey/synchronization boundary. That slice passed 72 tests; the current total with launch/render coverage is 76.

The inspector boundary is now reproduced by a controlled normal/test/normal
comparison. A verified bounded backup of 19 registry/profile manifests (134380
bytes) preceded diagnosis. With normal sandboxing, browser CDP responded but
renderer/document commands stalled. The user then authorized **one test only**
without the renderer sandbox, scoped to the original process environment.
The unchanged original inspector rendered: its panel/slider were visible, range
1–25, displayed value 13. This did not change a slider setting. Private evidence:
`webview-oneoff-result.json` and `original-volume-inspector.png`.

The user quit the test and the normal original launcher returned. The test/debug
variables are absent and the debug listener is closed; the user confirmed the
controls are blank again. An initial ad-hoc restart observer aborted on a
transient matching-process change and did not restart the app. The corrected
cleanup tracked the exact main PID, waited for its helpers and verified the
normal returned process. No test mode remains active.

An optional launch route is installed in `compat/sdeck/webview/`:
`deckbridge streamdeck` delegates to the original audited launcher. At that milestone, repository
defaults retained sandboxing and automatic GPU selection. The user separately
approved daily use with `renderer_sandbox = false` for this route. A subsequent
native-window screenshot still showed the correct main Auto action selected
with a blank inspector, despite healthy renderers. The earlier CDP screenshot
proved HTML rendering only; it was not sufficient native-window acceptance.

A process-local Chromium `--disable-gpu` comparison then made the actual panel
visible, confirmed by the user. The independent `software_rendering = true`
preference now preserves that result for future `deckbridge streamdeck` starts.
The current app already runs with these two settings and no remote debugger.
No additional restart is needed. Private evidence:
`webview-composition-smoke.json`; native window images remain private.
No existing launcher/desktop, registry, vendor asset or global environment was
edited. Read [the scope](compat/sdeck/webview.md) and
[ADR 0003](adr/0003-opt-in-webview-launch.md). Current suite: **76 hardware-free
tests pass**. The final synthetic encoded/Unicode callback regression also
reached the original instance; pinned vendor hashes still match.

The user confirmed System control, native icons and no libcanberra flicker.
The observed default level changed from about 43% to 48% during that user-driven
window; do not infer one exact button/direction from the net change. Evidence:
`system-icons-event-filter-smoke.json`. No automatic global write was issued.
The main Auto/Manual inspector panel is now accepted as visible. The effect of
changing the Step Size and every per-action/manual/dial variation remains its
own behavioral acceptance gate, rather than being inferred from panel visibility.

Historical evidence below describes the preceding accepted milestone; global
writes/icon availability have changed as detailed above.

## Deferred volume-feedback sound

The optional `canberra-gtk-play` feedback experiment was stopped at the user's
request. Helper completion did not establish audibility; the user reported no
sound. The experimental code, tests, live preference and installed module were
removed, restoring the previously verified runtime. Existing volume control,
icons, event-stream filtering and accepted WebEngine preferences are preserved.
Do not resume this experiment without a new user request.

## Audited baseline

| Item | Observed state |
| --- | --- |
| Selected checkout | Empty Git repository on `master`, no commits/remotes, no user files or applicable existing AGENTS |
| Previous project | `../streamdeck-linux`, Bash installer plus Python helpers and udev fallback; all files untracked, no commits/remotes; preserved |
| Installed launcher | `$HOME/.local/bin/streamdeck-wine` → `$HOME/.local/share/streamdeck-wine/tools/streamdeck-wine.sh launch` |
| Exact prefix | `$HOME/.local/share/streamdeck-wine/prefix`, installer-owned x64, Windows 11 |
| Application | Official Stream Deck `7.6.1.23033`, Qt `6.11.1`; original EXE unmodified by this work |
| Host | Fedora 44 KDE, kernel `7.2.15-200.fc44.x86_64`, Plasma/KWin `6.7.5`, Wayland session |
| Wine | Fedora `11.20-1.fc44` Staging, x86_64/i686; existing XWayland path retained |
| Audio | PipeWire `1.6.10`, WirePlumber `0.5.18`; `pw-cli info 0` reached the real server without mutation |
| Portals | xdg-desktop-portal `1.22.1`, KDE backend `6.7.5`; running user services |
| Device | MK.2 `0fd9:0080`, firmware `1.02.004`, `usbhid`, currently `/dev/hidraw0`; user rw ACL present |
| Build tools | Python `3.14.8`, GCC `16.2.1`, make, venv/ensurepip available; Rust/Cargo/MinGW absent |
| Other libraries | Python gi/dbus and libei `1.6.0` available; libei/PipeWire/Python devel packages absent |
| GitHub | `gh auth status` succeeded; no configured remote, so repository issues/PR context unavailable; nothing published |

At first inspection Stream Deck was not running. Started through the unchanged
launcher at 22:23:46; its own log reported version 7.6.1.23033 and MK.2 connection
at 22:23:50. The renamed `CrBrowserMain` main process was matched by executable
argv **and** `WINEPREFIX`; initial main PID 49044.

The old installed installer differs from its sibling source in uninstall backup
handling; neither copy was overwritten. The original prefix's Liberation Sans
font fix and disabled `winemenubuilder` remain. The previous installer documents
an already-used MSI Firewall metadata workaround; it was not rerun or extended.

Before starting Wine, checked 244 GiB available and copied/verified 70 selected
registry/settings/profile/resource files, 5,070,634 bytes. Private backup:
`$XDG_STATE_HOME/deckbridge/backups/baseline-20261107-222346`, with SHA256 manifest;
the pointer is `$XDG_STATE_HOME/deckbridge/baseline-backup-path`.
Plugins, binaries, logs, Sentry and browser caches were excluded. A separate
private snapshot covers the old host launcher/desktop/installed installer.

## Evidence

| Check | Result and limit |
| --- | --- |
| `make check` | 76 tests pass, Ruff format/lint and Python byte compilation pass; no physical device required |
| IPC | Real AF_UNIX request/response, reconnect, malformed/oversized/partial frames, frame deadline, private path/lock/symlink protections |
| Helper deadline | A real hung Python child is killed and reaped; no indefinite launcher wait |
| Installer tests | Temporary filesystem: dry-run unchanged, repeated install/deactivate, prior MIME restoration, unrelated/user-modified files preserved |
| Actual installation/update | Applied repeatedly, unit/desktop validated, active `systemd --user` service, no failure restart observed; socket dir 0700/socket 0600 |
| Initial URI fault | No Linux handler (`xdg-mime` empty, `gio mime` no handler), despite correct prefix registry command `StreamDeck.exe "%1"` |
| KDE transport fault | `%u` decoded spaces and UTF-8; isolated synthetic custom-scheme probe reproduced it, then was completely removed |
| Actual deep-link | `tools/smoke.py deep-link ...` passed: fresh Elgato `openFile` receipt in the same running instance, `%26/%2F/%25/%2B`, query, fragment and `zażółć` observed |
| Real OAuth | Passed after portal repair: login began 23:11:15, real `marketplace/auth` with code/state arrived 23:11:28, `onLinkingSucceeded` at 23:11:29, Marketplace continued installation; user supplied successful plugin-installation screenshot |
| Portal/authentication consumer | Actual OpenURI portal delivered synthetic `marketplace/auth?code=...&state=...` into Elgato's OAuth handler, which rejected the synthetic state as expected; same original instance, no legacy launcher invocation |
| Native launch | Actual `/usr/bin/python3.14` ELF execution receipt through CLI and `wine start /unix ... deckbridge launch`; same Stream Deck instance remained |
| Native GUI/URL | New bridge-backed physical GUI action and browser launch untested; mappings restored to empty after headless fixture |
| HID | `tools/smoke.py inspect-hardware`: USB identity ioctl passed; rw ACL confirmed; zero input/output reports read/written |
| Physical buttons/display | User observed dynamic Volume Controller Auto profile/test column and pressed Volume Down; measured native fixture changed 100% → 95.00%; other actions remain untested |
| Profile regression | All 64 baseline files remain present; after interactive profile use 62 are SHA256-identical and two JSON manifests differ at `Pages.Current` / `Controllers`. No bridge-side profile edits or restoration; backups retained. Earlier pre-audio rollback check had all 64 identical |
| Wine fixes | Existing static audit passed RPM SHA256 checks and required implementation clues for user32, dnsapi, winebus, hidclass |
| Real-host deactivation | Actual stop/remove/restore/reinstall passed including portal-choice restoration after OAuth completion: previous handler/counters and opaque portal data restored, MIME restored, application PID/profiles/private config preserved; bridge reactivated and runtime matches checkout |

Local safe test evidence is under `$XDG_STATE_HOME/deckbridge/diagnostics`;
`native-smoke.json` records observed native executable identity;
`oauth-success.json` records timestamps and success booleans;
`portal-rollback-smoke.json` records actual scoped restoration/reactivation.
Wine static audit disassembly is local there too. No logs, identifiers or callback
data are committed.

## Volume Controller and audio evidence

| Check | Observed result |
| --- | --- |
| Version/API audit | Exact SDK metadata: `com.elgato.volume-controller` 2.0.5.201; readable JS uses Audio Router JSON-RPC at loopback port 1844. Device NAPI addon enumerated Wine devices. No vendor files modified or protected manifest decoded |
| Native discovery | Real PipeWire 1.6.10 graph: Helium (multiple streams), Flatpak Fluxer Canary (namespaced PID) and temporary native test app; stable server-cookie/serial IDs and application grouping |
| Original client | Exact-prefix Windows Node process authenticated and connected; enumerated apps and responded to real add/remove notifications; currently connected after final deployment |
| Authorized CLI write | On DeckBridge Test only: 25% observed, mute observed, original volume/mute restored; immediate CLI window preserved other streams, sinks and default devices |
| Physical integration | User confirmed dynamic test column/up/down. Initial scalar-unit bug was corrected and regression-tested. Fresh single Volume Down changed 1.0 to 0.9499969482421875, within one Pulse unit of 95% |
| Isolation/cleanup | Unlinked pacat timed out, correctly explaining the disappearing column. Replaced with zero samples into an owned low-priority null sink. Fixture process, descriptor and module removed after acceptance |
| Security | Real unrelated native WebSocket client rejected HTTP 403; temporary transport tests also cover browser Origin rejection, disabled writes and backend-failure disconnect |
| Default suite | 76 tests: model/channel balance, stale IDs/server epoch, write allowlists, scalar contract/events, transport/process attribution, recursive install/obsolete-file preservation, bounded oversized replies and prior regressions |
| Regression | Synthetic encoded/Unicode deep-link reached the same original instance after module reorganization; pinned vendor hashes still match; original app was not restarted for audio integration |
| Normal use | User explicitly approved broadening fixture-only writes to other application streams. Live `[audio]` enabled/write true, empty allowed_apps; private pre-change config backup retained |

The physical evidence's longer comparison window also observed a default sink
volume change from 64% to 69%; the source was not attributed. Do not claim global
volume stayed constant across the entire interactive session. The immediate CLI
test did preserve sink state. At that milestone the adapter had no global mutation
path; the later opt-in System setter is documented above. No attempt was made to
restore desktop changes. A later external link to the test
sink monitor made the strict fixture-isolation check stop another test before
mutation. The helper was corrected to compare sink state around each exercise,
rather than treating the fixture's entire lifetime as an exclusive test window.
Its old running instance needed an explicitly ownership-checked module cleanup;
the cleanup helper now handles pactl module JSON without assuming an index field.

Local evidence is private under `$XDG_STATE_HOME/deckbridge/diagnostics`, including
`audio-write-smoke.json` and `volume-controller-hardware-smoke.json`. These contain
observations/booleans, not exported vendor logs or OAuth payloads. A failed later
smoke attempt does not overwrite the earlier successful evidence. Code layout
and exact contract/limits are in [the plugin notes](compat/plugins/volume-controller.md)
and [ADR 0002](adr/0002-volume-controller-service-adapter.md).

## Plugin inventory

- `com.elgato.tutorial`, `1.0.4.3`, HTML entrypoint `app.html`: **untested** functionally.
- Stream Deck Icon Library `2.2.0.175`: an asset bundle, not executable-plugin acceptance.
- `com.elgato.volume-controller`, `2.0.5.201`: **plugin-adapter**, automatic MK.2
  discovery and fixture volume control accepted; other boundaries listed above.

A generic manifest scanner is still absent. The installed Volume Controller
manifest is not plain JSON, and only observed public runtime metadata/readable
client behavior was used. The version/hash contract is deliberately narrow.

## Current deployment and next smallest step

Runtime is installed separately from the checkout and matches its Python/JSON
modules. The installer now copies nested modules/contracts, includes the pinned
portable WebSocket dependency and preflights modified obsolete files before any
managed write. New optional audio configuration is backward-compatible with v1.

Folder ownership:

- `deckbridge/compat/sdeck/oauth/`: original callback/portal/forwarding logic.
- `deckbridge/compat/plugins/volume_controller/`: observed plugin contract and adapter.
- `deckbridge/backends/audio/`: reusable Linux model and PipeWire/Pulse control.
- `tools/audio_smoke.py`, `tests/test_audio.py`, `tests/test_volume_*.py`: explicit
  host fixture and hardware-free contract/transport regression coverage.

At the local acceptance snapshot, one exact-prefix original instance was active,
with the original Volume Controller Node client connected. Do not infer physical
Linux OK/native-GUI acceptance from the Volume Controller test. OAuth was not
repeated; its previous acceptance and a fresh synthetic transport regression are
separate evidence. For future OAuth regressions, collect only fixed-code/boolean
observations; the application's own private logs can contain real callback data.

The inspector panel is visible with the approved scoped launch and software
rendering preferences. Normal
app/System/icon/event-filter behavior was confirmed by the user; physical mute
and manual-detection acceptance remain separate. No additional automatic real-app mutation is
authorized by the fixture test. Native-only PipeWire stream control, generic Core Audio and Wayland input are
not implemented. Native named icons are now available as described above. Host IPC snapshots over
16 KiB fail explicitly; there is no pagination. External Pulse control has a
small non-atomic identity-check/use window; there are no side-effect retries.

The previously observed inotify instance exhaustion was not repaired with global
sysctl changes. Synthetic receipt tests use bounded 100 ms log sampling. No root,
new DLL overrides, global Wine/KDE/security changes or external CI were added.

The source project is named **SDeckLinux**. The runtime package, commands,
configuration paths and service retain the name **DeckBridge** to preserve the
working installation. The README links to the dedicated compatibility page,
which separates application, basic device-function and plugin status. Each table
starts with a dots-only Status column explained by a shared legend. Source
publication excludes the Wine prefix, vendor
software, private state and test captures. No GitHub Actions or external CI is
configured. Command-local verified public noreply Git identity is used; no global
Git configuration is changed.

Resume commands:

```bash
make check
deckbridge diagnose
deckbridge audio list
```

After source changes, apply the explicit installer outside an active OAuth flow.
Audio safety/disable options and opt-in test commands are in TESTING.md. Do not
mark all roadmap stages complete based on this plugin slice.
