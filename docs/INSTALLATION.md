# Install ATK Control on Linux

[Guided installer](#one-line-installer) · [Arch](#arch-linux-and-derivatives-aur) · [Flatpak](#flatpak) · [AppImage](#appimage) · [Source](#from-source) · [Remove](#update-or-remove)

Choose **one** method. For most users, start with the guided installer. If you already use an AUR helper, install the Arch package directly.

| Method | How you launch it | Device permissions |
| --- | --- | --- |
| Guided installer | Depends on the selected package | Installer handles the rule |
| Arch package | Application menu or `atk-control` | Included |
| Manual Flatpak bundle | Application menu or `flatpak run io.github.atkcontrol.AtkControl` | Install the rule on the host |
| AppImage | Run the downloaded file | Install the rule on the host |
| Source | Application menu or `atk-control` | Included for system installs |

Run the app as your **normal desktop user**. Administrator access is needed for system files and device permissions. [Check compatibility](HARDWARE.md) before you install.

## One-line installer

The installer chooses the AUR on Arch-based systems, Flatpak if available elsewhere, or the source tarball. Download the script first so you can inspect it.

```bash
curl -fsSL https://raw.githubusercontent.com/NasirA1991/atk-control/main/get.sh -o get.sh
less get.sh
bash get.sh
```

Press `q` to leave the viewer. Check the installation plan before confirming. The script runs as your user and requests privileges where needed. It checks downloaded release assets against the release's `SHA256SUMS`.

<details>
<summary>One-line command and installer options</summary>

```bash
curl -fsSL https://raw.githubusercontent.com/NasirA1991/atk-control/main/get.sh | bash
```

| Option | Purpose |
| --- | --- |
| `--dry-run` | Preview the selection without installing |
| `--method aur`, `--method flatpak` or `--method tarball` | Choose the package format |
| `--user --method tarball` | Install under `~/.local`. The host rule still requires administrator access. |
| `--version X.Y.Z` | Choose a release for tarball or Flatpak. The AUR tracks the current release. The installer checks the installed version and suggests another method for older releases. |
| `--yes` | Accept the plan without prompting |
| `--uninstall` | Remove the recorded installation |

</details>

## Arch Linux and derivatives (AUR)

```bash
paru -S atk-control
```

If you use yay, run `yay -S atk-control`. The package includes dependencies, desktop files and a udev rule. Reconnect the receiver or cable after installation.

Use [atk-control-git](https://aur.archlinux.org/packages/atk-control-git) for development builds. To build the local `PKGBUILD` from a checkout, use `makepkg -si`.

## Manual downloads

Download your package and `SHA256SUMS` from the **same** [GitHub release](https://github.com/NasirA1991/atk-control/releases/latest). In the examples, replace `X.Y.Z` with the downloaded version. From the download directory, check the file before running it.

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

Look for the exact package filename followed by `OK`. The check detects a mismatch with the published file. It relies on the same release source for the checksums.

## Flatpak

Use the `.flatpak` asset on x86-64 Linux. The bundle uses the GNOME 50 runtime. If Flatpak cannot resolve it, see [runtime troubleshooting](TROUBLESHOOTING.md#the-flatpak-cannot-find-its-runtime).

```bash
flatpak install --user ./atk-control-X.Y.Z-x86_64.flatpak
flatpak run io.github.atkcontrol.AtkControl
```

A manually installed bundle needs [host device permissions](#hid-permissions). To run a CLI command inside the sandbox, quit the app and use:

```bash
flatpak run --command=atkctl io.github.atkcontrol.AtkControl status
```

Flatpak cannot edit host autostart entries. The **Start at login** switch is
therefore disabled; add ATK Control to your desktop's autostart settings
manually, using `flatpak run io.github.atkcontrol.AtkControl --tray`.

## AppImage

This x86-64 build uses your system's Python and GTK libraries. Install the [host dependencies](#requirements) and [device rule](#hid-permissions), then run:

```bash
chmod +x atk-control-X.Y.Z-x86_64.AppImage
./atk-control-X.Y.Z-x86_64.AppImage
```

The same file includes the CLI. After quitting the app, run `./atk-control-X.Y.Z-x86_64.AppImage atkctl status`.

## Requirements

For source and AppImage installs, use Python 3.10 or newer with PyGObject, GTK4, libadwaita, pycairo and dbus-python. The graphical app needs a desktop session. The CLI can run without GTK.

**Arch**

```bash
sudo pacman -S --needed python python-gobject gtk4 libadwaita python-cairo python-dbus
```

**Debian or Ubuntu** (package names may vary by release)

```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-cairo python3-dbus
```

## From source

For a development checkout, install the dependencies above and clone the project.

```bash
git clone https://github.com/NasirA1991/atk-control.git
cd atk-control
```

For a stable version, use the [source tarball](#from-the-source-tarball). From either source directory, choose a single install scope.

| Scope | Command | Location |
| --- | --- | --- |
| System | `sudo ./install.sh` | `/usr`, including the udev rule |
| Current user | `./install.sh --user` | `~/.local`, plus a separate [host rule](#hid-permissions) |

If the command is missing after a user install, check that `~/.local/bin` is on your `PATH`. Use the supplied installer for desktop files, icons and udev integration. Pip installation is unsupported.

<details>
<summary>Packaging and ownership checks</summary>

The installer checks dependencies before copying files. Package builds can stage with `DESTDIR` or explicitly skip the dependency check with `--skip-deps`. System installs and removals check pacman, dpkg or rpm ownership of `$PREFIX/share/atk-control` and `$PREFIX/bin/atk-control`. Use the owning package manager when a package is found. The `--force` override bypasses this protection. The guard excludes staging, user installs and rule-only operations.

</details>

## From the source tarball

Use the release asset named `atk-control-X.Y.Z.tar.gz`. After [checking the download](#manual-downloads), extract it and enter its directory.

```bash
tar -xzf atk-control-X.Y.Z.tar.gz
cd atk-control-X.Y.Z
```

Choose a [source install scope](#from-source), or use this directory just to install the device rule below.

## HID permissions

Linux uses a udev rule to let the signed-in user communicate with the mouse. Even reading settings requires access to send queries. AUR and system installs include `/usr/lib/udev/rules.d/71-atk-control.rules`. Try reconnecting first.

- **Native app or AppImage** — choose **Fix permissions** and approve the system prompt if offered.
- **Flatpak** — use the copyable instructions or **Save rule file** in the app. The rule must be installed on the host.
- **From a source directory** — install only the rule with the following command.

```bash
sudo ./install.sh --udev-only
```

This writes `/etc/udev/rules.d/71-atk-control.rules` and reloads udev. **Unplug and reconnect** the receiver or mouse. The rule covers multiple vendor interfaces. Review the [permission scope](../SECURITY.md#device-permission-scope) on shared computers.

## Verify the installation

Launch ATK Control, wake the mouse and check **Device**. To check a native install from a terminal, quit the tray instance first.

```bash
atkctl --version
atkctl scan
atkctl status
```

If only the receiver appears, see [detection help](TROUBLESHOOTING.md#the-mouse-is-not-detected). If the mouse answers, continue to [first use](../README.md#getting-started).

## Runtime behaviour

Use `atk-control --tray` to start hidden or `atk-control --no-tray` to run without a tray icon. Preferences control startup, notifications and refresh timing. The hidden app checks less frequently to reduce background work. Opening the window retries a disconnected device.

## Update or remove

Quit ATK Control, including its tray instance, before replacing files.

| Installed with | Update | Remove |
| --- | --- | --- |
| Guided installer | Review and rerun the installer for the same method | `bash get.sh --uninstall` |
| AUR | Update with your AUR helper | Remove the installed package using your package manager |
| Flatpak | Install the new release bundle or use `flatpak update --user io.github.atkcontrol.AtkControl` if a remote provides updates | `flatpak uninstall --user io.github.atkcontrol.AtkControl` |
| AppImage | Verify and replace the executable | Delete the executable |
| System source install | Run `sudo ./install.sh` from the new source | `sudo ./uninstall.sh` |
| User source install | Run `./install.sh --user` from the new source | `./uninstall.sh --user` |

Removing a per-user tarball or Flatpak with `get.sh --uninstall` leaves the shared host rule and its [device permissions](../SECURITY.md#device-permission-scope) in place. If no other installation needs the rule, run `sudo ./uninstall.sh --udev-only` from the source directory. Removing the application does not reset onboard profiles.

[All guides](README.md) · [Troubleshooting](TROUBLESHOOTING.md)
