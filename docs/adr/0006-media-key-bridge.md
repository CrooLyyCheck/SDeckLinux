# ADR 0006: media-key bridge for the System plugin

Status: implemented behind an opt-in gate; Play/Pause, Previous, Next, Mute,
Volume Down and Volume Up accepted by the user on CachyOS, 2026-12-09.

Stream Deck's built-in Multimedia actions synthesize Windows virtual keys with
`SendInput`. Wine delivers them only to Wine windows and hooks. Native MPRIS
players and PipeWire never receive them, so the original keys did nothing on
Linux (observed on CachyOS; the Fedora baseline had no coverage).

Options considered:

1. **Native input injection** (uinput, libei or a portal) would turn Windows key
   events into desktop key presses. This needs new device or portal permissions,
   affects every native application and is the separate, unimplemented stage 3.
   Kernel modules or a changed security setup are not acceptable on the
   `linux-cachyos-eac` kernel.
2. **Patching the System plugin or the application** is excluded: vendor binaries
   are never modified.
3. **Observe injected keys inside the owned prefix (chosen).** A small PE helper
   with a low-level keyboard hook sees exactly the injected `VK_MEDIA_*` and
   `VK_VOLUME_*` key-downs. It forwards a fixed command number to the user
   daemon, which maps it to existing native backends: one MPRIS player through
   `busctl`, and the native default output through the device backend.

The bridge follows the compat → backends direction. `compat.windows.media_keys`
owns the Windows key semantics and transport. `backends.media` is a reusable
MPRIS backend with no Windows knowledge. Volume keys reuse
`backends.audio.devices` with its existing write gate and identity checks instead
of a new path to `@DEFAULT_SINK@`. Prefix peer authorization and installed
artifact hashing moved to shared `compat.windows.peers` and
`compat.windows.artifacts`, used by both Core Audio and this bridge.

The frame carries a number from a closed set. The service is loopback-only,
authenticates the helper process through `/proc`, limits clients and rate, and
never retries or replays a press: a duplicated volume or skip press is worse
than a lost one. The helper never consumes or changes an event. It runs only
for the lifetime of `StreamDeck.exe` started from the DeckBridge launch path.

Consequences: the bridge also forwards injected media keys from other processes
in the same owned prefix. Stop, Multi Actions, other plugins that send media keys
and multi-player preference beyond Playing > Paused > Stopped are not yet
accepted. A direct `streamdeck-wine` start runs without the helper.
