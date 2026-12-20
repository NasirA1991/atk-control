# Detecting game sessions across Linux

[Design and UI](README.md) · [Worker implementation](implementation.md) · [Test results](lab.md)

## Decision

A launcher request is evidence of **intent**, a window is evidence of visibility,
and a process tells us something is running. They answer different questions.
There is no universal, trustworthy “the user is playing a game” signal across
Linux desktops and sandboxes. A false positive could remap the user's mouse.
Design for explicit participation and graceful fallback.

| Method | What it can tell us | Limit | Recommendation |
|---|---|---|---|
| Manual window / tray | The user asked | Requires explicit end | Baseline everywhere an action is verified |
| Selected launches, session bus name | An opted-in helper is alive for the selected preset | Requires executable visibility and a shared permitted bus | Preferred automatic pilot across distros |
| Feral GameMode portal | At least one registered client | No title and possible non-game clients | Offer after start/stop test |
| Exact game-performance hold | A matching performance request exists | System-wide, untrusted reason, no UID | Optional advanced evidence, no unattended default |
| Steam process log | Steam added or retired a process for an AppID | Private format, stale processes, user data | Research only |
| systemd user scope | A deliberately grouped session or its descendants remain | Depends on user manager and wrapper, inherited children | Diagnostic alternative |
| Focus, fullscreen, GPU load, inhibitors, power state | Indirect activity | False matches and desktop-specific work | Reject as automatic triggers |

No distro ID branches, no process scan loop and no persistent companion daemon.
Offer a single selected trigger per device. Combining loosely correlated sources
with OR can strand the mouse in gaming mode. AND misses standalone launches.

## Selected games and other applications

Proposed **future** native Steam option, after installing and testing a host helper:

```text
atk-session -- %command%
```

For a game already using the CachyOS wrapper, keep its existing command inside
the new prefix, for example `atk-session -- game-performance %command%`.
Keep environment assignments in the appropriate launcher field. Never blindly
rewrite a command line. Do not add a second GameMode request. Do not paste
these examples until the helper exists.

