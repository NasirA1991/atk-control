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
| Linked games | A local game ID points to a named profile | A link alone cannot prove a game is running | Manual or confirm a live match |
| Feral GameMode portal | At least one registered client | No title and possible non-game clients | Offer after start/stop test |
| Exact game-performance hold | A matching performance request exists | System-wide, untrusted reason, no UID | Optional advanced evidence, no unattended default |
| Steam process log | Steam added or retired a process for an AppID | Private format, stale processes, user data | Research only |
| systemd user scope | A deliberately grouped session or its descendants remain | Depends on user manager and wrapper, inherited children | Diagnostic alternative |
| Focus, fullscreen, GPU load, inhibitors, power state | Indirect activity | False matches and desktop-specific work | Reject as automatic triggers |

No distro ID branches, no process scan loop and no persistent companion daemon.
Offer a single selected trigger per device. Combining loosely correlated sources
with OR can strand the mouse in gaming mode. AND misses standalone launches.

## No new launch options

Leave the user's launch path untouched. The [library guide](library.md)
covers local title and icon sources, including manual addition. Provide an
in-app **Use now** action for every eligible profile. A previously configured
GameMode or game-performance signal may suggest a shared gaming profile.
It does not identify a linked title. Require consent and a working round trip
before using an established session signal for automatic bank switching.
If a game cannot be distinguished, offer a one-click choice or manual mode.
Never prompt repeatedly on focus changes.

### Steam and Proton pilot

A passive observer could suggest a profile while the user launches a linked
Steam title normally. Keep it opt-in and observation-only until proven.
Steam's [RunningAppID regression report](https://github.com/ValveSoftware/steam-for-linux/issues/9672)
illustrates why a registry key is a weak dependency.

