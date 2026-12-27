# Game Profiles (Beta)

Use one mouse slot for everyday work and another for games. ATK Control can
offer a switch, switch automatically for supported games, or leave everything
manual. Detection starts **off**. Keep ATK Control running while you play.
You can minimize it to the tray.

[First setup](#set-up) · [Default and exceptions](#default-gaming-profile) · [Detection support](#game-detection) · [Recovery](#crash-recovery) · [Troubleshooting](#troubleshooting) · [Flatpak](#flatpak) · [Privacy](#what-stays-local)

<img src="screenshots/game-profiles.png" width="800" alt="Everyday is active on slot 2. Amber Summit is running and ATK Control offers to use Competitive on slot 1.">

*Here the mouse stays on Everyday until you click **Use Competitive**.
The screenshots use the real GTK interface with a simulated mouse and fictional games.*

## Set up

### 1. Pick your everyday and gaming slots

Open **Game Profiles**. The highlighted tile is the active slot.
**Clicking another tile switches the mouse immediately.** If you only want
to see which games use a slot, use [All profiles](#find-games-by-profile).

1. Choose the slot you want to use for games. Set its DPI, polling rate and buttons on the usual pages.
2. Under **Profile options → Onboard profiles**, click **View or rename**. Give it a name such as **Competitive** and click **Save name**. Clear the name to restore the numbered label.
3. Switch back to your everyday slot. The example uses **2 · Everyday** for work and **1 · Competitive** for gaming. Any supported slot can be your starting slot.

<img src="screenshots/game-preview.png" width="520" alt="Competitive profile preview with Save name, last observed DPI, report rate, sensor and button settings.">

The active slot shows live readings. Other slots show the most recent readings
ATK Control saw. Some settings may be shared across slots on your firmware.
A preview cannot restore settings.

**Asked to choose a setup?** A setup holds names, game links and preferences
saved on this computer. Open **Choose setup…** and compare the example games
and **Details**. Select the matching record and choose **Use for this connection**.
For a different mouse, choose **New empty setup**. On first use you may see
**Set up profiles** instead. These choices leave onboard settings and previous
records intact. A setup with automation enabled can resume monitoring when eligible.

### 2. Add a game and assign a profile

On a native installation, click **Scan for games**. Find a title, then choose
its slot from the menu on that game's row. This saves the assignment locally.
Launch the game from your usual launcher.

<img src="screenshots/game-library.png" width="760" alt="Five games from different launchers with a separate profile menu and pencil button on every row.">

**Missing a game?** Click **Add game**. Enter a name, optionally choose a game
file or ROM and an icon, then save. For an existing entry, click the pencil.
Select the game's own executable if possible. A name alone is enough to organize
a game, but cannot identify a running process.

<img src="screenshots/game-add.png" width="480" alt="Add game dialog with a name field, optional executable or ROM, and icon picker.">

### 3. Choose what happens at launch

Under **When a linked game starts**, choose **Ask me** to try a suggestion
first. Accept the local detection prompt, then start a linked game. To automate
supported titles, select **Switch** and confirm **Enable switching**.
Choose **Do nothing** to stop linked-game monitoring. The separate GameMode
option has its own switch.

For a first test, start on Everyday and launch a linked Steam game assigned
to Competitive. In **Switch** mode, check the active tile, exit the game
and allow about five seconds after the last detected linked game closes.
You should return to the slot you started on. Starting on a different slot
changes where you return. Alt-Tab has no effect.

### Default gaming profile

Want one profile for most games and a few exceptions? Open **Profile options**
and set **Default gaming profile** to **1 · Competitive**. New library entries
will follow it for this setup. The default applies to games in your library.
It cannot identify an unknown game or enable detection by itself.

<img src="screenshots/game-default.png" width="372" alt="Default profile confirmation with an unchecked option to include three existing unlinked games.">

When first enabling a default, check **Also include existing unlinked games**
if you want to include those games too. Click **Apply**. Specific assignments
survive. You can then choose a different value on any game row.

| Choice on the game row | If you later change the default |
| --- | --- |
| **Default · Competitive** | Follows the new default. |
| **1 · Competitive** | Stays on slot 1, even when the default moves. |
| **3 · Adventure** | Continues to use its own slot 3 assignment. |
| **Keep current** | Remains excluded from linked-game switching. |

Turning the default off unlinks its followers. Specific assignments remain.
With the default off, use **Not linked** to remove a specific assignment.

<img src="screenshots/game-options.png" width="760" alt="Expanded Profile options and a library with explicit assignments, Default, and Keep current.">

**Gaming slot** controls manual sessions and shared GameMode switching.
**Default gaming profile** controls assignment of library entries. These
selectors can point to different slots.

### Find games by profile

Choose a slot under **All profiles** to show both direct assignments and games
following that slot through the default. **Not linked** includes games set to
**Keep current**. Combine the filter with **All sources** and a title search.
Filtering leaves the mouse alone. Reassigning a game can remove it from the
filtered list immediately. Clear the search and reset both menus to see all games.

<img src="screenshots/game-filter.png" width="760" alt="Competitive filter showing two direct assignments and one game following the default.">

### Moving a game

Run **Scan for games** after moving an installation. A complete scan can
reconcile one missing Steam installation with one current installation
sharing its App ID. Custom names, icons and assignments follow a clear match.
If both copies exist, assignments conflict or a linked executable changes,
check the rows yourself. ATK Control avoids guessing from a shared title.
Verify a replacement executable with the pencil button before removing
a stale row. Removing a library entry leaves the installed game intact.

### Find games by launcher or store

**All sources** appears when the library has several categories. An Epic game
installed through Heroic may appear under **Heroic** and **Epic Games Store**.
Both filters refer to one assignment. The source label tells you where the
scanner found a game. Check [detection support](#game-detection) separately.

## Sessions

### Manual session and GameMode

Choose a **Gaming slot**, then **Start gaming session**. This temporarily
switches to that slot without requiring a game link or launch detection.
The target is locked during the session.

<img src="screenshots/game-active.png" width="760" alt="Gaming session on Competitive with Keep Slot 1 and End and restore Slot 2.">

- **End and restore Slot 2** switches back to the actual starting slot.
- **Keep Slot 1** ends the session and leaves the mouse on Competitive. No further switch is sent.
- A manual profile change takes priority over automatic restoration. Editing a setting during an automatic session cancels its return. In a manual session you can still use **End and restore** after editing settings.


## Game detection

| When a linked game starts | What happens |
| --- | --- |
| Do nothing | Start and end sessions yourself. No linked game monitoring. |
| Ask me | Choose **Use Competitive** to start a session. Choose **End and restore** when finished. |
| Switch | Enable this mode for your setup. An eligible launch selects the linked profile. The last linked game exiting starts a five-second wait before restoring the previous profile. |

**Steam** detection in the native app checks the standard Steam log locations
first, then Snap Steam. It watches the first log file it finds. This includes
Proton titles when Steam reports their processes. A bounded tail (the last 1 MiB) of the activity log
seeds the already-running baseline, so titles present in that tail are
ignored as pre-existing. If the log is unavailable when detection starts,
ATK Control falls back to systemd scopes, which can only suggest a profile.
Restart the app after Steam has created its activity log to retry automatic
detection. The Steam-only diagnostic is `atkctl detect-games`. Proton games can qualify through Steam activity even though direct Wine file matches only offer suggestions.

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
user, so check the selected profile before choosing **Start gaming session**. Choose **End and restore** when you finish. A shared suggestion never switches the mouse on
its own. See [Linux gaming signals](research/linux-gaming-signals.md).

<img src="screenshots/game-hint.png" width="740" alt="Demo showing an optional Competitive profile suggestion from game-performance">

### Automatic GameMode switching — opt in, default off

Choose a **Gaming slot**, open **Profile options**, then
turn on **Start automatically with GameMode** to use that profile
during a GameMode session. The setting is per enrolled mouse, off by default,
and is stored in the same local file. The GameMode observer is started only
when this setting is on and a writable mouse is connected.

- **Shared activity.** GameMode's portal exposes one boolean
  `Active` latch. It does not identify a game, a process or an owner. Any
  GameMode-enabled application can set it, including launchers or non-game
  tools. This option uses a single target and cannot run alongside automatic linked-game switching.
- **No startup trigger.** An `Active` that is already true when the observer
  starts is ignored. A short stable inactive baseline is required first.
- A rising edge waits 1 second before switching. If GameMode becomes inactive
  again, the pending start is cancelled. Ending a game waits 5 seconds; a new
  GameMode session during that wait cancels the return.
- The starting profile is the profile that was actually active at the guarded
  start, not the selected target. The switch takes effect after the mouse confirms the target. Overlapping games are one continuous session.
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

ATK Control writes a private recovery record before changing the active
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

<img src="screenshots/game-recovery-review.png" width="302" alt="Review previous session with choices to keep the current slot, restore Competitive or cancel.">

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| **Switch** is unavailable | Wake the mouse and check **Device** for profile support. A receiver alone cannot establish a unique mouse identity. Try a manual session if the connection lacks a stable ID. |
| The game appears but never switches | Check the row assignment and detection mode. Launch after ATK Control is running. For Steam, restart ATK Control if Steam created its log after monitoring began. For another launcher, select the game file with the pencil. |
| Two running games want different slots | Use **Find games** to check their assignments. Conflicting targets prevent a new automatic switch. An existing session retains its slot until the linked games close. |
| No return after exiting | Check for a second linked game, a still-running helper, a manual edit or an interrupted session. If a review appears, check the current slot before restoring. |
| A game disappeared after editing | Clear the search and reset **All profiles** and **All sources**. A moved or unavailable game may also be marked **Not found in last scan**. |
| My saved names are missing | Reconnect the original receiver or cable and check the selected local setup. Separate connections can have separate records. |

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

## Identity and compatibility

| Capability | Native | Flatpak | Requirements |
| --- | --- | --- | --- |
| Local names, links, library, previews, recovery | Yes | Yes | An enrolled saved mouse; no profile write required |
| Read-only profile data on a read-only mouse | Yes | Yes | The page warns and keeps previews available |
| Steam library inventory | Yes, on-demand | No host scan | Native: reads local manifests, library folders and direct shortcuts in `shortcuts.vdf`. No Steam credentials or login database is read. |
| Other launcher records | Yes, on demand | No host scan | Local installation metadata can supply a title, icon and game path. Readers cover Heroic, Legendary, Lutris, Faugus, Bottles, Prism Launcher, Minigalaxy and Epic. |
| Exported desktop shortcuts | Yes, on-demand | No host scan | Native: game shortcuts only; known launcher IDs are filtered; absolute icons must validate. |
| RetroArch playlists | Yes, on-demand | No host scan | Native: local ROM files or existing ZIP and 7z containers. The scanner skips missing files. |
| RPCS3 mappings | Yes, on-demand | No host scan | Native: `games.yml` title IDs to existing game directories. Titles come from `PARAM.SFO` or the directory name. |
| Manual game entries and file icons | Yes | Yes | File picker; icons are copied into the private store. |
| Manual profile switching | Yes | Yes | The model must expose a writable profile control. Read-only and telemetry-only devices cannot switch. |
| GameMode automatic switching | Yes, opt-in | Yes, opt-in | Requires a strong mouse identity and GameMode portal version 4 with a valid `Active` boolean. Default off. |
| Steam launch observation | Yes, opt-in | Unavailable | Native source is Steam's local activity log, with a bounded startup-tail baseline and Steam user scopes as fallback. Only linked Steam titles are shown. |
| Linked game switching | Yes, opt-in | Unavailable | Steam process activity or an exact native executable path. |

Automatic sessions need a stable identity. For a wireless mouse, ATK
Control checks the RF pairing before switching and compares it again after the switch.
A receiver’s USB serial alone can follow the dongle across different mice.
For a wired mouse the app uses its HID unique identifier. If identification is
incomplete, confirm the mouse in **Game Profiles** for that connection and use manual
controls. A changed pairing interrupts the session and keeps unresolved
recovery data for review.

Setup choices show the first customized slot name, creation time and
link count. Preview a choice to see its slot names and up to eight game links.
With several candidates, **Change…** lets you reconsider your selection.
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
- **No cloud sync.** Names, games and links stay in the local user config. A new computer starts empty. Reinstalling may retain your existing configuration.
- **No profile count expansion.** This feature uses the existing four onboard
  profile slots; it does not claim hardware support for more.
- **Bounded local library.** The profile file keeps at most 20 000 games and
  8 MiB. Games that also store a launch file path are larger, so a very large
  mixed library can reach the file-size bound first. A scan that would exceed
  either bound is rejected with an explanation and leaves the saved library
  unchanged.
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
