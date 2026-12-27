# Game Profiles (Beta)

Each game can use one of your mouse’s onboard profiles. Several games can
share a profile. Choose whether to switch yourself, get a suggestion or switch
automatically when a supported game starts. Detection is off by default.

Game Profiles is available as a **Beta** page in the sidebar. Demo data is used
in these screenshots.

![Game Profiles page](screenshots/game-profiles.png)

## What stays local

| Data | Where it lives | Notes |
| --- | --- | --- |
| Profile names, game records, links, automation settings | `~/.config/atk-control/game-profiles.json` (or the XDG equivalent) | Written atomically with mode `0600`. Only hashed identity keys, never raw RF identifiers or `HID_UNIQ`. |
| Imported game icons | `~/.config/atk-control/game-icons/` | Copies of files you chose. The original launcher icon is not modified. |
| Last-observed profile settings | Inside the same local store | A snapshot of what was last seen. It is never replayed to the mouse. |
| Game detection | Chosen per saved mouse | Reads local activity only with consent. No command lines or play history are stored. |
| Unresolved session record | `~/.config/atk-control/game-session-recovery.json` | Private, atomic, and kept only while a session needs review. |

Names and links are **never written to the mouse**. The CLI displays a saved
name in `atkctl status` and when you change a profile, but the profile-selection
command itself still uses the onboard number.

## Set up

1. Open **Game Profiles**. ATK Control recognizes a unique mouse automatically. If prompted, choose **Set up profiles** for first use. For a returning mouse, open **Choose setup…**, preview the linked games and choose **Use for this connection**. Choose **New empty setup** for a different mouse to keep its names and links separate. Neither choice changes onboard settings or erases earlier records.
2. Choose **Scan for games** on a native installation or **Add game** to select a file. Scroll through the library, search by title or use **All sources** to filter by launcher or store.
3. Pick **Profile 1** through **Profile 4** beside a game. This saves the link locally and leaves your active profile alone. Choose **Not linked** or **Keep current** to remove the link.
4. Choose **When a linked game starts** to control switching. Detection is optional.

Click a slot at the top of **Game Profiles** to switch immediately. You can also click **Onboard profile** on **Overview**. Selecting a different profile switches the mouse. Adjust DPI, buttons or performance there using the usual pages. Switch back to your everyday profile when finished.

To see a preview or rename a slot, open **Profile options**, expand **Onboard profiles** and select **View or rename**. An empty name restores the default label. Renaming keeps all game links. The active profile shows live readings. Other slots show the most recent readings available.

### Find games by profile

Open **All profiles** beside the search box and choose a slot such as **3 · Casual**.
The list includes games that use that slot through the default gaming profile.
Choose **Not linked** to find games that leave the current slot unchanged.
You can combine both filters with a title search. Filtering never switches the mouse.
Changing a game’s assignment immediately removes it from a filter it no longer matches.

### Default gaming profile

Open **Profile options** and choose **Default gaming profile** to assign a slot to games newly added to
the shared library for this setup. Existing unlinked games stay unlinked
unless you check the box in the confirmation dialog. Explicit assignments
stay in place. This action never enables detection or automatic switching.

For each game, choose **Default** to follow that slot, a specific profile to
override it, or **Keep current** to leave the mouse alone for that game.
Rescanning keeps exclusions. Turning the default off unlinks games following
it. Games with specific profiles keep those links.

The default applies only to library entries. Detection still depends on
the launch evidence listed below. A manual session and GameMode use the
separate **Gaming slot** selection. A shared GameMode signal cannot identify
or exclude an individual game.

### Moving a game

After moving a Steam game, run **Scan for games** again. A complete scan combines one missing installation and one current installation with the same Steam App ID. Your links, custom name and icon follow the game. Separate installs, conflicting assignments and games identified only by title stay separate. Manual entries are left alone.

### Find games by launcher or store

The filter appears when your library has several categories. Steam games stay together whether they use Proton or run natively. Faugus, Heroic, Lutris, Bottles, emulators and manual entries have their own labels.

An Epic game installed with Heroic appears under both **Heroic** and **Epic Games Store**. Both views share one assignment. Rescan an older library to pick up new store labels.

