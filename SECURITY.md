# Security policy

ATK Control communicates with mouse firmware and can change persistent settings. A problem with device selection, permissions or the data sent to a mouse can affect the user's ability to control it.

## Reporting a vulnerability

Use **Security → Advisories → Report a vulnerability** on the [GitHub repository](https://github.com/NasirA1991/atk-control/security). Keep security reports private until a fix is available. For ordinary detection problems, follow the [device support guide](docs/DEVICE_REPORTS.md).

Please include the app version, affected mouse and firmware, receiver or cable, steps to reproduce, observed impact and whether normal input still works. Include only relevant, redacted log lines. Start with a standard report and omit raw registers unless requested privately.

Keep full RF identifiers, serial numbers, unredacted HID traffic and raw register dumps out of public issues. Debug logging may include device data.

## Device permission scope

Run the app as the signed-in desktop user. The [udev rule](data/udev/71-atk-control.rules) uses `uaccess` and mode `0660` for hidraw nodes matching vendor IDs `373b` and `3554`. Reading settings requires sending queries to the device.

The rule covers every matching interface, including input collections on other products from the same vendors. A process running as the same user could read raw input events independently of ATK Control. Interface numbers and descriptors vary by receiver and firmware. Install the rule only where the active user is trusted with that access.

The [Flatpak manifest](packaging/flatpak/io.github.atkcontrol.AtkControl.yml) requests `--device=all`. Host permissions still apply. See [installation and removal](docs/INSTALLATION.md#hid-permissions) for the rule locations and setup.

Motion diagnostics use a separate read-only Linux input event stream for a
short foreground test. They require a unique mouse interface on the selected
USB device and existing access to its event node. The app only processes
relative motion and frame boundaries from this stream. It never grabs the
device or stores input events. No additional permissions are installed.

## Local files and network access

The application has no account, telemetry client or automatic report upload. Desktop preferences normally live under `~/.config/atk-control/` or the equivalent XDG configuration directory. Onboard settings remain on the mouse. The support and web driver actions open external pages in the browser.

Game Profiles adds local profile names, game entries, links, automation settings and last-observed snapshots in the same configuration directory. Identity matches are stored as keyed digests, not the raw RF identifier or `HID_UNIQ`. Imported game icons are copied into `game-icons/`; the original file is untouched. Local game entries can contain absolute shortcut/ROM paths and launcher IDs, so treat the configuration file as private data. An unresolved session has a separate private recovery record. None of these files is uploaded. Native scans read local manifests, exported shortcuts, playlists, launcher configuration and the Lutris games table in read-only mode. The scanner never executes commands from these records and it does not read browser credentials, Steam login databases or credential stores. Flatpak library discovery is disabled and uses manual entries.

On native installs, optional game detection reads new local Steam activity or user scopes. When you opt in to game file matching, it checks your own process executable paths and bounded Wine or emulator arguments for exact file matches. These checks do not save command lines or play history. File paths and Steam events are local signals, not authenticated launch events. Only link trusted games. Automatic switching needs separate confirmation and a stable mouse identity.

With broader detection consent, the native Game Profiles page can check the GameMode portal, system power profile holds and falcond service status for activity hints. These signals may reflect other users. They only offer a manual action. ATK Control does not store application IDs or profile names from these hints.

Automatic GameMode switching reads the shared portal property on the session bus. It does not add a Flatpak permission, launch the portal, call the portal's `Set` method or send state to the mouse beyond the guarded profile switch you requested. Recovery is never replayed automatically at launch.

Review [report contents](docs/DEVICE_REPORTS.md#2-what-is-in-it) before sharing. Choose a new filename in a private directory for each saved report. Discovery reports include HID descriptors.

## Downloads

The guided installer checks downloaded archives and bundles against the release’s `SHA256SUMS`. The AUR package has its own checksum. For direct downloads, [check the matching release checksums](docs/INSTALLATION.md#manual-downloads). A checksum from the same release helps detect damaged files and depends on the integrity of the release channel.
