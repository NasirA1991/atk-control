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

<p align="center">
  <a href="docs/devices.csv"><strong>Find my mouse</strong></a> ·
  <a href="#supported-hardware">Supported hardware</a> ·
  <a href="#install">Install</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="docs/TROUBLESHOOTING.md">Get help</a> ·
  <a href="docs/README.md">All guides</a>
</p>

ATK Control runs locally and saves settings on your mouse. No account, telemetry or root service is required.

<p align="center">
  <img src="docs/screenshots/overview.png" width="720" alt="Overview with demo battery, DPI, polling and profile data">
</p>

## Supported hardware

**[Search supported variants](docs/devices.csv)** · [Check cables and receivers](docs/HARDWARE.md) · [Request support](#device-reports)

Type part of your model name, such as `R1` or `A9`, in the search box above the device list. Several mice share a name, so check the exact variant before changing settings.

| Brand | Verified variants |
| --- | --- |
| **ATK** | MAD R+ · A9 Ultimate · A9 Ultra Max 2.0 Tri-Mode · A9 Plus 3.0 |
| **VXE** | R1 Pro (1K and 4K receivers, ID `2, 8`) · R1 NK (NearLink, ID `2, 67`) · R1 SE+ (HyperCore 26K) |

**Verified** means an owner tested that variant. **Experimental** lets you change settings with limited hardware testing. **Read-only** lets you inspect available information without changing the mouse.

The list includes **175 additional read-only HUB identities**. These matches help identify your mouse when it uses a supported connection. Open **Device** or run `atkctl caps` to see what your firmware and receiver allow. [How feature access works](docs/CAPABILITIES.md)

## Install

On Arch Linux, install the AUR package with `paru -S atk-control` or `yay -S atk-control`.

For the guided installer, download and review the script first.

```bash
curl -fsSL https://raw.githubusercontent.com/NasirA1991/atk-control/main/get.sh -o get.sh
less get.sh
bash get.sh
```

See [Installation](docs/INSTALLATION.md) for Flatpak, AppImage, source builds and removal. If the device needs permissions, use **Fix permissions** in the app or follow the [udev instructions](docs/INSTALLATION.md#hid-permissions).

## Getting started

1. Connect a cable or receiver and wake the mouse. Launch **ATK Control** from the application menu.
2. Open **Device** to check the active mouse, available controls and profile. If a receiver disconnects, the app may select another mouse.
3. Use **Overview** for battery and quick controls. Open **DPI**, **Performance**, **Buttons** or **Lighting** for model-specific settings. Changes apply immediately.

Closing the window can leave the tray running. Use **Quit** to release the device, or start with `atk-control --no-tray`. See [tray troubleshooting](docs/TROUBLESHOOTING.md#the-tray-icon-is-missing).

## Screenshots

| Device | Buttons |
| --- | --- |
| <img src="docs/screenshots/device.png" width="430" alt="Device page showing capabilities, profiles and report actions"> | <img src="docs/screenshots/buttons.png" width="430" alt="Buttons page with button assignments"> |
| **Performance** | **DPI** |
| <img src="docs/screenshots/performance.png" width="430" alt="Performance page with polling and sensor options"> | <img src="docs/screenshots/dpi.png" width="430" alt="DPI page with stages and resolution"> |
| **Preferences** | **Waiting for a mouse** |
| <img src="docs/screenshots/preferences.png" width="430" alt="Preferences page with tray icon previews, startup controls and low-battery settings"> | <img src="docs/screenshots/no-mouse.png" width="430" alt="Connect your ATK/VXE mouse screen with retry, save support report and request support buttons"> |
| **Lighting** | **Tray styles** |
| <img src="docs/screenshots/lighting.png" width="430" alt="Lighting page with DPI indicator controls"> | <img src="docs/screenshots/tray-styles.png" width="430" alt="Hex gauge, signal bars, reticle, battery, ring, number and stacked tray styles"> |

Screenshots use demo data. Controls vary by model and firmware. [See the full gallery, including experimental F1 V3 Ultimate+ readings](docs/SCREENSHOTS.md).

## CLI

Quit the app and stop any `atkctl watch` instance first. The GUI and CLI share a lock per vendor. These checks only read the mouse.

```bash
atkctl scan
atkctl status
atkctl caps
```

See the [CLI reference](docs/CLI.md) for JSON, keybindings and commands that change settings.

## Limitations

Controls depend on the sensor, firmware and link. Use [ATK HUB](https://hub.atk.pro/) for firmware updates. Macro editing, shortcut assignment, configuration import and export, pairing and factory reset are outside the current app. See [feature details](docs/HARDWARE.md#features).

## Device reports

For a missing model or broken setting, choose **Device → Save support report** or run `atkctl support`. Review the file before attaching it to a [device issue](https://github.com/NasirA1991/atk-control/issues/new). Raw registers are opt-in. See [report contents and privacy](docs/DEVICE_REPORTS.md).

## Security and permissions

Run as your normal user. The udev rule grants access to vendor interfaces. Reports stay local until you share them. See [Security](SECURITY.md).

## Technical details and contributing

- [Protocol notes](docs/PROTOCOL.md) explain how ATK Control communicates with mice and receivers.
- [ATK HUB comparison](docs/audit/hub.md) covers potential features and untested variants.
- [Hardware testing](docs/TESTING.md) and [contributing](CONTRIBUTING.md) explain how to help verify a model.

## License and project information

ATK Control is released under the [MIT License](LICENSE). It is an independent community project and is not affiliated with ATK, VXE, MADLIONS or the ATK HUB team. ATK Control is developed with AI assistance. Hardware and protocol claims are based on evidence linked in the issues and documentation; untested models are labelled experimental or read-only rather than presented as verified. Firmware is not modified or distributed here.
