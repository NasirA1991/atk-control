<p align="center">
  <img src="data/icons/hicolor/scalable/apps/atk-control.svg" width="88" alt="">
</p>

<h1 align="center">ATK Control</h1>

<p align="center">
  <strong>Set up your ATK or VXE mouse on Linux.</strong><br>
  Adjust DPI, remap buttons and switch onboard profiles. Check your battery from the system tray.
</p>

<p align="center">
  <a href="https://github.com/NasirA1991/atk-control/releases/latest"><img src="https://img.shields.io/github/v/release/NasirA1991/atk-control?label=release" alt="Latest release"></a>
  <a href="https://aur.archlinux.org/packages/atk-control"><img src="https://img.shields.io/aur/version/atk-control?label=AUR" alt="Arch User Repository"></a>
  <a href="https://github.com/NasirA1991/atk-control/actions/workflows/ci.yml"><img src="https://github.com/NasirA1991/atk-control/actions/workflows/ci.yml/badge.svg" alt="Build and tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/NasirA1991/atk-control" alt="MIT licence"></a>
</p>

<p align="center">
  <a href="docs/devices.csv"><strong>Find my mouse</strong></a> &nbsp; · &nbsp;
  <a href="#install"><strong>Install</strong></a> &nbsp; · &nbsp;
  <a href="#screenshots">Screenshots</a> &nbsp; · &nbsp;
  <a href="docs/TROUBLESHOOTING.md">Get help</a> &nbsp; · &nbsp;
  <a href="docs/README.md">All guides</a>
</p>

<p align="center">
  <img src="docs/screenshots/overview.png" width="740" alt="Overview showing battery charge, active DPI, polling rate and onboard profile">
  <br><sub>Native GTK4 app · Works offline · No account or telemetry</sub>
</p>

## Supported hardware

**[Search the device list](docs/devices.csv)** · [Compare models and receivers](docs/HARDWARE.md) · [Request support](docs/DEVICE_REPORTS.md)

Type part of your mouse name, such as `R1` or `A9`, in the filter above the device list. The list includes 231 named variants, including 175 recognised by name only. A match does not guarantee a compatible USB interface. Owners have tested the following seven variants.

| Brand | Verified variants |
| --- | --- |
| **ATK** | MAD R+ · A9 Ultimate · A9 Ultra Max 2.0 Tri-Mode · A9 Plus 3.0 |
| **VXE** | R1 Pro (1K and 4K receivers, ID 2,8) · R1 NK (NearLink, ID 2,67) · R1 SE+ (HyperCore 26K) |

Other variants may be **experimental** (changes enabled with limited testing) or **read-only** (inspection only). If your mouse shares a name with several entries, [check its exact variant](docs/HARDWARE.md#identify-your-variant).

## Install

| If you use… | Start here |
| --- | --- |
| Arch Linux, CachyOS or another Arch derivative | `paru -S atk-control` or `yay -S atk-control` |
| A desktop with Flatpak | [Install the Flatpak bundle](docs/INSTALLATION.md#flatpak) |
| Another Linux distribution | [Use the guided installer](docs/INSTALLATION.md#one-line-installer) |
| A portable executable or a local checkout | [AppImage](docs/INSTALLATION.md#appimage) · [Source](docs/INSTALLATION.md#from-source) |

[Download the latest release](https://github.com/NasirA1991/atk-control/releases/latest) · [Update or uninstall](docs/INSTALLATION.md#update-or-remove)

## Getting started

1. **Connect** the USB cable or receiver, wake the mouse and open **ATK Control**. If prompted, [fix device permissions](docs/INSTALLATION.md#hid-permissions) and reconnect once.
2. **Check the active mouse and profile** on **Device**. With several receivers connected, the app can switch mice if one disconnects.
3. **Choose a control** on **DPI**, **Buttons** or **Performance**. Edits apply directly to the mouse. Wait for the app to finish before unplugging it.

Want to explore without touching your mouse? Run `atk-control --demo` from a native installation.

## Screenshots

These [0.10 screenshots](docs/SCREENSHOTS.md) use demo data. Your mouse and firmware determine which controls appear.

| DPI · Set each stage | Performance · Choose a polling rate |
| :---: | :---: |
| ![DPI stages and separate horizontal and vertical resolution](docs/screenshots/dpi.png) | ![Polling rate, wireless range and sensor options](docs/screenshots/performance.png) |
| **Buttons · Assign a click or DPI action** | **Lighting · Adjust the DPI indicator** |
| ![Physical buttons and their assigned actions](docs/screenshots/buttons.png) | ![DPI indicator effects, brightness and speed](docs/screenshots/lighting.png) |
| **Device · Check the mouse and receiver** | **Preferences · Set up battery alerts** |
| ![Connected hardware and support report controls](docs/screenshots/device.png) | ![Preferences with tray selector, monochrome appearance, startup options and battery notifications](docs/screenshots/preferences.png) |
| **Connection help · Find a missing mouse** | **Tray · Choose how to show battery life** |
| ![Waiting for a mouse with detection and support actions](docs/screenshots/no-mouse.png) | ![Fifteen tray styles including hex, bars, percentage, signature and capsule gauges](docs/screenshots/tray-styles.png)<br><br>Choose a style in **Preferences**; the chooser previews every option at 32 px. Use the tray menu to switch profiles or reopen the window.<br><br>[Missing your tray icon?](docs/TROUBLESHOOTING.md#the-tray-icon-is-missing) |

**Ultra Long Range Mode** is available in **Performance** on eligible Compx V1
mice. See the [wireless range screenshot](docs/screenshots/ultra-long-range.png)
and [scope and access rules](docs/CAPABILITIES.md#ultra-long-range-mode-fardistance).

## Common questions

**The receiver appears but the mouse does not.** Move the mouse, check the selected receiver and [follow the detection steps](docs/TROUBLESHOOTING.md#the-mouse-is-not-detected).

**Where did the window go?** Closing it may leave the app in the tray. Reopen it there or choose **Quit** before using the [command line](docs/CLI.md).

**Can I record macros or update firmware?** Use [ATK HUB](https://hub.atk.pro/) for those tasks. See [what ATK Control can change](docs/HARDWARE.md#features).

## Documentation

[User guides](docs/README.md) · [CLI and scripting](docs/CLI.md) · [Security and permissions](SECURITY.md) · [Release history](CHANGELOG.md)

[Contribute](CONTRIBUTING.md) · [Test a mouse](docs/TESTING.md) · [How feature access works](docs/CAPABILITIES.md) · [Protocol and hardware evidence](docs/PROTOCOL.md) · [Discussions](https://github.com/NasirA1991/atk-control/discussions)

ATK Control is an independent community project distributed under the [MIT licence](LICENSE). It is unaffiliated with ATK, VXE, MADLIONS and the ATK HUB team. Development includes AI assistance.
