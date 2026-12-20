# ATK Control guides

[Project overview and screenshots](../README.md) · [Find your mouse](devices.csv) · [Download a release](https://github.com/NasirA1991/atk-control/releases/latest)

## Set up your mouse

| I want to… | Open |
| --- | --- |
| Check my exact mouse or receiver | [Compatibility and model differences](HARDWARE.md) |
| Choose a package or update an existing install | [Installation](INSTALLATION.md) |
| Get started with DPI, profiles or the tray | [First steps](../README.md#getting-started) and [full gallery](SCREENSHOTS.md) |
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
| [Hardware capabilities](CAPABILITIES.md) | Feature access, firmware checks and catalog generation |
| [Web driver comparison](audit/hub.md) | Feature gates, protocol findings and offline tools |
| [Identity inventory](audit/catalog.md) | Look up HUB models by protocol, CID/MID or USB ID |
| [Technical review](audit/technical-review.md) | Reproductions, hardware checks and recommendations |
| [HUB follow-up review](audit/hub-followup-review.md) | Readback verification, capability conflicts and release readiness |
| [0.10.0 technical review](audit/technical-review-0.10.md) | Capability audit, HUB 3.2.37 evidence, defects and roadmap |
| [Hardware-safety review](audit/hardware-safety-review-0.10.md) | Independent review of the 0.10 safety follow-up and remaining blockers |
| [Receiver safety follow-up](audit/receiver-review-0.10.md) | Simulated pairing changes during edits, saves and live reads |
| [Tray picker review](audit/tray-picker-review-0.10.md) | Feature review, chooser redesign, icon comparison and validation |
| [0.10 release-readiness review](audit/release-readiness-0.10.md) | Independent receiver, HID-traffic, UI and release-gate review |
| [Confirmed-edits review](audit/confirmed-edits-review-0.10.md) | Independent review of post-write confirmation and stale-session handling |
| [Protocol reference](PROTOCOL.md) | Identify transports, decode registers and review owner observations |
| [Security](../SECURITY.md) | Understand device access and report privacy |
| [Release checklist](RELEASING.md) | Prepare a version, publish packages and verify the result |
| [Changelog](../CHANGELOG.md) | Check which release introduced a change |