1. Ask once before reading Steam activity. On native systems locate a readable
   Steam client logs directory. For confined apps respect both sandboxes.
   With permission use a [Gio file monitor](https://docs.gtk.org/gio/class.FileMonitor.html)
   on gameprocess_log.txt, starting at EOF. No historical prompts. Require
   native event delivery. Do not fall back to timer scans. On rotation,
   truncation, missing access, large gaps or changed grammar discard pending
   matches and require a fresh launch. Bound reads and buffer partial lines.
2. Filter to enrolled AppIDs. Keep a set of newly reported PIDs per AppID.
   Distinguish duplicates and overlapping sessions. Ignore numeric shortcuts
   that cannot be unambiguously matched. Do not infer ownership from an icon.
3. On a native same-user, same-PID-namespace system, evaluate a
   [pidfd](https://man7.org/linux/man-pages/man2/pidfd_open.2.html) only for
   a fresh candidate after validating owner, launch time, expected executable
   and association. The descriptor reports exit and prevents later PID reuse
   from hijacking a watch. It cannot validate a stale number at open time.
   Never signal processes, inspect environment blocks or read unrelated PIDs.
   A generic Wine or Proton process is insufficient. Skip PID correlation in
   mismatched namespaces. Use a bounded set of watches, no global scanning.
4. Present an explicit suggestion only after a plausible match. Conflicting
   game IDs, an orphaned helper, disagreeing exit evidence or lost service
   means unknown. If multiple games request different targets, ask once and
   keep the user's choice. Never switch on a log line alone. Treat IDs,
   executable names and timestamps as untrusted input.

The [offline study](lab.md) found disagreement in 7 of 45 running-list
removals under a tentative ID mapping. This rules out blind log-driven
writes. An end-to-end test with real titles is still required.

## Launcher and sandbox combinations

| Launch environment | First choice | Verify or fall back |
|---|---|---|
| Native Steam, Linux title | Linked AppID and launch suggestion or existing GameMode request | Test actual title and final exit. Downloads, Big Picture and Steam itself never count. |
| Steam + Proton, including custom builds | Same Steam AppID path as native | Do not match wineserver, pressure-vessel, proton or a particular EXE. Test anti-cheat, launchers and lingering children. |
| Steam Flatpak or Snap | Built-in GameMode request if observable, else manual | Host PATH and session-bus ownership are restricted. Test each sandbox independently. |
| Native Lutris | Exported game or existing GameMode | Verify both Linux and Wine runners. Paired pre/post scripts can lose exit events on crashes. |
| Native Heroic | Exported game or existing GameMode | Check runner and child lifetime. Do not treat the library window as a game. |
| Bottles, Wine, emulators, itch.io, third-party launcher | Choose the game or program once | Prefer built-in integration in sandboxes. Emulators may remain open between games. |
| Individual Flatpak title launched from host | Link the exact desktop entry | A single-instance app can return early. Use manual if detached. |
| Browser game, remote streaming, persistent client | Manual | Browser tabs and streams cannot be distinguished by the browser process. |
| Gamescope | Use a verified per-game signal | A SteamOS or Bazzite gaming session can host many games and the shell. Never use the compositor lifetime. |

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
daemon-specific backend. If the user lacks the portal, use a confirmed or manual switch.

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
shared machines. Keep this source advisory. Never act on
`ActiveProfile`, CPU governor, scheduler, systemd-inhibit alone or the portal
[power saver boolean](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.PowerProfileMonitor.html).

[TuneD's PPD compatibility implementation](https://github.com/redhat-performance/tuned/blob/master/tuned/ppd/controller.py)
also describes holds, and [TLP's CLI](https://linrunner.de/tlp/usage/tlpctl.html)
offers a launch command. Do not infer compatible D-Bus signals from names or
CLI syntax. Probe and validate the exact fields and lifecycle.

## Flatpak is two independent boundaries

| Launcher | ATK Control | Proposed route |
|---|---|---|
| Host | Native or AppImage | Linked titles, existing GameMode, optional hold suggestion, manual |
| Host | Flatpak | Use the portal or manual activation. File access must be explicitly granted. |
| Sandboxed | Host | Built-in GameMode if effective. Manual if the launcher cannot signal out. |
| Sandboxed | Flatpak | Test GameMode in both environments. Do not infer a shared bus just because both use Flatpak. |

[Flatpak policies](https://docs.flatpak.org/en/latest/sandbox-permissions.html)
filter names and isolate processes. No home access, host command execution,
unfiltered session bus or new system-bus grants for the default design.
A temporary system-bus permission test made PPD readable but also expands
the callable surface. Do not ship it. Keep manual switching available when
the configured source is inaccessible.

## Distribution and desktop validation plan

Run the same code everywhere. These are representative test targets and
failure modes, not promises about installed packages or preselected backends.

| Systems to validate | Environment to exercise | Pass condition |
|---|---|---|
| Arch, CachyOS, EndeavourOS, Manjaro | KDE Wayland and native Steam with/without performance wrapper | Manual links work without a Feral service. A plain performance profile does nothing. |
| Ubuntu, Debian, Mint, Pop!_OS | GNOME, Cinnamon, COSMIC, Steam native and confined | Test user bus and portal separately, no requirement for an AppIndicator. |
| Fedora Workstation and KDE, Nobara | GNOME/KDE, TuneD compatibility and no power service | Same baseline behavior with different providers. No hold assumed. |
| Fedora Atomic, Bazzite, SteamOS | Desktop Flatpak versus Gamescope session | Recheck the running app, bus and receiver in each session. Desktop app lifetime does not carry over automatically. |
| openSUSE Tumbleweed and Leap | KDE/GNOME, systemd and power management variants | Identical behavior with PPD, TLP or neither. |
| NixOS | Declarative application paths and optional GameMode | Never hardcode /usr/bin for production. Validate the stable path after an upgrade. |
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
  make text logs unsuitable as a sole authority for hardware changes.
- [systemd-run scopes](https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html)
  could mark explicitly launched groups. The user manager can report unit
  changes, but descendants may linger. They impose a systemd dependency and
  wider sandbox access and require a launch prefix.
- [X11 active window](https://specifications.freedesktop.org/wm/latest-single/)
  and [Wayland toplevel metadata](https://wayland.app/protocols/ext-foreign-toplevel-list-v1)
  are different. Desktop extensions, KWin scripts and compositor sockets need
  ongoing maintenance, and focus is the wrong event for Alt+Tab.
- Fullscreen video, a GPU workload, a streaming call or a sleep inhibitor are
  plausible false positives. No polling of these signals in the background.
