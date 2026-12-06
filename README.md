<p align="center">
  <img src="data/icons/hicolor/scalable/apps/atk-control.svg" width="104" alt="ATK Control icon">
</p>

<h1 align="center">ATK Control</h1>

<p align="center">
  <strong>Native GTK4 control centre for ATK and VXE gaming mice.</strong><br>
  DPI, polling, buttons, lighting and onboard profiles on Linux, with a live
  battery tray and a scriptable CLI.
</p>

<p align="center">
  <a href="https://github.com/NasirA1991/atk-control/actions/workflows/ci.yml"><img src="https://github.com/NasirA1991/atk-control/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/NasirA1991/atk-control/releases/latest"><img src="https://img.shields.io/github/v/release/NasirA1991/atk-control?label=release" alt="Latest release"></a>
  <a href="https://aur.archlinux.org/packages/atk-control"><img src="https://img.shields.io/aur/version/atk-control?label=AUR" alt="AUR"></a>
  <a href="https://aur.archlinux.org/packages/atk-control-git"><img src="https://img.shields.io/aur/version/atk-control-git?label=AUR%20git" alt="AUR git"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/NasirA1991/atk-control" alt="MIT licence"></a>
</p>

ATK Control is an independent, local-first GTK4/libadwaita control centre for ATK and VXE gaming mice. It writes
settings to the mouse through the vendor HID interface instead of a browser profile, with no account, telemetry,
network client or root daemon. It is a native alternative to ATK HUB for everyday settings; ATK HUB remains the
vendor tool for firmware and the features under [Limitations](#limitations).

<p align="center">
  <img src="docs/screenshots/overview.png" width="720" alt="ATK Control overview showing battery, DPI, polling and quick controls">
</p>

## Supported hardware

**Verified** means an owner confirmed it on that exact model; **Experimental** means
writes are enabled and read back but the exact unit is not yet confirmed; **Read-only**
models are recognised but writes are blocked.

### Verified

| Device | Link |
| --- | --- |
| **ATK MAD R+** | 8K dongle |
| **VXE R1 Pro** | 1K, 4K |
| **ATK A9 Ultimate** | USB `373b:11b6`, 8K dongle `373b:11d9` |

### Experimental

| Device | Link | Notes |
| --- | --- | --- |
| **ATK Dragonfly A9 Pro Max 2.0** | USB `373b:1264`, 8K dongle `373b:11dc` | Owner-tested; no rotation or stage count; no Bluetooth configuration |
| **VXE R1 NK (NearLink)** | 1K receiver `373b:1216`, cable `373b:124c` | Wired/1K only; no lighting, stage colours or performance mode |
| **VXE R1 SE+** | 1K receiver | Polling and DPI confirmed; other controls untested |
| **ATK A9 Plus 3.0** | 1K receiver | DPI read-only until sensor identified; no lighting, rotation or performance |
| **ATK F1 V3 Ultimate+** | 8K dongle | DPI read-only until sensor identified; 8 kHz link |
| MAD R, MAD R MAJOR, MAD R MAJOR+, VXE R1, R1 Pro Max, ATK X1 Pro Max, ATK A9 Plus NearLink, VXE R1 Ultra | varies | Same firmware family as a verified model; variant untested |

### Read-only

| Hardware | Notes |
| --- | --- |
| **VXE Dragonfly R2** | Identity only; settings blocked until a raw report arrives |
| 25 additional ATK/VXE models | Model and sensor from the ATK HUB catalogue (selected F1, X1, Z1, U2, A9, VXE R1 SE/R1S+, V3 and X3); writes blocked until a report and a test |
| Other ATK/VXE mice | Identity only; discovery report available |

Receiver ceilings: 1K = 1000 Hz, VXE 4K = 4000 Hz, MAD 8K = 8000 Hz. Polling is capped at the link ceiling; run `atkctl caps` or open the Device page for values.

Missing your model or a broken setting? Send a [device support report](#device-reports).

## Install

```bash
# pipe to bash
curl -fsSL https://raw.githubusercontent.com/NasirA1991/atk-control/main/get.sh | bash

# or download, read and run
curl -fsSL https://raw.githubusercontent.com/NasirA1991/atk-control/main/get.sh -o get.sh && less get.sh && bash get.sh
```

Arch-based: `paru -S atk-control` (or `yay -S atk-control`).

Flatpak, AppImage, the install script and the source tarball are covered in [Installation](docs/INSTALLATION.md).

**Permissions.** AUR and system installs set up the udev rule. Flatpak, AppImage and per-user installs need `sudo ./install.sh --udev-only` once, or the in-app **Fix permissions** button.

## Features

- **DPI and polling.** X/Y DPI stages, the active stage, and a report rate within the receiver and sensor limits.
- **Sensor controls.** Lift-off distance, debounce, sleep timer, Motion Sync, ripple control, straight-line correction and rotation where supported.
- **Sensor modes.** Basic, Competitive and Competitive MAX where the firmware allows them; Competitive MAX 13K is read-only.
- **Buttons.** Remap the five main buttons plus the optional bottom button, or restore defaults.
- **Lighting and profiles.** DPI indicator off/steady/breathing and four onboard profile banks where supported; the experimental A9 writes to its active profile directly.
- **Tray and CLI.** Live battery, charging, quick DPI/profile changes and receiver switching; `atkctl` covers every supported setting without GTK.
- **Native and safe.** GTK4/libadwaita, with the main window created only when opened; writes are verified by read-back and unknown models stay read-only.

## Screenshots

| Overview | Buttons |
| --- | --- |
| <img src="docs/screenshots/overview.png" width="430" alt="ATK Control overview showing battery, DPI, polling and quick controls"> | <img src="docs/screenshots/buttons.png" width="430" alt="Buttons page with button assignments"> |
| **Performance** | **DPI** |
| <img src="docs/screenshots/performance.png" width="430" alt="Performance page with polling and sensor options"> | <img src="docs/screenshots/dpi.png" width="430" alt="DPI page with stages and resolution"> |
| **Lighting** | **Tray styles** |
| <img src="docs/screenshots/lighting.png" width="430" alt="Lighting page with DPI indicator controls"> | <img src="docs/screenshots/tray-styles.png" width="430" alt="Hex gauge, signal bars and reticle tray styles"> |

<sub>Demo data; labels and controls vary by model and firmware. The tray item is hidden when no mouse is connected.</sub>

## Getting started

Start from your application menu, or run `atk-control`. The first supported mouse is selected automatically; use the **Device** page to choose a receiver when more than one is connected, and ATK Control can fail over to another connected mouse when the selected one goes offline.
The window can be closed to the tray; use the tray menu to reopen it, refresh the device or quit. `atk-control --no-tray` runs without a tray host, and `atk-control --tray` starts hidden where the desktop supports it. On GNOME you need a StatusNotifier/AppIndicator extension; see [Troubleshooting](docs/TROUBLESHOOTING.md#the-tray-icon-is-missing).

## CLI

`atkctl` is the headless counterpart for keybinds, status bars and scripts:

```bash
atkctl status                 # model, battery, DPI, polling and sensor state
atkctl battery                # percentage, charging and voltage
atkctl dpi 1600 --stage 2     # set a DPI stage
atkctl polling 1000           # set the report rate
atkctl button 3 middle        # remap a button
atkctl support                # save a sanitized support report
```

Run `atkctl --help` or see the [CLI reference](docs/CLI.md) for every command, JSON output and exit codes. The GUI and CLI share a per-device lock; stop `atkctl watch` before opening the app and do not run two writers against one mouse.

## Limitations

- Support is model-specific; a family name does not mean every variant has been verified on hardware. Polling is capped by the receiver and model; see [Supported hardware](#supported-hardware).
- Experimental models are writable but not verified control-by-control. The `0xFF05` path has no rotation control and no way to add or remove stages; Bluetooth exposes no configuration interface.
- For `0xFF05` mice the lift-off byte is a vendor level, not millimetres: levels 1-3 map to 1 mm / 2 mm / 0.7 mm. The ATK A9 Ultimate's level `6` is outside that map, so the app shows `Lift-off: level 6 (unmapped)` instead of guessing a distance.
- Firmware flashing is not implemented. Use [ATK HUB](https://hub.atk.pro) for firmware updates.
- Macro recording, keyboard-shortcut assignment, config import/export, receiver pairing and factory reset are not implemented. Existing assignments are preserved and shown as unsupported.
- Competitive MAX 13K sensor mode can be read but not selected.

## Security and permissions

ATK Control has no network client, telemetry or account and does not upload settings or reports. Preferences live in `~/.config/atk-control/` with mode `0600`; ATK HUB or the support page opens only when you choose those buttons. It does not require root and should not be run as root.

Writing settings needs read/write access to the mouse's hidraw node. The udev rule grants the active local user access through `uaccess` and matches vendor IDs `373b` and `3554`, so it is broader than one product ID. AUR and system installs include it; Flatpak, AppImage and per-user installs need `sudo ./install.sh --udev-only` once.

Writes are validated and read back. v1 settings use a profile round-trip (roughly 0.4 seconds) and restore the original profile if it fails. Button reset keeps a recovery copy; unknown or read-only models reject writes; the GUI and CLI share a per-device lock. Support reports contain the model, USB IDs, firmware, link state, readable settings, button map and sanitised system details. RF/USB serials, hostnames and paths are redacted by default; raw registers are opt-in and never uploaded automatically. Read [Device support reports](docs/DEVICE_REPORTS.md) before sharing one, and [SECURITY.md](SECURITY.md) for the permission scope.

## Troubleshooting

| Problem | Where to look |
| --- | --- |
| Mouse not detected, or the receiver says the mouse is asleep | [Detection](docs/TROUBLESHOOTING.md#the-mouse-is-not-detected) |
| `permission denied` on `/dev/hidraw*` | [Permissions](docs/TROUBLESHOOTING.md#permission-denied) |
| “Another ATK Control instance is configuring this mouse” | [Device lock](docs/TROUBLESHOOTING.md#another-process-owns-the-mouse) |
| Tray icon missing or not updating | [Tray](docs/TROUBLESHOOTING.md#the-tray-icon-is-missing) |
| Settings revert after a power cycle | [Persistence](docs/TROUBLESHOOTING.md#settings-do-not-persist) |
| Writes are rejected or controls are disabled | [Read-only models](docs/TROUBLESHOOTING.md#writes-are-rejected) |
| Flatpak or AppImage does not start | [Packaging](docs/TROUBLESHOOTING.md#flatpak-or-appimage-problems) |

## Device reports

If your mouse is missing, detected but read-only, or a setting does not work:

1. Open **Device → Save support report**, or run `atkctl support`.
2. Review the local, redacted file.
3. Attach it to the [device report issue](https://github.com/NasirA1991/atk-control/issues/new) with the model, USB IDs and receiver type.

If no configuration interface opens, ATK Control writes a **discovery report** listing every ATK/VXE interface, usage page, report ID and descriptor without enabling writes. `atkctl scan --all` shows the same candidates. Raw registers are opt-in (`atkctl support --raw`); use them only when asked. See [Device support reports](docs/DEVICE_REPORTS.md) for contents and privacy.

## Documentation

| Document | Contents |
| --- | --- |
| [Documentation index](docs/README.md) | All guides, grouped for users and contributors |
| [Installation](docs/INSTALLATION.md) | AUR, Flatpak, AppImage, source, dependencies, udev and uninstall |
| [CLI reference](docs/CLI.md) | Every command, JSON output, exit codes and scripting examples |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Detection, permissions, tray, persistence and packaging problems |
| [Device support reports](docs/DEVICE_REPORTS.md) | What to send, what is redacted and how to open a support request |

## Contributing

Bug reports, hardware reports and focused pull requests are welcome. For device support, include a sanitised report and state what was physically tested. For code, run the test suite and keep unknown or unverified devices read-only. Questions, ideas and setup help are better in [Discussions](https://github.com/NasirA1991/atk-control/discussions); use issues for reproducible bugs, device reports and feature requests. Start with [CONTRIBUTING.md](CONTRIBUTING.md).

## License and project information

ATK Control is released under the [MIT License](LICENSE). It is an independent community project and is not affiliated with ATK, VXE, MADLIONS or the ATK HUB team. ATK Control is developed with AI assistance. Hardware and protocol claims are based on evidence linked in the issues and documentation; untested models are labelled experimental or read-only rather than presented as verified. Firmware is not modified or distributed here; use ATK HUB for firmware updates and features not implemented in ATK Control.