A short-lived helper owns one fixed, locally enrolled D-Bus name for the
child lifetime. ATK Control observes ownership. This does not require window
enumeration, reading game environments, launching ATK in each game, or an
externally callable hardware API. The [lease experiment](lease.py) tested
ownership and queueing only. See [backend contract](implementation.md#launcher-contract).

Begin with one shared rule. Later offer **Add exception → label → profile →
copy launch option**. A generated opaque ID can select a previously configured
local rule, e.g. `atk-session --rule r7 -- %command%`. The user selects the title
in the launcher. A normal desktop shortcut can use the same prefix. No need to
index libraries. A launcher that hands off to an existing process is ineligible
unless the launch option remains alive for the game. Include a removal guide
because uninstalling a helper can leave launch options pointing to a missing program.

## Launcher and sandbox combinations

| Launch environment | First choice | Verify or fall back |
|---|---|---|
| Native Steam, Linux title | Optional native prefix or existing GameMode request | Test actual title and final exit. Downloads, Big Picture and Steam itself never count. |
| Steam + Proton, including custom builds | Same prefix outside the compatibility command | Confirm prefix resolves in launch context. Do not match wineserver, pressure-vessel, proton or a particular EXE. Test anti-cheat, launchers and lingering children. |
| Steam Flatpak or Snap | Built-in GameMode request if observable, else manual | Host PATH and session-bus ownership are restricted. No automatic host-helper assumption. Test each sandbox independently. |
| Native Lutris | Command prefix, or its Feral GameMode option | Verify both Linux and Wine runners. Paired pre/post scripts can lose exit events on crashes. |
| Native Heroic | Wrapper configuration or GameMode integration | Check runner and child lifetime. Do not treat the library window as a game. |
| Bottles, Wine, emulators, itch.io, third-party launcher | Prefix the real long-running command when supported | Prefer built-in integration in sandboxes. Emulators may remain open between games. |
| Individual Flatpak title launched from host | Test a host prefix around `flatpak run APP_ID` | A single-instance app can return early. Use manual if detached. |
| Browser game, remote streaming, persistent client | Manual or a dedicated command whose lifetime was tested | Browser tabs and streams cannot be distinguished by the browser process. |
| Gamescope | Prefix the individual nested game command | A SteamOS or Bazzite gaming session can host many games and the shell. Never use the compositor lifetime. |

[Valve's Proton options](https://github.com/ValveSoftware/Proton#runtime-config-options),
[Steam Flatpak manifest](https://github.com/flathub/com.valvesoftware.Steam/blob/master/com.valvesoftware.Steam.yml),
[Lutris options](https://github.com/lutris/lutris/blob/master/lutris/sysoptions.py),
[Heroic GameMode](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/main/src/frontend/screens/Settings/components/GameMode.tsx),
[Heroic wrappers](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/main/src/frontend/screens/Settings/components/WrappersTable.tsx)
and [Gamescope](https://github.com/ValveSoftware/gamescope) inform this matrix.
Launcher settings and exact runtime packaging need end-to-end tests.

## GameMode

Read the [portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GameMode.html)
on the session bus at `org.freedesktop.portal.Desktop`,
`/org/freedesktop/portal/desktop`, interface `org.freedesktop.portal.GameMode`,
property `Active` (boolean). The [implementation](https://github.com/flatpak/xdg-desktop-portal/blob/main/desktop-portal/gamemode.c)
derives it from backend client count. A second game keeps it active. A
non-game request can too. The boolean cannot identify individual titles.
Never register ATK Control as a game, which would contaminate the signal.

[Feral's documentation](https://github.com/FeralInteractive/gamemode) describes
built-in integration and `gamemoderun %command%` on Steam where available.
GameMode can change system performance policy. Never install it or recommend
enabling it silently for mouse detection. Prefer the portal over a second
daemon-specific backend. If the user lacks the portal, use explicit sessions.

## Performance wrappers

The [CachyOS guide](https://wiki.cachyos.org/configuration/gaming/) and
[wrapper source](https://github.com/CachyOS/CachyOS-Settings/blob/master/usr/bin/game-performance)
explain the common Steam option `game-performance %command%`. On this host the
wrapper prefers powerprofilesctl, falls back to tlpctl, and runs the command
directly if performance is unavailable. An optional sleep inhibitor can be
disabled independently. No Feral registration is required.

Observe [Power Profiles](https://upower.pages.freedesktop.org/power-profiles-daemon/gdbus-org.freedesktop.UPower.PowerProfiles.html)
on the system bus at name/interface `org.freedesktop.UPower.PowerProfiles`,
path `/org/freedesktop/UPower/PowerProfiles`. Recompute from the complete
`ActiveProfileHolds` array (`aa{sv}`) on each property change. Match **both**
`Profile == performance` and exact reason `Launched with CachyOS game-performance utility`.
Treat malformed, lost or inaccessible data as unknown. ApplicationId can be
the first command argument, including a path or generic launcher. Never log it.

There is no reliable per-session owner in those three fields. Another user
or an unrelated client could supply the same reason. Revocation and daemon
restarts can end the hold before game exit. Use as a diagnostic suggestion on
shared machines. Prefer explicit sessions for automation. Never act on
`ActiveProfile`, CPU governor, scheduler, systemd-inhibit alone or the portal
[power saver boolean](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.PowerProfileMonitor.html).

[TuneD's PPD compatibility implementation](https://github.com/redhat-performance/tuned/blob/master/tuned/ppd/controller.py)
also describes holds, and [TLP's CLI](https://linrunner.de/tlp/usage/tlpctl.html)
offers a launch command. Do not infer compatible D-Bus signals from names or
CLI syntax. Probe and validate the exact fields and lifecycle.

## Flatpak is two independent boundaries

| Launcher | ATK Control | Proposed route |
|---|---|---|
| Host | Native or AppImage | Shared session bus if present, GameMode, optional validated hold, manual |
| Host | Flatpak | Host helper and ATK-owned name family tested with the released bundle. Portal also readable. Host helper must be installed separately. |
| Sandboxed | Host | Built-in GameMode if effective. Manual if the launcher cannot signal out. |
| Sandboxed | Flatpak | Test GameMode in both environments. Do not infer a shared bus just because both use Flatpak. |

[Flatpak policies](https://docs.flatpak.org/en/latest/sandbox-permissions.html)
filter names and isolate processes. No home access, host command execution,
unfiltered session bus or new system-bus grants for the default design.
A temporary system-bus permission test made PPD readable but also expands
the callable surface. Do not ship it. A Flatpak-only install cannot install a
host helper silently. AppImage paths and mounts can change. Advertise a helper
only via a stable user-managed executable path. Avoid suggesting launch commands
that rely on a temporary AppImage mount or running Flatpak inside Steam.

## Distribution and desktop validation plan

Run the same code everywhere. These are representative test targets and
failure modes, not promises about installed packages or preselected backends.

| Systems to validate | Environment to exercise | Pass condition |
|---|---|---|
| Arch, CachyOS, EndeavourOS, Manjaro | KDE Wayland and native Steam with/without performance wrapper | Detect explicit session even with no Feral service. A plain performance profile does nothing. |
| Ubuntu, Debian, Mint, Pop!_OS | GNOME, Cinnamon, COSMIC, Steam native and confined | Test user bus and portal separately, no requirement for an AppIndicator. |
| Fedora Workstation and KDE, Nobara | GNOME/KDE, TuneD compatibility and no power service | Same baseline behavior with different providers. No hold assumed. |
| Fedora Atomic, Bazzite, SteamOS | Desktop Flatpak versus Gamescope session | Recheck the running app, bus and receiver in each session. Desktop app lifetime does not carry over automatically. |
| openSUSE Tumbleweed and Leap | KDE/GNOME, systemd and power management variants | Identical behavior with PPD, TLP or neither. |
| NixOS | Declarative helper path and optional GameMode | Never hardcode /usr/bin for production. Validate the stable path after an upgrade. |
| Gentoo, Void, Alpine, minimal setups | OpenRC/runit, Xfce, X11, optional D-Bus | No systemd assumption. In-window manual controls even if tray or portal is absent. |
| Sway, Hyprland, other Wayland compositors | Partial portal implementations, no tray, XWayland apps | Switching focus has no effect. Missing interfaces are handled as unknown. |

Examples of packaging variability include [Debian GameMode](https://packages.debian.org/en/bookworm/gamemode),
[NixOS optional module](https://github.com/NixOS/nixpkgs/blob/master/nixos/modules/programs/gamemode.nix)
and [Bazzite gaming mode](https://docs.bazzite.gg/Handheld_and_HTPC_edition/Steam_Gaming_Mode/).
Check suspend, logout, display-server changes, multiple seats and multiple sessions
for the same account. A session bus can be shared by a user's logins. Disarm
automation where the active seat or device is ambiguous.

## Why avoid automatic scanning?

- The local Steam log contained many PID events per launch and an unmatched
  add in the captured sample. Rotation, format changes and unrelated titles
  make a text log unsuitable for hardware decisions. Do not request file access
  or read process environments. Steam metadata could help a future optional
  rule picker only with explicit permission.
- [systemd-run scopes](https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html)
  could mark explicitly launched groups. The user manager can report unit
  changes, but descendants may linger. They impose a systemd dependency and
  wider sandbox access for no clear advantage over an explicit session signal.
- [X11 active window](https://specifications.freedesktop.org/wm/latest-single/)
  and [Wayland toplevel metadata](https://wayland.app/protocols/ext-foreign-toplevel-list-v1)
  are different. Desktop extensions, KWin scripts and compositor sockets need
  ongoing maintenance, and focus is the wrong event for Alt+Tab.
- Fullscreen video, a GPU workload, a streaming call or a sleep inhibitor are
  plausible false positives. No polling of these signals in the background.
