# ATK Control guides

[Project overview and screenshots](../README.md) · [Find your mouse](devices.csv) · [Download a release](https://github.com/NasirA1991/atk-control/releases/latest)

## Set up your mouse

| I want to… | Open |
| --- | --- |
| Check my exact mouse or receiver | [Compatibility and model differences](HARDWARE.md) |
| Choose a package or update an existing install | [Installation](INSTALLATION.md) |
| Get started with DPI, profiles or the tray | [First steps](../README.md#getting-started) and [full gallery](SCREENSHOTS.md) |
| Name profiles locally, build a game library and manage sessions | [Game Profiles](GAME_PROFILES.md) |
| See what I can adjust | [Features and limits](HARDWARE.md#features) |
| Use a keybinding or status bar | [Command line and scripts](CLI.md) |

## Solve a problem

- [My mouse is missing](TROUBLESHOOTING.md#the-mouse-is-not-detected) · [Permission denied](TROUBLESHOOTING.md#permission-denied) · [Device busy](TROUBLESHOOTING.md#another-process-owns-the-mouse)
- [Settings are locked](TROUBLESHOOTING.md#writes-are-rejected) · [Changes disappear](TROUBLESHOOTING.md#settings-do-not-persist) · [No tray icon](TROUBLESHOOTING.md#the-tray-icon-is-missing)
- [Request support for a mouse](DEVICE_REPORTS.md) · [Report a bug](TROUBLESHOOTING.md#reporting-a-bug) · [Report a vulnerability privately](../SECURITY.md)

## Work on ATK Control

| Guide | Use it for |
| --- | --- |
| [Contributing](../CONTRIBUTING.md) | Run from source, test a change and prepare a pull request |
| [Hardware testing](TESTING.md) | Collect evidence and verify a model without losing existing settings |
| [Game Profiles reference](GAME_PROFILES_REFERENCE.md) | Check launcher support, mouse identity, local storage and recovery |
| [Game Profiles manual test plan](GAME_PROFILES_TESTING.md) | Run local, Flatpak and, with owner approval, controlled switch and recovery checks |
| [Hardware capabilities](CAPABILITIES.md) | Feature access, firmware checks and catalog generation |
| [Feature parity](FEATURE_PARITY.md) | Compare HUB features and local support before proposing a change |
| [Engineering review archive](audit/README.md) | Technical reviews, HUB research, safety evidence and historical decisions |
| [Protocol reference](PROTOCOL.md) | Identify transports, decode registers and review owner observations |
| [Security](../SECURITY.md) | Understand device access and report privacy |
| [Release checklist](RELEASING.md) | Prepare a version, publish packages and verify the result |
| [Changelog](../CHANGELOG.md) | Check which release introduced a change |
