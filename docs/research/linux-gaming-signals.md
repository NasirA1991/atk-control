# Linux gaming signals

ATK Control checks the interfaces available on the computer. Distribution
names, desktop names, scheduler settings and power presets do not decide
whether a game is running.

## Distribution notes

| Environment | Evidence and implementation |
| --- | --- |
| CachyOS | The [game-performance wrapper](https://github.com/CachyOS/CachyOS-Settings/blob/master/usr/bin/game-performance) requests a temporary performance hold where supported. Match the specific reason, profile and a nonempty application ID. Ignore the optional sleep inhibitor. |
| PikaOS and Nobara | [PikaOS falcond](https://github.com/PikaOS-Linux/falcond/blob/main/README.md) is also [available on Nobara](https://wiki.nobaraproject.org/general-usage/additional-software/falcond). It publishes game activity in a local report. Avoid recommending a second optimizer alongside falcond. |
| Garuda and Arch | [Garuda Gaming](https://wiki.garudalinux.org/en/gaming/) includes Feral GameMode. [Arch documents it as an optional component](https://wiki.archlinux.org/title/GameMode). Only an active portal signal matters. |
| Bazzite | [Bazzite distinguishes Gaming Mode from Feral GameMode](https://docs.bazzite.gg/Gaming/Common_gaming_issues/). Its guidance warns that adding gamemoderun can prevent games from starting. Keep the existing launch command. |
| SteamOS, ChimeraOS and console sessions | [Valve Gamescope](https://github.com/ValveSoftware/gamescope), [ChimeraOS sessions](https://github.com/ChimeraOS/gamescope-session) and [Nobara session packages](https://wiki.nobaraproject.org/modifications/packages) can host menus, overlays and multiple applications. The compositor lifetime provides no reliable start or exit signal for a title. ATK Control must be running in the user's session. |
| Pop!_OS and other desktops | [System76 power profiles](https://www.system76.com/support/battery/) can be selected manually. Use the same Steam or game-file matching as elsewhere. No global high-performance setting triggers a suggestion. |

## What the app reads

On native installs, broader detection consent enables three optional sources
while the page is mapped and manual sessions are available. The existing
GameMode automation setting has its own observer and disables these hints.
No helper is installed or activated, and no permission is added to Flatpak.

- The GameMode portal must report a supported version and a boolean active
  state. This source can represent any participating application.
- The system bus [PowerProfiles interface](https://power-profiles-daemon-3v1n0-b70231ec1c573ac1bbe38f86440a681ab59.pages.freedesktop.org/gdbus-org.freedesktop.UPower.PowerProfiles.html)
  has a read-only `ActiveProfileHolds` property. The
  [TLP implementation](https://github.com/linrunner/TLP/blob/7f9127f7a3028019cc1ba060084213db240b97d4/tlp-pd.in)
  exposes the same fields. A [tlpctl launch](https://linrunner.de/tlp/usage/tlpctl.html)
  must actually publish the matching hold. The wrapper can bypass the request
  if performance mode is unavailable.
- For falcond, check the [systemd unit](https://github.com/PikaOS-Linux/falcond/blob/98f92fb093fecc7cfa9d728fd015b1ef2942ac37/falcond/debian/falcond.service)
  and monitor [the persistent report](https://github.com/PikaOS-Linux/falcond/blob/98f92fb093fecc7cfa9d728fd015b1ef2942ac37/falcond/src/status.zig#L110-L148)
  at `/var/lib/falcond/status`. Require an active unit, a report at least as
  recent as the current activation, a single named active profile and the
  current-status section. Ignore symlinks, special files, oversized reports,
  temporary mirrors and custom locations. A service restart or an unreadable
  report can prevent a suggestion.

These sources may reflect other applications or users. They provide a hint
only. The app never uses their application IDs or profile names to pick a game.
It offers the selected onboard profile if no linked game is running. Starting
that session requires a click. Ending it is manual. The hint observer has no
access to the mouse worker or automatic session manager.

## Validation boundary

The CachyOS wrapper and local PowerProfiles interface were inspected read-only.
The host had no matching hold during inspection. Tests use synthetic holds,
falcond reports and GTK game activity. Packaging availability is based on the
linked sources. Individual distribution images, live games, TLP and falcond
were not exercised. See the [manual test plan](../GAME_PROFILES_TESTING.md).
