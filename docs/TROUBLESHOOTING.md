# Troubleshooting

| What happened? | Start here |
| --- | --- |
| No mouse, sleeping mouse or wrong receiver | [Detection](#the-mouse-is-not-detected) |
| Permission denied | [Device access](#permission-denied) |
| Another instance controls the mouse | [Release the lock](#another-process-owns-the-mouse) |
| The window closed or the icon is missing | [System tray](#the-tray-icon-is-missing) |
| A setting is missing or disabled | [Model and feature support](#writes-are-rejected) |
| A change disappeared | [Profiles and persistence](#settings-do-not-persist) |
| No battery reading or firmware version | [Missing readings](#battery-or-firmware-is-blank) |
| A downloaded package fails | [Flatpak and AppImage](#flatpak-or-appimage-problems) |

## First checks

Reconnect the receiver or USB cable and move the mouse. For terminal checks, **quit ATK Control from the tray** and stop `atkctl watch` first. The following commands only read information.

```bash
atkctl --version
atkctl scan
atkctl status
```

Use the [Flatpak](INSTALLATION.md#flatpak) or [AppImage](INSTALLATION.md#appimage) command prefix if you installed a bundle.

## The mouse is not detected

### `atkctl scan` shows nothing

1. Check `lsusb`. If the receiver or mouse is missing there too, try a different port or a USB data cable. Bluetooth does not expose the configuration interface.
2. Run `atkctl scan --all`. If the device appears here, read the reason next to the interface. Some entries are ordinary input interfaces.
3. If no supported interface appears, [save a discovery report](DEVICE_REPORTS.md). It helps identify the connection even when settings cannot be read.

### The app says the paired mouse is asleep

A receiver can appear in a scan while the mouse is asleep. Move the mouse close to the receiver, then retry. If a cable works but wireless fails, include that difference in your report.

### The wrong mouse is selected

Open **Device → Configuration devices** and choose the intended receiver. If one device disconnects, the app can select another. For the CLI, use the current path from `atkctl scan`, for example `atkctl --device /dev/hidraw22 status`. Paths can change after reconnecting.

## Permission denied

Use **Fix permissions** if offered, then reconnect the USB device. In Flatpak, apply the instructions on the host. See [installing the device rule](INSTALLATION.md#hid-permissions).

If access still fails, check `ls -l /dev/hidraw*` and confirm that you are the active local desktop user. Avoid running the app with `sudo` or granting everyone access to device nodes.

## Another process owns the mouse

1. Stop `atkctl watch` with Ctrl+C.
2. Choose **Quit** from the tray. Closing the window can keep ATK Control running.
3. Close other configuration tools and retry.

The app and CLI share a lock for each USB vendor. Another mouse from the same vendor can hold that lock, even on a different receiver. It releases when the owning process exits.

## The tray icon is missing

Open `atk-control --no-tray` to use the window directly. The tray needs a StatusNotifierItem host. KDE Plasma normally supplies one. On GNOME, enable an AppIndicator or StatusNotifier extension and restart ATK Control.

Check for a watcher with `busctl --user list | grep -i StatusNotifier`. If the icon is present but hard to read, try a different style in **Preferences**. [Preview the styles](../README.md#screenshots).

## Writes are rejected

Open **Device** and check the exact variant against the [device list](devices.csv).

- **Read-only or battery-only** — the app blocks changes. A [support report](DEVICE_REPORTS.md) can help add support.
- **Experimental** — some changes are enabled. The available controls depend on the exact hardware.
- **One control is missing** — the sensor, firmware or receiver may limit it. For example, a 1K receiver limits polling to 1,000 Hz. Check `atkctl caps` and the [model notes](HARDWARE.md).

If the original lift-off level is unmapped, leave it unchanged. The app cannot restore that exact level.

## Settings do not persist

Confirm the active mouse, profile and DPI stage. Wait for the operation to finish before unplugging. On some models, saving includes a short switch to another profile and back.

If the value changes immediately, record the message and the value actually shown. If it changes only after a reconnect or power cycle, record which connection you used and the profile before and after. Check `atkctl status` after quitting the app. Avoid repeating a failed change until you know what the mouse retained.

## Battery or firmware is blank

Wake the mouse and check `atkctl battery`. Missing battery data means the app did not receive a valid reading. Some receivers omit firmware information. Try a cable to compare. ATK Control does not flash firmware.

## Flatpak or AppImage problems

### The app starts but cannot see the mouse

Check [host permissions](INSTALLATION.md#hid-permissions). The Flatpak sandbox still depends on the host's device permissions.

### The Flatpak cannot find its runtime

If Flathub is configured for your user, install the GNOME runtime required by the bundle.

```bash
flatpak install --user flathub org.gnome.Platform//50
flatpak run io.github.atkcontrol.AtkControl
```

### The AppImage fails to start

Install the [host libraries](INSTALLATION.md#requirements) and make the file executable. Replace `X.Y.Z` with the downloaded version and try `./atk-control-X.Y.Z-x86_64.AppImage --no-tray`.

## Debug logging

Run just one of these commands. Quit the GUI before testing the CLI.

```bash
atk-control --debug
```

```bash
atkctl --debug status
```

The app also accepts `ATK_CONTROL_DEBUG=1`. Debug output on stderr can contain HID traffic, paths or identifiers. Review and redact the relevant lines before sharing them.

## Reporting a bug

[Open an issue](https://github.com/NasirA1991/atk-control/issues/new) with the app version, Linux distribution, desktop, exact action, expected result and observed behaviour. For a hardware problem, include the mouse, receiver, firmware and a [reviewed support report](DEVICE_REPORTS.md). For a security concern, use [private reporting](../SECURITY.md#reporting-a-vulnerability).

[All guides](README.md)
