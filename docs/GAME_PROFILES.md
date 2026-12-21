# Game Profiles (Beta)

**Local names, a game library and guarded profile switching.** Game Profiles
keeps profile names, game entries, links and last-observed settings previews on
this computer. It can start a manual gaming session or, when you opt in to a
shared GameMode signal, switch to the selected profile and return to the
starting profile afterwards. On native installs it can also observe Steam
launch activity and suggest the profile linked to the running title; that
suggestion never switches the mouse by itself.

Game Profiles is available as a **Beta** page in the sidebar. Demo data is used
in these screenshots.

![Game Profiles page](screenshots/game-profiles.png)

## What stays local

| Data | Where it lives | Notes |
| --- | --- | --- |
| Profile names, game records, links, automation settings | `~/.config/atk-control/game-profiles.json` (or the XDG equivalent) | Written atomically with mode `0600`. Only hashed identity keys, never raw RF identifiers or `HID_UNIQ`. |
| Imported game icons | `~/.config/atk-control/game-icons/` | Copies of files you chose. The original launcher icon is not modified. |
| Last-observed profile settings | Inside the same local store | A snapshot of what was last seen. It is never replayed to the mouse. |
| Steam launch observation | Enabled per saved mouse in the same store | Off by default. Reads only Steam AppID/process identifiers while enabled; never stores command lines or a game history. |
| Unresolved session record | `~/.config/atk-control/game-session-recovery.json` | Private, atomic, and kept only while a session needs review. |

Names and links are **never written to the mouse**. The CLI displays a saved
name in `atkctl status` and when you change a profile, but the profile-selection
command itself still uses the onboard number.

## Set up

1. **Name the four profiles.** Open **Device**. The name fields under
   **Onboard profiles** are local labels. Clear a field and save to reset it to
   `Profile 1`–`Profile 4`. No mouse setting changes when you rename a profile.
2. **Build a local game library.** On **Game Profiles**, choose **Link games**
   for the selected target. **Add game manually** accepts a title, an optional
   shortcut/executable/ROM path and an optional PNG, JPEG or WebP icon.
   **Scan games** is available in a native install.
3. **Link games.** Check the games that belong to the selected profile. The
   page shows the links for the current target; links are local metadata and
   do not launch or modify a game.
4. **Choose the target.** The **Use profile** selector controls which profile
   the next manual or automatic session uses. A saved target is remembered per
   enrolled mouse. If no target has been saved, the page avoids the current
   profile: profile 2 when the current profile is 1, otherwise profile 1.
5. **Review settings.** **Mouse settings** shows the active profile live, and
   the target's last verified snapshot with its age. **SCOPE UNVERIFIED** is
   intentional: field-level storage has not been tested across two banks.
6. **Optional: observe Steam launches.** Turn on **Detect running Steam games**
   and accept the local notice. This is off by default and only suggests a
   profile; it never switches automatically. Linked titles show **launch
   detection** in the library, while other sources show **manual only**.

![Game library](screenshots/game-library.png)

![Profile settings preview](screenshots/game-preview.png)

## Sessions

### Manual Start and End

**Start gaming session** requests a guarded switch to the selected target. The
page locks the target while the session is starting, active or restoring.
**End and restore** returns to the profile that was active when the session
started.

![Manual gaming session active](screenshots/game-active.png)

