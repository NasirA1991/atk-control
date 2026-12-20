# ATK Control documentation

The [project README](../README.md) is the place to start for an overview,
supported hardware and quick installation. These guides go into detail.

## For users

| Guide | What it covers |
| --- | --- |
| [Search devices](devices.csv) | Find a supported mouse and its support level |
| [Hardware and features](HARDWARE.md) | Model variants, supported links, features and limitations |
| [Screenshots](SCREENSHOTS.md) | Window, controls and tray gallery |
| [Installation](INSTALLATION.md) | AUR, Flatpak, AppImage, source installs, dependencies and udev |
| [CLI reference](CLI.md) | Every command, JSON output, exit codes and scripting |
| [Troubleshooting](TROUBLESHOOTING.md) | Detection, permissions, tray, persistence and packaging problems |
| [Device support reports](DEVICE_REPORTS.md) | What to send, what is redacted and how to request support |
| [Testing a mouse](TESTING.md) | Read-only verification, reversible write checks and the WSL2 caveat |

## For contributors

| Guide | What it covers |
| --- | --- |
| [Contributing](../CONTRIBUTING.md) | Development setup, tests, linting and pull requests |
| [Releasing](RELEASING.md) | Changelog style, version bump, tagging and release-notes workflow |
| [Hardware capabilities](CAPABILITIES.md) | Feature access, firmware checks and catalog generation |
| [Web driver comparison](audit/hub.md) | Feature gates, protocol findings and offline tools |
| [Identity inventory](audit/catalog.md) | Look up HUB models by protocol, CID/MID or USB ID |
| [Technical review](audit/technical-review.md) | Reproductions, hardware checks and recommendations |
| [HUB follow-up review](audit/hub-followup-review.md) | Readback verification, capability conflicts and release readiness |
| [0.10.0 technical review](audit/technical-review-0.10.md) | Capability audit, HUB 3.2.37 evidence, defects and roadmap |
| [Hardware-safety review](audit/hardware-safety-review-0.10.md) | Independent review of the 0.10 safety follow-up and remaining blockers |
| [Protocol notes](PROTOCOL.md) | v1 and v2 hardware protocol, registers and evidence |
| [Security policy](../SECURITY.md) | Permission scope, local-only design and reporting vulnerabilities |
| [Changelog](../CHANGELOG.md) | Release history and notable fixes |

## Conventions

- Installation commands assume the release matching the files in this
  repository. Use the assets from the [latest release](https://github.com/NasirA1991/atk-control/releases/latest).
- Commands that write settings require the mouse's hidraw permissions; see
  [Installation](INSTALLATION.md#hid-permissions).
- Raw register data is opt-in and should only be shared when a maintainer asks
  for it.
- The application never needs root. See the
  [security section](../README.md#security-and-permissions).