The scanner uses local metadata, including [Heroic shortcut runners](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/issues/3836) and [Lutris services](https://github.com/lutris/lutris/tree/master/lutris/services). For example, a Lutris game can also appear under **EA app**, **Ubisoft Connect** or **Battle.net** when Lutris identifies the service. A store label does not imply that ATK Control can scan the Windows client directly or automatically detect the game at launch.

![Game library](screenshots/game-library.png)

![Profile settings preview](screenshots/game-preview.png)

## Sessions

### Manual session and GameMode

For a one-off switch without linking a game, choose a profile under **Gaming slot** and click **Start gaming session**. The page locks the target while the session is starting, active or restoring.
**End and restore** returns to the profile that was active when the session
started. **Keep Slot** ends the session without changing slots.

![Choosing a temporary profile](screenshots/game-temporary.png)

![Current session](screenshots/game-active.png)

A manual session is still available if you edit settings while it is active.
**End and restore** remains your explicit return action. A manual profile
change (from the app or the mouse's profile button) ends the session instead of
overwriting that choice.

### Game detection

| When a linked game starts | What happens |
| --- | --- |
| Do nothing | Start and end sessions yourself. No linked game monitoring. |
| Ask me | Choose **Use <profile>** to start a session. Choose **End and restore** when finished. |
| Switch | Confirm once per mouse. An eligible launch selects the linked profile. The last linked game exiting starts a five-second wait before restoring the previous profile. |

**Steam** detection in the native app checks the standard Steam log locations
first, then Snap Steam. It watches the first log file it finds. This includes
Proton titles when Steam reports their processes. A bounded tail (the last 1 MiB) of the activity log
seeds the already-running baseline, so titles present in that tail are
ignored as pre-existing. If the log is unavailable when detection starts,
ATK Control falls back to systemd scopes, which can only suggest a profile.
Restart the app after Steam has created its activity log to retry automatic
detection. The Steam-only diagnostic is `atkctl detect-games`. Real Steam and
Proton launches still need to be exercised in the release test pass.

**Other launchers.** The native scan checks local records for Heroic,
Legendary, Faugus, Lutris, Bottles, Prism Launcher, Minigalaxy and Epic Games
Launcher. It also reads exported game shortcuts, RetroArch playlists and
RPCS3 `games.yml` mappings.
Epic manifests are checked under `WINEPREFIX` or the default `~/.wine`.
Custom installations and unsupported metadata formats can be missed.
For non-Steam games added to Steam, **Scan for games** reads local
`shortcuts.vdf` files on demand. A visible shortcut pointing directly to
an existing game file appears under **Steam shortcut**. When another
launcher already lists that exact path, use its existing row. The scanner
ignores launch options, missing targets and known shared launchers. Use
**Add game** if the shortcut relies on a wrapper.

A shortcut uses the same file detection as a manually added game. A matching
native executable can trigger automatic switching with consent. Windows
executables and ROMs can only suggest a switch when a match is visible.
A Steam shortcut ID alone never triggers a switch.

A launcher can list a game without revealing when it runs. Once detection is
on and the game is linked to a profile, its row may say **Choose a game file**;
use its pencil button to select the game's executable or ROM. A shared launcher
such as Java cannot identify a specific game. Use a manual session if the
launcher hides the path.

Some selected files cannot be tied back to a process: AppImage bundles
re-execute their mounted payload and shebang scripts run through an
interpreter. ATK Control keeps them for naming, icons and manual sessions, but
labels them **Manual switching only** instead of promising automatic detection.
Renamed AppImages are recognised by their embedded runtime magic. A missing
or non-file selection is labelled **File not found**.

Scans run on request. ATK Control never runs shortcut commands or downloads
artwork. When no suitable local icon is available, the game shows initials.
If a scanned entry disappears, it is marked **Not found in last scan** without
removing it or its profile assignments. A launcher-derived file path is
refreshed on a later scan only while the entry is unlinked and you have not
chosen or cleared a file yourself.
See the [launcher research](research/launchers.md) for file formats and limits.

| Evidence | Suggest | Automatic |
| --- | --- | --- |
| Linked Steam AppID with validated activity log process | Yes | Yes |
| Native executable matching the selected path | Yes | Yes |
| Exact Wine file argument, including a Z-drive path | Yes | No |
| Exact ROM argument in a recognized emulator | Yes | No |
| Steam systemd scope | Yes | No |
| AppImage, shebang script, wrapper, launcher ID alone, hidden process, unresolvable Wine drive, or missing path | Manual | No |

Only native installs monitor linked games. With Steam links alone the observer
is event-driven. Linking game files with permission adds a background check
every four seconds for your own processes. It compares executable paths and
checks arguments for known Wine and emulator runners. No additional launch
options are needed. Matching resolves symlinked executable paths. Short
launches and games that hide their file can be missed.

Automatic switching requires a uniquely identified, writable mouse. The
observer waits for three seconds of inactivity before arming and one second
before starting a session. Existing games at startup are ignored. Conflicting
profiles prevent a new switch. An active session keeps its profile until all
observed linked games close. If evidence is lost, review the interrupted session.
If the Steam activity-log source was unavailable and the scope fallback is
active, Steam links can only suggest profiles until the app restarts.
A linked native executable can still switch profiles automatically.
See the [manual test plan](GAME_PROFILES_TESTING.md).

### Other gaming tools

Keep your existing launch options. On a native install, **Ask me**
and **Switch** can show a suggestion for an unidentified game
while this page is open. ATK Control recognizes GameMode activity, a matching
CachyOS `game-performance` request and compatible falcond reports on PikaOS
or Nobara. If you previously allowed Steam only, choose **Include game files**.
Earlier game-file users can choose **Include other games**.

A linked game takes priority. A shared signal can come from another app or
user, so check the selected profile before choosing **Use <profile>**. Choose **End and restore** when you finish. A shared suggestion never switches the mouse on
its own. See [Linux gaming signals](research/linux-gaming-signals.md).

<img src="screenshots/game-hint.png" width="740" alt="Demo showing an optional Competitive profile suggestion from game-performance">

### Automatic GameMode switching — opt in, default off

Choose a **Gaming slot**, open **Profile options**, then
turn on **Start automatically with GameMode** to use that profile
during a GameMode session. The setting is per enrolled mouse, off by default,
and is stored in the same local file. The GameMode observer is started only
when this setting is on and a writable mouse is connected.

- **Shared signal, not game detection.** GameMode's portal exposes one boolean
  `Active` latch. It does not identify a game, a process or an owner. Any
  GameMode-enabled application can set it, including launchers or non-game
  tools. This option uses a single target and cannot run alongside automatic linked-game switching.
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
| Other launcher records | Yes, on demand | No host scan | Local installation metadata can supply a title, icon and game path. Readers cover Heroic, Legendary, Lutris, Faugus, Bottles, Prism Launcher, Minigalaxy and Epic. |
| Exported desktop shortcuts | Yes, on-demand | No host scan | Native: game shortcuts only; known launcher IDs are filtered; absolute icons must validate. |
| RetroArch playlists | Yes, on-demand | No host scan | Native: local ROM files or existing ZIP and 7z containers. The scanner skips missing files. |
| RPCS3 mappings | Yes, on-demand | No host scan | Native: `games.yml` title IDs to existing game directories. Titles come from `PARAM.SFO` or the directory name. |
| Manual game entries and file icons | Yes | Yes | File picker; icons are copied into the private store. |
| Manual profile switching | Yes | Yes | The model must expose a writable profile control. Read-only and telemetry-only devices cannot switch. |
| GameMode automatic switching | Yes, opt-in | Yes, opt-in | Requires a strong mouse identity and GameMode portal version 4 with a valid `Active` boolean. Default off. |
| Steam launch observation | Yes, opt-in | Unavailable | Native source is Steam's local activity log, with a bounded startup-tail baseline and Steam user scopes as fallback. Only linked Steam titles are shown. |
| Linked game switching | Yes, opt-in | Unavailable | Steam process activity or an exact native executable path. |

The automated evidence for this table uses synthetic mouse states, Steam logs
and scopes, and a fake GameMode portal on a private session bus. Real Steam
Linux, Proton, non-Steam shortcut and packaged-Flatpak GameMode launch
transitions still need the final owner test pass.

Automatic sessions need a stable identity. For a wireless mouse, ATK
Control checks the RF pairing before switching and compares it again after the switch.
A receiver’s USB serial alone can follow the dongle across different mice.
For a wired mouse the app uses its HID unique identifier. If identification is
incomplete, confirm the mouse in **Game Profiles** for that connection and use manual
controls. A changed pairing interrupts the session and keeps unresolved
recovery data for review.

Setup choices show the first customized slot name, creation time and
link count. Preview a choice to see its slot names and up to six game links.
With several candidates, **Change setup** lets you reconsider your selection.
Without a reliable pairing ID, choose the setup again after reconnecting.
Changing onboard slots alone keeps the confirmed setup.

Names, game links and snapshots are stored for a specific connection
identity. A wireless receiver paired with the mouse, a wired HID connection
and a different receiver are separate local records. If your links disappear after changing connections, try your original receiver.

Opening Performance may read Ultra Long Range Mode. That check leaves gaming
sessions alone. Changing the switch is a manual edit and takes precedence over
an automatic return.

### Model support

Game Profiles does not add a new hardware support tier. Local organization works
for any mouse that can be enrolled locally. The switch button uses the same
profile capability and firmware information shown on **Device** and in
[the hardware guide](HARDWARE.md). No per-field storage scope has been proven
on the current firmware; the preview warns that some settings may be shared.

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

- **No focus tracking.** Switching follows launches and exits. Alt-Tab leaves the active session alone.
- **Power presets.** Manually selecting Performance does not trigger a suggestion or a switch.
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
The original review highlighted that GameMode cannot identify individual
titles. The app separates its shared-profile option from automatic linked-game
sessions. Both require explicit opt-in and use the same recovery checks.
Additional shared hints only offer a manual session.

## Testing

See [the Game Profiles manual test plan](GAME_PROFILES_TESTING.md). The local
code paths are covered by the unit suite, a private-session-bus fake GameMode
portal test, the full demo GTK screenshot harness and the UI smoke test. No
physical mouse was written for the automated checks.
