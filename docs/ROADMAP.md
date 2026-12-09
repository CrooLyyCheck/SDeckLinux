# Roadmap

| Stage | Status | Acceptance gate |
| --- | --- | --- |
| 0 — audit/baseline | Completed with stated hardware limitations | Real prefix/launcher, host/toolchain versions, HID access, observed application startup, private backup and regression inventory |
| 1 — minimal architecture | Implemented for first slice | Private versioned IPC, discovery/actions/diagnostics, no generic shell, explicit unsupported event support, reversible user installation |
| 2 — deep-links/native launch | OAuth passed; native process and rollback proven; physical GUI action pending | Original hardware action launches a selected native GUI app; hardware regression observed |
| 3 — Wayland hotkey/text | Not implemented | Approved harmless KDE window: Ctrl+A/C/V, Polish Unicode, Wine regression, permission revocation, no stuck modifiers |
| 4 — PipeWire/Volume Controller | Backend and pinned adapter installed; native discovery, CLI and physical fixture volume accepted; normal app control enabled by user | Real per-stream CLI read/write/mute/events; original unmodified Volume Controller lists/controls Fedora apps, or exact missing boundary documented |
| 5 — plugin compatibility | Audit only | Manifest scanner, UUID/version evidence registry, observed dependencies, per-version functional tests |
| 6 — System media/volume keys | Implemented (opt-in); user-accepted on CachyOS except Stop | Original Multimedia keys control one MPRIS player and the native default output; no generic input injection, no vendor patch |

Marketplace OAuth acceptance passed on 2026-11-07 at 23:11 Europe/Warsaw and
continued into the original Volume Controller installation. The user's next
priority was Volume Controller. Its independently verified PipeWire backend and
observed Audio Router adapter now work with the unchanged original client.

The MK.2 dynamic Auto profile showed a native test stream, and a corrected physical
button test measured 100% → 95%. CLI 25%/mute/restore passed on that stream only.
The user then authorized normal control of other native apps. Remaining stage 4
gates include physical mute/manual actions and broader real-app acceptance; direct
PipeWire-only streams remain read-only. See the versioned plugin notes for limits.

Stage 2 native-GUI/hardware regression and stage 3 Wayland input remain separate.
Stage 4 now includes a shared Core Audio endpoint slice: native device policy and
scalar/mute operations plus a compiled COM read path are implemented and tested
as described in [STATUS](STATUS.md). The approved original-addon output fixture
write test passed, as did registered activation, factory rollback and native
callback recovery after daemon restart. The user confirmed output control for
both a named endpoint and Default, and faster response after optimization and
app restart. Remaining gates are input hardware and physical mute/dials; exact
physical-key latency is unmeasured. Stock Wine endpoint
enumeration alone does not establish volume support.
Future capabilities should follow observed consumers, without speculative shims
or a replacement app/plugin UI. No broad Core Audio compatibility is implied.

Audio Switcher's Output → Default boundary is implemented behind independent
policy/routing gates. Wine reads and memory-only switch/notification/restore pass.
The original Set Audio Device key now has user-confirmed Output / Default routing
to Virtuoso Wireless, corroborated by native readback. Reverse switching,
independent key state and Toggle acceptance remain pending.
See [ADR 0005](adr/0005-default-output-policy.md).

On 2026-12-08 the installation moved from Fedora 44 to CachyOS. The Wine
package change made the prefix run `wineboot --update`, which restored Wine's
stock COM registration and silently disabled Output Device Control. The
registration was repaired, and the launcher now checks it before every start
(see [Core Audio](compat/windows/core-audio.md#wine-updates)). The same session
added stage 6: the System plugin's Multimedia keys reach native players and the
default output through the [media-key bridge](compat/windows/media-keys.md)
([ADR 0006](adr/0006-media-key-bridge.md)). Stage 3 (generic Wayland input)
remains unimplemented; stage 6 deliberately avoids it.

On 2026-12-09 a dialog-driven [installation wizard](USAGE.md#installation-wizard)
joined both installers for users without terminal experience. A real fresh
installation through it is the next acceptance step.

The same day added the [launcher](USAGE.md#launcher), shipped as an AppImage: it
installs and updates Stream Deck (verified versions, newer feed versions as beta,
prefix snapshots), switches the translation layer per plugin with an advanced
per-setting view, and replaces Elgato's in-app updater, which fails under Wine.
Its use on the desktop for a real installation is the next acceptance step.
