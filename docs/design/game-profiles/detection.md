# How to detect game sessions on Linux

[Proposal and GTK screens](README.md) · [Worker design](implementation.md)

## The useful signal

For a shared preset, the useful question is “Is any participating client
active?” The [GameMode portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GameMode.html)
exposes a read-only boolean. The [portal implementation](https://github.com/flatpak/xdg-desktop-portal/blob/main/desktop-portal/gamemode.c)
derives it from the backend client count being above zero. A second client
does not require a second switch. It conveys neither a title nor a Steam ID.
There is no way to exclude one title from this boolean while preserving other
simultaneous clients.

Use the session bus, service `org.freedesktop.portal.Desktop`, object
`/org/freedesktop/portal/desktop`, interface `org.freedesktop.portal.GameMode`,
property `Active`. Subscribe through [Gio.DBusProxy](https://docs.gtk.org/gio/class.DBusProxy.html)
using GLib's existing main context. Read the cached property after connecting,
deduplicate transitions, handle invalidation and watch the owner. Do not call
RegisterGame from ATK Control. It would become part of the signal it observes.

GameMode is an optional system performance tool. [Feral's documentation](https://github.com/FeralInteractive/gamemode#requesting-gamemode)
describes games with built-in requests and the wrapper. Enabling it can
change CPU policy and other settings according to the user's installation.
If someone wants only mouse changes, offer the manual session now and
explicit launcher rules later. Never install or activate GameMode for them.

## Launcher matrix

| Game launch | Recommended route | Important limitation |
|---|---|---|
| Native Steam, Linux build | Built-in request or Steam launch option `gamemoderun %command%` | Steam running or downloading is insufficient. Preserve existing launch options. |
| Native Steam, Windows build via Proton | Same Steam option when available. Test actual client lifetime through startup and exit | Wine helpers and launchers can outlive the game. Avoid matching proton, wineserver or an EXE name. |
| Steam as Flatpak | Use built-in support or a wrapper **present inside Steam's environment** and verify the portal changes | Installing a host executable alone does not put it inside Steam. Fall back to the tray if registration fails. |
| Lutris | Enable Feral GameMode for the game where offered. Later consider its command prefix | Avoid matching the long-lived launcher. Test Wine and native runners separately. |
| Heroic | Enable GameMode on Linux where available | Check the actual runner and packaging. Its switch alone is insufficient evidence. |
| Native executable, Wine, emulator or script | If available, launch with `gamemoderun ./game` or `gamemoderun wine Game.exe` | A launcher that forks or exits early can shorten or prolong the session. |
| Other Flatpak game | Prefer the game's own integration. A tested host wrapper around `flatpak run APP_ID` is a later option | A single-instance activation can return immediately. Never assume the wrapper owns the window. |
| No GameMode, incompatible launcher, cloud gaming in a browser | Manual start / end in ATK Control or tray | No invasive guessing. A browser process says nothing about which tab is active. |

The launcher setup is based on [Feral's usage guide](https://github.com/FeralInteractive/gamemode),
[Valve's Proton launch options](https://github.com/ValveSoftware/Proton#runtime-config-options),
[Lutris system options](https://github.com/lutris/lutris/blob/master/lutris/sysoptions.py)
and [Heroic's Linux GameMode control](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/main/src/frontend/screens/Settings/components/GameMode.tsx).
These are routes to validate, not claims that every packaged combination works.

## What Flatpak changes

There are two independent questions. Can the game register from *its*
environment? Can ATK Control observe the portal from *its* environment?
A successful host GameMode request can be visible to a sandboxed observer
without the observer enumerating host PIDs. A game sandbox still needs its
own working registration path.

[Flatpak's sandbox model](https://docs.flatpak.org/en/latest/sandbox-permissions.html)
isolates processes and filters D-Bus. Keep the [current manifest](../../../packaging/flatpak/io.github.atkcontrol.AtkControl.yml)
unchanged for the pilot. Do not add host process access, home access, an
unfiltered session bus, host commands or a background daemon. HID access does
not grant process visibility. The existing tray process must remain alive.
If the portal is absent or does not change during a test, offer manual mode.

## Individual games and other applications

Only add **Exceptions → Add application** if users need distinct targets.
Ask for a display name and an existing mouse profile. Generate a rule ID,
then show a copyable launcher prefix. Example of a **proposed, unimplemented**
native Steam option:

```text
atk-session --rule r7 -- %command%
```

The user chooses the title in Steam. The rule ID identifies their choice, so
Proton, language changes and executable renames do not affect matching. A
native app shortcut could use `atk-session --rule r8 -- /path/to/editor`.
A launcher prefix only works if it can resolve the helper. Do not insert
options automatically, overwrite existing ones or record environment variables.

For a later host pilot, keep the helper independent of GTK and HID. Execute
the original argument vector without a shell, forward signals, preserve exit
status, and always let the game run if the app is unavailable. Hold a unique
session D-Bus connection until the child exits. A narrow, opt-in interface
on the running app accepts only known rule IDs, binds each lease to its
unique sender and drops it when the sender vanishes. Validate callers and
bound event rates. A rule ID is not authentication. Other same-user software
can make requests, so require a separate security review before enabling
external triggers. Do not accept arbitrary commands, paths or hardware values.
Verify exit and crash handling, including a wrapper dying before its child.
Single-instance and detached launchers remain manual unless tested.

A native host helper might contact a Flatpak ATK app via its exported bus
name, subject to D-Bus policy. Test that independently. Sandboxed launchers
cannot be assumed to see a helper or talk to that name. Do not ship new
permissions to make this work. First release has no helper or remote API.

**Overlap policy.** Manual overrides always win. For a later rules edition,
prefer the newest active explicit rule over the shared preset, then the
shared preset over desktop. Capture the original state once. Coalesce
near-simultaneous signals, recompute on exit and restore only after the last
source ends. Keep one action kind per device to avoid mixing profile and
rate restoration. Avoid running two detection paths for a single title.

## Why avoid automatic scanning?

- A Steam library is a list of installations. A running launcher, overlay,
  compatibility prefix or generic Wine helper is poor evidence of play.
  Repeated process and environment inspection also collects unrelated data.
- X11 has [an active window property](https://specifications.freedesktop.org/wm/latest-single/).
  The [Wayland foreign toplevel list](https://wayland.app/protocols/ext-foreign-toplevel-list-v1)
  exposes window metadata where supported, without a universal active-game
  indicator. Compositor plugins, XWayland gaps and session permissions would
  substantially enlarge the test matrix. Alt+Tab should never churn profiles.
- Fullscreen video, GPU load, power profiles and presentation inhibitors
  have obvious false positives. A false positive here can remap mouse buttons.

## Evidence from this machine

On KDE, the host portal reported interface version 4 and Active false.
A device-free KDE Flatpak runtime also returned false from the same portal:

```bash
flatpak run --nodevice=all --command=sh org.kde.Platform//6.11 -c \
'gdbus call --session --dest org.freedesktop.portal.Desktop \
 --object-path /org/freedesktop/portal/desktop \
 --method org.freedesktop.DBus.Properties.Get org.freedesktop.portal.GameMode Active'
```

The host lacked a visible gamemoderun executable and the GameMode backend had
no session bus owner or activation entry. **Inactive does not prove readiness.**
The [observer](observe.py) reported unknown on an empty private bus. A
synthetic service on a separate private bus emitted false, true, true, false,
then lost ownership. Output was inactive → active → inactive → unknown.

The sandbox test established property access in that runtime only. The
packaged GNOME ATK Flatpak, actual title launches, active cross-sandbox
transitions, real mouse changes and battery savings remain untested.
