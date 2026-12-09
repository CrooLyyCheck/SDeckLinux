# SDeckLinux

A Linux compatibility layer for Elgato Stream Deck software and plugins.

The project connects application and plugin interfaces to native Linux services,
with Wine providing the Windows execution environment.

[Usage and configuration](docs/USAGE.md) · [Architecture](docs/ARCHITECTURE.md) ·
[Roadmap](docs/ROADMAP.md) · [Testing](docs/TESTING.md)

## Installation

For Fedora and Arch-based systems such as CachyOS, with KDE Plasma.

1. Download `SDeckLinux-<version>-x86_64.AppImage` from the
   [latest release](https://github.com/CrooLyyCheck/SDeckLinux/releases/latest).
2. Make it executable (file Properties → Permissions, or `chmod +x`) and open it.
   It uses the system Python 3.11 or newer (`python3` on Fedora, `python` on
   Arch) and brings everything else with it.

The launcher shows what is missing and asks before every change. It installs
missing system packages through your desktop's password window and downloads
the official Stream Deck from Elgato. It shows Elgato's license agreement and
installs the app only after you accept it, then installs DeckBridge. Afterwards
it opens and quits Stream Deck, installs newer Stream Deck versions with a
snapshot to return to, and switches the translation layer per plugin, with an
advanced view for every single setting. See the [launcher guide](docs/USAGE.md#launcher).

The release archive `SDeckLinux-<version>.tar.gz` also contains the
[installation wizard](docs/USAGE.md#installation-wizard) (`install-wizard.desktop`
or `./install-wizard.sh`) with the same steps in plain dialogs.

After installation, open **Stream Deck (Wine)** from your application menu.

The built-in Wine mode uses software rendering with the WebEngine renderer
sandbox disabled. Explicit preferences can override these defaults; see the
[startup mode details](docs/compat/sdeck/webview.md).

Installation from a terminal, without the wizard (the bundled
[Wine installer](installer/README.md), then `make install`), and all options are
described in [requirements and setup details](docs/USAGE.md).

## Architecture

Compatibility modules implement the interface expected by the application or
plugin. Reusable Linux backends provide host functionality independently of
those interfaces. Each integration has an explicit scope and can be disabled.

```text
installer/                       # Official Stream Deck in an isolated Wine prefix
deckbridge/compat/sdeck/          # Stream Deck application interfaces
  oauth/                        # URL and authorization handoff
  webview/                      # Browser startup and native surface rendering
deckbridge/compat/windows/       # Shared Wine fonts, experimental Core Audio and media keys
deckbridge/compat/plugins/       # Versioned plugin interfaces
  volume_controller/            # Audio Router service contract
deckbridge/backends/             # Reusable Linux implementations
  audio/                        # PipeWire / PipeWire-Pulse
  desktop/                      # Desktop metadata and icons
  media/                        # MPRIS media players
```

The [architecture document](docs/ARCHITECTURE.md) defines the layer boundaries,
dependency direction and approach to adding compatibility.

## Compatibility

[**View compatibility tables →**](docs/COMPATIBILITY.md)

See Application, basic Stream Deck functions and plugins progress here.

## Development

Python >= 3.11. Development tools and the optional WebSocket dependency are hash
pinned and installed into isolated environments.

```bash
git clone https://github.com/CrooLyyCheck/SDeckLinux.git
cd SDeckLinux
make setup
make check
```

`make check` runs formatting, lint, byte compilation and hardware-free tests.
Host, hardware and audio mutation tests are [separate and opt-in](docs/TESTING.md).
`make launcher` starts the launcher from the checkout with the system PySide6;
`make appimage` [builds the AppImage](docs/USAGE.md#building-the-appimage).

## Contributing

Contributions are welcome, including vibe coding and other AI-assisted workflows.
Please use sufficiently capable models such as **GPT 6.1 Sol**, **Claude Sonnet
5.5**, **Kimi K3.1 Pro**, or models of comparable or greater capability.

Review generated code, follow the [repository rules](AGENTS.md) and
[architecture](docs/ARCHITECTURE.md), and run `make check` before submitting changes.

## Project scope

The bundled installer downloads the official Stream Deck application from
Elgato's own server and installs it under Wine; see
[requirements and installation](docs/USAGE.md#requirements-and-scope).

The runtime package, commands, configuration paths and user service are named
**DeckBridge** (`deckbridge`).

SDeckLinux is an independent community project, unaffiliated with Elgato.
Vendor applications, plugins and binaries are not distributed here.

## License

[MIT](LICENSE). The license covers this project only, not Elgato's software,
which stays under Elgato's own license agreement.
