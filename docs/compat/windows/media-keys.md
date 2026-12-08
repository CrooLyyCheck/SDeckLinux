# System plugin media and volume keys (experimental)

Stream Deck's built-in **Multimedia** actions (Play/Pause, Previous, Next, Stop,
Mute, Volume Down, Volume Up) call Windows `SendInput` with `VK_MEDIA_*` and
`VK_VOLUME_*` keys. Under Wine those events stay inside the Wine session. Native
players and the native audio server never see them. The optional media-key
bridge observes exactly these injected key presses inside the owned prefix and
maps them onto native Linux backends. It is disabled by default.

## Implemented slice

| Windows key | Command | Native effect |
| --- | --- | --- |
| `VK_MEDIA_PLAY_PAUSE` | `play-pause` | MPRIS `PlayPause` on one player (needs `CanPause` or `CanPlay`) |
| `VK_MEDIA_NEXT_TRACK` | `next` | MPRIS `Next` (needs `CanGoNext`) |
| `VK_MEDIA_PREV_TRACK` | `previous` | MPRIS `Previous` (needs `CanGoPrevious`) |
| `VK_MEDIA_STOP` | `stop` | MPRIS `Stop` |
| `VK_VOLUME_MUTE` | `volume-mute` | Toggle mute of the native default output |
| `VK_VOLUME_DOWN` | `volume-down` | Default output −2 points, unmute |
| `VK_VOLUME_UP` | `volume-up` | Default output +2 points (capped at 100%, never lowers an over-amplified device), unmute |

- **Player selection.** Exactly one MPRIS player receives a transport command:
  Playing before Paused before Stopped, ties broken by bus name. A player is
  skipped when it does not allow the command. At most 16 players are inspected,
  replies are bounded and track metadata is never read into the bridge or logged.
- **Volume semantics.** These follow Windows: two points per press, the device's
  channel balance is kept, and a volume change unmutes. The keys act on the
  current native default output, never on a monitor source. Writes go through
  the native device backend. Its `[audio] allow_output_write` gate, identity
  revalidation and verified readback apply, and the write fails if the endpoint
  stops being the default.
- **Unavailable paths fail explicitly.** Examples: no session bus, no player,
  audio backend disabled. The helper receives a fixed error code; nothing is
  retried, queued for later or replayed.

## Components and boundaries

`deckbridge-media-keys.exe` is a small PE helper (C, built with the pinned
portable MinGW toolchain). It installs a `WH_KEYBOARD_LL` hook inside the owned
prefix. It reacts only to key-down events flagged `LLKHF_INJECTED` with one of
the seven virtual keys above. It never swallows or alters an event. Each press
becomes one fixed 8-byte frame (`DBM1`, command number) sent from a worker
thread to `127.0.0.1:1846`, with 3-second socket timeouts. A closed connection is
detected before sending, so a reconnect never duplicates a press. A failed press
is dropped rather than replayed.

The daemon side (`deckbridge.compat.windows.media_keys`) accepts at most four
connections and 10 commands per second. It serves only a peer that passes the
shared Wine peer check (`deckbridge.compat.windows.peers`): same UID, exact
`WINEPREFIX`, kernel socket ownership and a mapping of the exact hash-verified
helper file. Frames carry numbers only; there is no text, path or shell
argument. MPRIS calls use `/usr/bin/busctl --user` with a 2-second timeout.

The helper is started by `deckbridge streamdeck` (the menu launch path) after the
Core Audio registration check, detached from the launcher. A single-instance
mutex prevents duplicates. The helper waits up to 180 seconds for
`StreamDeck.exe`, then exits together with it. A direct `streamdeck-wine` start
does not run the helper.

The hook sees injected media keys from **any** process in the same prefix, not
only Stream Deck. The prefix is owned by this installation and normally runs
only Stream Deck. Physical keyboard media keys are handled by the desktop as
before; they are not injected and are ignored by the helper.

## Configuration

```toml
[compat.windows.media_keys]
enabled = true
```

Run `make install` after changing the value, then fully Quit/reopen Stream Deck
from the menu entry. Enabling builds and installs the hash-tracked helper. Disabling
and reinstalling removes the unchanged helper. Transport keys need only a user
D-Bus session. Volume keys also need the native audio backend and
`[audio] allow_output_write = true`; without the backend they fail with
`audio_disabled`.

`deckbridge diagnose` reports `media_keys` with `listening`, the last fixed error
and counters (`commands`, `failed`, `rejected`, `rate_limited`). Player names,
track metadata and endpoint IDs are not included.

## Verification

Hardware-free tests (`make check`) cover MPRIS listing/selection/capabilities
with a fake `busctl`, oversized replies, the frame and reply wire format, rate
limiting, rejection of a real unrelated local process through `/proc`, helper
lifecycle, configuration parsing, volume semantics (step, cap, unmute, mute
toggle, default revalidation) and dispatcher errors. They do not start Wine or
touch audio.

On the CachyOS baseline (2026-12-09) the user pressed the original Multimedia
keys. Play/Pause, Previous, Next, Mute, Volume Down and Volume Up all worked.
`deckbridge diagnose` then showed 18 commands, 0 failed, 0 rejected. Stop is
implemented but was not pressed. Multi-player preference beyond the selection
rule, Multi Actions and other plugins sending media keys remain untested.

An earlier probe confirmed the mechanism: Wine delivers `SendInput` media keys
to a low-level hook in a separate process of the same prefix, with
`LLKHF_INJECTED` set. See [ADR 0006](../../adr/0006-media-key-bridge.md).
