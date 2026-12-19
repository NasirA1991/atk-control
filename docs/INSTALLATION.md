# Installing ATK Control

ATK Control runs on Linux with GTK4 and libadwaita. The AUR package is the
recommended option on Arch-based distributions; Flatpak and AppImage are
self-contained alternatives that still need host access to the mouse.

> **Do not run ATK Control as root.** The application needs read/write access
> to the mouse's hidraw node, not superuser privileges. Install the udev rule
> described below instead.

## Choose an installation method

| Method | Best for | Dependency handling | udev rule |
| --- | --- | --- | --- |
| One-line installer (`get.sh`) | Any distribution; picks AUR, Flatpak or tarball | Verified download; dependency check | Depends on the chosen method |
| AUR (`atk-control`) | Arch Linux, CachyOS, EndeavourOS, Manjaro | Installed by the package | Included |
| Flatpak | Distribution-independent desktop install | Bundled app; GNOME runtime required | Manual, on the host |
| AppImage | Trying the app without installing packages | Uses host GTK/Python libraries | Manual, on the host |
| Source | Development or unsupported distributions | Host libraries | Manual or via `install.sh` |

Download examples use `X.Y.Z` for the release you downloaded. Check the
[release page](https://github.com/NasirA1991/atk-control/releases/latest) for
the current version.

The AUR and source installs put `atk-control` and `atkctl` on your `PATH`.
Flatpak and AppImage launch the app from their bundle; the Flatpak CLI is
available as `flatpak run --command=atkctl io.github.atkcontrol.AtkControl`.
The AppImage CLI is available as `./atk-control-X.Y.Z-x86_64.AppImage atkctl status`
(and as `usr/bin/atkctl` after extracting it). The CLI does not require GTK, but
every method requires the same hidraw permissions.

## Requirements

- Linux with a graphical session for the app (the CLI can run headless).
- Python 3.10 or newer for source and AppImage installs.
- PyGObject, GTK4, libadwaita, pycairo and dbus-python for source and AppImage
  installs.
- A supported ATK/VXE mouse, its receiver or USB cable.
- Read/write access to `/dev/hidraw*` through the udev rule.

A StatusNotifierItem host is optional. KDE Plasma provides one; GNOME needs an
extension such as AppIndicator. The app works without a tray using
`atk-control --no-tray`.

## One-line installer

`get.sh` is served from `main` and downloads a release. It picks the AUR on
Arch-based systems, Flatpak where it is installed, and the release tarball
otherwise:

```bash
curl -fsSL https://raw.githubusercontent.com/NasirA1991/atk-control/main/get.sh | bash
```

Read it first if you prefer:

```bash
curl -fsSL https://raw.githubusercontent.com/NasirA1991/atk-control/main/get.sh -o get.sh
less get.sh
bash get.sh
```

It refuses to run as root, verifies every download against `SHA256SUMS` and
confirms the plan before changing anything. Options: `--user`, `--method
aur|flatpak|tarball`, `--version X.Y.Z`, `--yes`, `--dry-run` and `--uninstall`.
The AUR package tracks the current release; `get.sh` checks the installed
package version before recording `--version`, and asks you to use another
method for an exact older release.
On a non-Arch system without Flatpak, pass `--method tarball`. Read the script
before running it, and never pipe it from `curl` into `sudo`.

## Arch Linux and derivatives (AUR)

Install the stable package:

```bash
paru -S atk-control
```

or with another AUR helper:

```bash
yay -S atk-control
```

For the latest development commit, install `atk-control-git` instead. The
package installs the desktop entry, icons, Python modules and the udev rule.
Reconnect the mouse or receiver once after installation so the new rule
applies.

If you build the checkout locally, `makepkg -si` in the repository uses the
local `PKGBUILD`. The published AUR package builds from the release tarball.

## Flatpak

Download the `.flatpak` bundle from the
[latest release](https://github.com/NasirA1991/atk-control/releases/latest),
then install it for your user:

```bash
flatpak install --user ./atk-control-X.Y.Z-x86_64.flatpak
flatpak run io.github.atkcontrol.AtkControl
```

The Flatpak CLI is available inside the sandbox:

```bash
flatpak run --command=atkctl io.github.atkcontrol.AtkControl status
```

The bundle does not contain the GNOME runtime. If Flatpak cannot fetch it
automatically, install it first:

```bash
flatpak install flathub org.gnome.Platform//50
```

The Flatpak exposes `/dev/hidraw*` through `--device=all`. It does **not**
install a host udev rule. From a checkout, run:

```bash
sudo ./install.sh --udev-only
```

Then reconnect the mouse or receiver. If access is still blocked, the app shows
copyable commands, a **Copy** button, and a **Save rule file** button; Flatpak
cannot run the host rule installer itself. The tray requires a StatusNotifier
host on the host desktop; see
[Troubleshooting](TROUBLESHOOTING.md#the-tray-icon-is-missing).

To update:

```bash
flatpak update io.github.atkcontrol.AtkControl
```

To remove the app (user preferences remain in `~/.config/atk-control/`):

```bash
flatpak uninstall --user io.github.atkcontrol.AtkControl
```

## AppImage

Download the AppImage and its `SHA256SUMS` from the release page, verify it,
then make it executable:

```bash
sha256sum --check SHA256SUMS
chmod +x atk-control-X.Y.Z-x86_64.AppImage
./atk-control-X.Y.Z-x86_64.AppImage
```

The AppImage contains the application but **not** GTK, PyGObject or the other
Python bindings. Install the host packages first. On Arch:

```bash
sudo pacman -S python-gobject gtk4 libadwaita python-cairo python-dbus
```

On Debian/Ubuntu the package names are typically `python3-gi`,
`gir1.2-gtk-4.0`, `gir1.2-adw-1`, `python3-cairo` and `python3-dbus`. Package
names vary by distribution; install the equivalents for your system.

The AppImage also needs the [udev rule](#hid-permissions). From a checkout,
run `sudo ./install.sh --udev-only` once. If access is blocked, the app's
**Fix permissions** button installs the rule after one administrator prompt.

To check the app without a tray host:

```bash
./atk-control-X.Y.Z-x86_64.AppImage --no-tray
```

There is nothing to uninstall; delete the AppImage when finished.

## From source

Clone the repository and run the installer:

```bash
git clone https://github.com/NasirA1991/atk-control.git
cd atk-control
sudo ./install.sh
```

This installs under `/usr`, including the udev rule. For a per-user install
without sudo:

```bash
./install.sh --user
```

A per-user install writes to `~/.local` and does **not** install the udev
rule. Run this once, then reconnect the mouse:

```bash
sudo ./install.sh --udev-only
```

Add `~/.local/bin` to `PATH` if the commands are not found.

The installer checks for Python, GTK4, libadwaita, pycairo and dbus-python
before copying files. Packagers can pass `DESTDIR`; `--skip-deps` bypasses the
check. `--udev-only` installs just the host rule in `/etc/udev/rules.d/`.
`DESTDIR` is available for package staging. The installer does not use pip;
`uninstall.sh` removes `/usr` or `~/.local` installs.

System installs and uninstalls first check whether pacman, dpkg or rpm owns
`$PREFIX/share/atk-control` or `$PREFIX/bin/atk-control`. If so, use your
package manager; `--force` overrides the guard for a deliberate manual
install. `DESTDIR`, `--user` and `--udev-only` are not guarded.

To remove a source install:

```bash
sudo ./uninstall.sh
```

or, for a per-user install:

```bash
./uninstall.sh --user
```

If a host rule remains from `--udev-only`, remove it with:

```bash
sudo ./uninstall.sh --udev-only
```

`pip install .` is not supported. The Python metadata exists for development
tooling; pip would not install the desktop files, icons or udev rule.

## From the source tarball

Extract the release tarball and run the same installer:

```bash
tar -xzf atk-control-X.Y.Z.tar.gz
cd atk-control-X.Y.Z
sudo ./install.sh
```

Use `./install.sh --user` for a per-user install, then install the host rule
with `sudo ./install.sh --udev-only` as described under
[HID permissions](#hid-permissions).

## HID permissions

The udev rule grants the active local user access to the vendor HID
interfaces used by ATK/VXE devices. AUR and system `install.sh` installs put it
at:

```text
/usr/lib/udev/rules.d/71-atk-control.rules
```

For Flatpak, AppImage or a per-user source install, install the host rule from
a checkout:

```bash
sudo ./install.sh --udev-only
```

This writes `/etc/udev/rules.d/71-atk-control.rules` and reloads udev. Then
unplug and reconnect the mouse or receiver. The app also offers a native **Fix
permissions** button (one `pkexec` prompt) and copyable manual commands in
Flatpak. The rule uses `uaccess` and
`MODE="0660"` and matches the ATK/VXE vendor IDs `373b` and `3554`; it is
intentionally vendor-wide because receivers expose several interfaces. See
[SECURITY.md](../SECURITY.md) for the permission scope and its trade-offs.

Do not `chmod 777` the device or run the app with `sudo`. If permissions still
fail, check `ls -l /dev/hidraw*` and the troubleshooting guide.

## Runtime behaviour

With the window hidden, the tray polls battery every 30 seconds, full state
every 5 minutes and receiver liveness at the same cadence. If the mouse is
offline, reconnect attempts back off to at most one every 60 seconds; opening
the window retries immediately. The main window is created only when opened.
On the development system, idle CPU was roughly 0.07–0.13%; actual usage
depends on the desktop, receiver and tray visibility.

## Verify the installation

```bash
atkctl --version
atkctl scan
atk-control
```

`atkctl scan` should list a supported receiver or mouse. If it does not,
`atkctl scan --all` shows candidate ATK/VXE HID interfaces and why they were
not accepted. See [Troubleshooting](TROUBLESHOOTING.md) or generate a
[device support report](DEVICE_REPORTS.md).

## Related documentation

- [README](../README.md) — overview and quick start
- [CLI reference](CLI.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [Device support reports](DEVICE_REPORTS.md)