A manual session is still available if you edit settings while it is active.
**End and restore** remains your explicit return action. A manual profile
change (from the app or the mouse's profile button) ends the session instead of
overwriting that choice.

### Detected Steam games — suggestion only

With **Detect running Steam games** on, a linked Steam title appears in a
small card while its launch is observed. **Use Competitive** (or the linked
profile's name) starts a manual session. If the selected profile differs,
**Start with** offers that alternative. Choose **End and restore** after
playing. Steam suggestions require a click. The separate GameMode switch can
still act on shared activity independently.

- With no linked Steam titles the observer stays idle. Consent belongs to the
  saved mouse that opened the prompt.
- The primary native source is Steam's local launch activity log. ATK Control
  starts at the end of the file, reads only new `AppID`/`PID` lines for linked
  Steam titles, and validates the named process's user, PID namespace and
  start time before displaying it. It does not store command lines, scan
  `/proc` broadly or signal processes.
- If the activity log is unavailable at startup, native ATK Control can use Steam's
  systemd user scopes. Scope names carry an AppID but not a title, and a scope
  can outlive or precede playable gameplay. Coverage varies by Steam launch
  path. ATK Control never opens Flatpak Steam logs or starts systemd services.
- Detected titles are checked against the current mouse's links. Two running
  games linked to different profiles are shown as a conflict and produce no
  one-click switch. A game linked to the already active profile has no switch
  action. Ambiguous or lost evidence never changes the mouse.
- Only launches observed after detection is enabled can suggest a session. A
  game already running when the source attaches is baseline and is ignored
  until it exits and launches again. Source loss, log rotation or an
  inaccessible log clears the suggestion; no automatic action follows it.
- Use **Detect running Steam games** off for manual-only operation. The
  `atkctl detect-games` diagnostic shows the same observations without opening
  a mouse. See the [manual test plan](GAME_PROFILES_TESTING.md).

### Automatic GameMode switching — opt in, default off

Turn on **Switch automatically with GameMode** if you want the selected target
during a GameMode session. The setting is per enrolled mouse, off by default,
and is stored in the same local file. The GameMode observer is started only
when this setting is on and a writable mouse is connected.

- **Shared signal, not game detection.** GameMode's portal exposes one boolean
  `Active` latch. It does not identify a game, a process or an owner. Any
  GameMode-enabled application can set it, including launchers or non-game
  tools. ATK Control therefore never claims title-specific automation.
- **No startup trigger.** An `Active` that is already true when the observer
  starts is ignored. A short stable inactive baseline is required first.
- A rising edge waits 1 second before switching. If GameMode becomes inactive
  again, the pending start is cancelled. Ending a game waits 5 seconds; a new
  GameMode session during that wait cancels the return.
- The starting profile is the profile that was actually active at the guarded
  start, not the selected target. The session ends only after the mouse
  confirms the target. Overlapping games are one continuous session.
- If the portal owner disappears, the version is unsupported, the property is
  invalidated, or the source cannot be confirmed, automatic switching pauses.
  An active session is moved to **review**; no automatic restore is attempted
  from stale evidence. Startup true, source loss and reconnect never produce a
  blind restore.
- Changing a device setting while an automatic session is owned cancels that
  session's automatic return. A manual session keeps its explicit End action.
- The switch and target are locked during an owned session. External changes
  are still handled defensively: disabling the rule requests a guarded return,
  and quitting an owned session asks before discarding that return.

### Crash recovery

A switch operator writes a private recovery record before changing the active
profile. If that record cannot be written, no automatic start is made.

On a later launch, if a record remains, **Previous gaming session** shows the
last known starting and target profiles, the current active profile and the
record's age. Nothing is restored automatically. **Review previous session**
rechecks the choices and asks before switching:

- restore only when the mouse still reports the target and the same saved
  mouse is active;
- clear the record without a switch if the starting profile is already active
  or the mouse has changed profile manually;
- refuse to apply a record that belongs to another saved mouse.

Record clearing is verified. A record that cannot be read is shown separately
and can only be dismissed after confirmation. The worker also refuses a new
start while an unresolved record exists.

![Previous gaming session](screenshots/game-recovery.png)

## Identity and compatibility

| Capability | Native | Flatpak | Requirements |
| --- | --- | --- | --- |
| Local names, links, library, previews, recovery | Yes | Yes | An enrolled saved mouse; no profile write required |
| Read-only profile data on a read-only mouse | Yes | Yes | The page warns and keeps previews available |
| Steam library inventory | Yes, on-demand | No host scan | Native: reads local `appmanifest_*.acf` and library folders. No Steam credentials or login database is read. |
| Exported desktop shortcuts | Yes, on-demand | No host scan | Native: game shortcuts only; known launcher IDs are filtered; absolute icons must validate. |
| RetroArch playlists | Yes, on-demand | No host scan | Native: local playlist entries only. |
| Manual game entries and file icons | Yes | Yes | File picker; icons are copied into the private store. |
| Manual profile switching | Yes | Yes | The model must expose a writable profile control. Read-only and telemetry-only devices cannot switch. |
| GameMode automatic switching | Yes, opt-in | Yes, opt-in | Requires a strong mouse identity and GameMode portal version 4 with a valid `Active` boolean. Default off. |
| Steam launch observation | Yes, opt-in | Unavailable | Native source is Steam's local activity log, with Steam user scopes as fallback. Only linked Steam titles are shown; detection only suggests a profile. |
| Title-specific automatic switching | Not implemented | Not implemented | GameMode has no title identity. Steam evidence is observation-only until real launch and exit tests cover the supported combinations. PPD holds and launcher logs are not used. |

Automatic GameMode sessions need a stable identity. For a wireless mouse, ATK
Control checks the RF pairing before switching and compares it again after the switch.
A receiver’s USB serial alone can follow the dongle across different mice.
For a wired mouse the app uses its HID unique identifier. If identification is
incomplete, confirm the mouse in **Device** for that connection and use manual
controls. A changed pairing interrupts the session and keeps unresolved
recovery data for review.

Opening Performance may read Ultra Long Range Mode. That check leaves gaming
sessions alone. Changing the switch is a manual edit and takes precedence over
an automatic return.

### Model support

Game Profiles does not add a new hardware support tier. Local organization works
for any mouse that can be enrolled locally. The switch button uses the same
profile capability and firmware information shown on **Device** and in
[the hardware guide](HARDWARE.md). No per-field storage scope has been proven
on the current firmware; the preview says so.

## Flatpak

No extra Flatpak permission or bus policy is added for Game Profiles. The
existing sandbox can reach `org.freedesktop.portal.Desktop` on the session bus;
the portal is queried read-only with `DO_NOT_AUTO_START`, so an absent portal is
not launched. This was verified against the portal v4 on the reference host,
including inside a test Flatpak with `--nodevice=all`; see
[the Flatpak verification record](audit/game-profiles-flatpak.md).
The host permissions for `--device=all` remain necessary for configuration.

A Flatpak cannot scan the host's launcher files or icon directories. Manual
entries, linked files chosen through the desktop file picker and the explicit
local store work; automatic library discovery is shown as unavailable. The
private store is inside the app's own configuration directory. Steam launch
observation is disabled there because the sandbox cannot read the host's
Steam activity log or user systemd manager; linked games remain manual.

## Limits and non-goals

- **No title automation.** A shared GameMode latch cannot say which game is
  running. Steam launch observation suggests a profile but never switches the
  mouse. No window-focus, launcher, PPD or historical-log heuristic is used.
- **No Power Profiles Daemon observer.** Its holds are system-wide and carry
  no title identity. The optional native Steam activity observer above is
  observation-only and never switches profiles.
- **No automatic return after lost evidence.** If the source or device is lost,
  the session stops and asks for review. It never replays an old mutation.
- **No automatic replay from snapshots.** Preview values are observations, not
  a field-level storage map or a restore button.
- **No launch.** Linking a game is local metadata; ATK Control does not start
  games from the library.
- **No cloud sync.** Names, games and links stay in the local user config. A
  reinstall or another computer starts empty.
- **No profile count expansion.** This feature uses the existing four onboard
  profile slots; it does not claim hardware support for more.
- **No launch of the GameMode portal.** The observer uses `DO_NOT_AUTO_START`
  and never calls `Set`. It only reads `version` and `Active` after subscribing
  to changes.

## Changes from the design study

The implementation follows the local-store, game-library, guarded-session and
recovery boundaries from the Game Profiles design and its independent review.
See the [design study](design/game-profiles/) and
[independent review](audit/game-profiles-review.md).
The review warned that GameMode is a shared client latch and cannot identify a
title; it recommended manual or suggestion-only control. The requested product
scope includes opt-in automatic switching, so automatic mode is limited to the
shared GameMode source, explicitly off by default, warned in the UI and never
extended to title-dependent heuristics. Manual Start/End, stable-baseline
settling, source-loss review and the private recovery record are included.

## Testing

See [the Game Profiles manual test plan](GAME_PROFILES_TESTING.md). The local
code paths are covered by the unit suite, a private-session-bus fake GameMode
portal test, the full demo GTK screenshot harness and the UI smoke test. No
physical mouse was written for this branch's automated checks.
