# Game Profiles — manual test plan

Game Profiles is implemented and checked in this candidate with simulated devices,
a fake GameMode portal on a private session bus, and demo GTK runs. **No
physical mouse has been switched or written for these checks.**

The already-run sandbox checks are recorded in
[the Flatpak verification](audit/game-profiles-flatpak.md).

Anything below that changes a mouse profile or setting requires the owner's
explicit approval for that test. A profile switch is a write even when the
desired value is the one that was already active in the session. Never bypass
another process's vendor lock, and keep another input device available.

## Before a controlled test

- Get approval for the exact model, firmware, link, starting profile, target
  profile and test scope.
- Record the model, firmware, receiver/cable, active profile, all four profile
  names, DPI stages, polling rate and any setting you intend to exercise.
- Quit other ATK Control instances and `atkctl watch` sessions. Confirm the
  safety lock is not held by an unrelated process.
- Use a fresh local config for the test if possible, or record the local store
  and recovery record first. Do not test profile-bank scope on a configuration
  you cannot restore.
- Use a disposable or backed-up profile scope, and keep a known way to switch
  back by the mouse's own button and by the app.

## A. Local-only checks — no mouse settings are written

These can be run without switching a physical profile.

- [ ] A strong-identity mouse is enrolled automatically. Naming profiles on
  **Device** updates the sidebar, tray and `atkctl status` without a device
  write. A clear field resets only the local name.
- [ ] Two identical weak-identity mice do not silently share names or links.
  Confirm each saved mouse for the current connection and verify the selection
  on reconnect.
- [ ] Add a manual game with a title, executable path and PNG, JPEG and WebP
  icons. Confirm the icon is copied into the private store and the source file
  is untouched. Clear the icon and confirm the fallback avatar.
- [ ] Assign two games to one profile, move one and choose **No profile**
  for the other. Restart and verify both choices. Changing the manual
  session target must leave those assignments unchanged.
- [ ] Search/filter the library, remove a local game, and verify profile links
  to that game are removed without touching the game or launcher files.
- [ ] Native install: scan on demand and compare discovered Steam entries,
  launcher records, exported shortcuts and RetroArch playlists with the files you expect. Confirm
  no credentials or login databases are read.
- [ ] Flatpak: **Scan for games** is unavailable; manual entries, file-picker icons
  and linking work without extra filesystem permission.
- [ ] Preview each profile: the active one is live; another profile shows its
  last snapshot with age and the warning that some settings may be shared across
  profiles. Nothing is written when you open a preview.
- [ ] The page, tray and window follow a profile rename without a device write.

## B. Manual sessions — controlled writes

Run only with the owner's approval.

- [ ] Start from profile 1, select a target other than 1, use **Start
  session**. Confirm the mouse and UI report the target, the session is
  active, and the starting profile is recorded as 1.
- [ ] While the manual session is active, change a normal setting in **DPI** or
  **Performance**. Confirm the manual session still offers **End and restore**.
- [ ] Use a manual profile-button switch to a third profile. Confirm the
  session ends without overwriting the manual switch and the previous-session
  record is cleared.
- [ ] Return to a fresh manual session and use **End and restore**. Confirm a
  readback of the starting profile. Reconfirm after reconnect/power cycle.
- [ ] Repeat with a second target. Confirm the session ends when the target is
  already the starting profile; no write or restore obligation is claimed.
- [ ] Open **Device**, change a setting while a manual session is active, then
  end it. The explicit End should still restore the starting profile.

## C. Steam launch observation — suggestions and linked automatic sessions

Observation itself writes no mouse settings. Choosing **Use <profile>** starts an
approved manual session from section B, so treat that action as a write.
Automatic linked-game switching writes on its own and needs the additional
approval described at the end of this section.

- [ ] With detection off, confirm there is no Steam log monitor, no systemd
  subscription and no extra suggestion card. Close and reopen the app to verify
  the setting is still off.
- [ ] Choose **Ask me**. Confirm the local notice explains
  that local Steam and game file activity may be read, no command lines or history
  are stored, and nothing switches automatically. Confirm the consent remains
  remembered for that saved mouse.
- [ ] Link a game file, decline detection and reopen the library. Verify the
  prompt stays dismissed. Existing Steam consent must leave files unmonitored.
- [ ] Compare native executable, Wine and emulator paths. Verify another
  game with the same basename in another directory produces no match.
  In Flatpak confirm all entries remain manual and no host check starts.
- [ ] Native diagnostic: run `atkctl detect-games` before and during a normal
  Steam launch. Confirm it opens no mouse, reports `started` and, after the
  game exits, `ended`, and never prints a launch command. Run
  `atkctl detect-games --source scopes` separately for a systemd-scope check.
- [ ] Launch one linked Steam title with detection on. Confirm the page shows
  the title and **Use <profile>** while the mouse profile is unchanged. Do not
  click the button for this check.
- [ ] With a linked Steam title already running before detection is enabled
  (or before the app starts), enable detection and confirm that title is not
  suggested until it exits and launches again. With automatic switching on,
  start a second linked title while the first is still running and confirm no
  switch occurs while both are present.
- [ ] Click **Use <profile>** only under section B approval. Confirm a manual
  session starts for that profile, the starting profile is recorded, and
  **End and restore** returns to it. Detection must not switch again by itself.
- [ ] Start two games linked to different profiles. Confirm the card reports a
  conflict and offers no one-click switch. A game linked to the already active
  profile should offer no switch action.
- [ ] Rotate or truncate the Steam log while a suggestion is visible. Confirm
  the suggestion clears and no profile write occurs. Disconnect the mouse and
  confirm detection stops and resumes only after reconnect.
- [ ] Start detection before Steam has created its activity log. Confirm the
  page says **Suggestions only** rather than **AUTO**, and that a linked Steam
  title does not switch automatically. Restart after the log exists and confirm
  the primary source is used.
- [ ] Reconnect with a weak or unconfirmed mouse identity while automatic mode
  is stored. Confirm the page explains that automatic switching is unavailable
  instead of showing an armed state.
- [ ] Connect the same mouse once through its wireless receiver and once by
  cable. Confirm the page explains that names, links and snapshots belong to
  each connection and that both records keep their own data.
- [ ] Add an AppImage or a shebang script as a game file and confirm the row
  says **Manual switching only**; the scan must not promise automatic matching.
- [ ] Add a missing file and confirm the row says **File not found**.
- [ ] Remove a scanned game directory, rescan and confirm the row says
  **Not found in last scan** while its profile assignment remains. Restore the
  directory, rescan and confirm the label clears.
- [ ] Scan twice after adding a non-Steam shortcut. Confirm that a direct
  executable appears once, including when Faugus already lists the same file.
  Verify the existing assignment survives both scans. Launch and exit a native
  game, then try a Windows shortcut. Confirm a Wine match only suggests a slot.
- [ ] Run a real-launch matrix (native Steam Linux, Proton, non-Steam shortcut,
  Flatpak Steam, and a host without systemd) and record starts, missed starts,
  lingering helpers, crashes and exit timing. Do not claim title compatibility
  from simulated logs or scopes.

### Shared activity suggestions

- [ ] Use a native build with suggestions enabled and keep Game Profiles open.
  Check the existing GameMode portal, CachyOS wrapper or falcond setup, one at
  a time. No launch option changes are required. Leave the mouse untouched.
- [ ] Verify the selected profile appears as a suggestion for unidentified
  activity. A recognized title must take priority. Closing the page, disabling
  detection or disconnecting the mouse should stop the hint observers.
- [ ] Verify no hint from an ordinary performance preset, a stale falcond
  report, an unrelated hold or a prior Steam-only consent. Check that Flatpak
  adds no system bus access.

### Linked game switching — only with explicit hardware approval

- [ ] Select **Switch**, verify that cancel preserves the old mode,
  and confirm the prompt explicitly mentions mouse switching.
- [ ] Test consented Steam and native launches with a profile different from the
  selected manual target. Verify the linked slot, then the starting slot on exit.
- [ ] Check simultaneous launches, conflicting targets, quick exits, source loss,
  manual override and receiver sleep. Require review after lost evidence.
- [ ] Confirm that scope, Wine and emulator matches only suggest, and that
  GameMode switching cannot be enabled at the same time.

## D. Automatic GameMode — controlled writes, opt-in

Confirm GameMode portal version 4 and a working GameMode client first. The
portal is shared; other applications can set it.

- [ ] With **Start automatically with GameMode** off, launch a GameMode session.
  Confirm no profile switch and the session status stays off with the
  shared-signal limitation explained.
- [ ] Under **Profile options**, enable **Start automatically with GameMode**
  with target != current. Launch a GameMode client. After the 1-second start
  debounce and confirmed readback, confirm the target is active. Open the app
  and verify the status and tray action.
- [ ] While the same GameMode session is active, start a second GameMode client
  or overlapping game. Confirm the session continues rather than restarting.
- [ ] End the final GameMode client. Confirm a 5-second wait, then readback of
  the starting profile. Reconfirm after reconnect.
- [ ] Reactivate GameMode within the 5-second return wait. Confirm the return
  is cancelled and the session continues.
- [ ] With an active automatic session, use the mouse's profile button. The UI
  should not restore the old profile over that manual choice.
- [ ] While an automatic session is owned, edit a normal app setting. Confirm
  automatic return is cancelled. Repeat with a manual session and confirm its
  explicit End remains available.
- [ ] Stop or restart the GameMode source with an active session. Confirm the
  UI moves to **review**, the tray/session state is not active and no blind
  restore is written. Restarting with GameMode already true must not switch.
- [ ] Launch a GameMode session while the tool has an edition/adjustment in
  flight. Confirm the automatic start is declined rather than mixed with the
  queued edit, and no automatic retry occurs.
- [ ] Change the target during an active session. Confirm the current session
  keeps its original starting and target profiles. Change it between sessions.

## E. Disable, quit and rearm

- [ ] An owned automatic session prevents turning the automatic switch off in
  the page until you end it. End it, then disable the switch; the return should
  have completed.
- [ ] Change the setting externally (a second local config writer is not
  supported for normal use, but the manager handles it) and confirm an owned
  session attempts one guarded return, not repeated writes.
- [ ] Quit with an owned session. Confirm the dialog offers **End and quit**,
  **Quit without restoring** and **Cancel**. End and quit must restore and
  exit; discard must leave a reviewable record.
- [ ] Quit while a switch or return is in progress. Confirm the warning and
  that no automatic retry runs on the next start.
- [ ] After a discarded session, restart the app. Confirm the recovery card
  appears, no automatic restore occurs, and the current profile is shown.

## F. Recovery and failures

- [ ] Simulate a crash during a start (use a disposable config and owner
  approval). On restart, inspect the previous-session card and current profile.
  **Review previous session** should restore only after a fresh confirmation.
- [ ] Change the profile manually before reviewing. The dialog should refuse a
  blind restore and allow clearing the record. Confirm no write occurs.
- [ ] Disconnect the mouse before reviewing. The record remains; clearing is
  possible without a connected mouse. Reconnect and restore when safe.
- [ ] Make the recovery record unreadable. Confirm only the explicit clear
  action is offered and no restore can be made.
- [ ] Force a failed readback or permission loss in a simulated test. Confirm
  the session goes to review, no automatic retry occurs, and queued edits are
  not committed as part of the failed switch.

## G. Field-level profile scope — research only

The preview deliberately warns that some settings may be shared across
profiles until this is proven. Do not imply proven per-profile storage in user
docs or screenshots.

- [ ] With owner approval, use two banks with distinct DPI, polling and button
  settings. Switch 1 -> 2 -> 1 and record which fields changed and which
  persisted. Repeat after reconnect and power cycle.
- [ ] Check whether settings changed in one bank affect the other. Do not
  enable automatic switching based on this test.
- [ ] Return the original settings and verify them.

## H. Performance verification

The benchmark tooling from the audit branch is kept separate from this feature.
The current candidate's startup, idle, observer and file-detection comparison
is in the [0.11.0 reliability review](audit/0.11.0-reliability-review.md).
The earlier [performance comparison](audit/game-profiles-performance.md) and
[0.11.0 refinement review](audit/refinement-0.11.md) are historical.

- [ ] Idle with the feature off: no GameMode observer subscriptions, no session
  timers, no extra threads or file descriptors beyond the documented app base.
- [ ] Idle with GameMode enabled and a valid portal: one observer, no periodic
  timers after the initial baseline, and no measured idle CPU regression
  within benchmark noise.
- [ ] Idle with only Steam games linked: one log monitor (or one systemd
  subscription), no periodic scan, no extra process scan, and no measured idle
  CPU regression within benchmark noise. Disable it and confirm the source
  stops.
- [ ] With linked files, verify one four-second sampling timer, no overlapping
  samples and no remaining callbacks after disabling detection.
- [ ] After repeated start/end cycles, confirm at most one source observer and
  no accumulating session timers or objects. The 0.10.0 tray style-chooser
  retention defect should remain fixed: closed choosers must be released.
- [ ] Run `scripts/ui_lifetime_probe.py` and confirm filtered rows and closed
  editor, preview and recovery dialogs are released. Confirm that repeated scans
  finish and the icon cache can be invalidated.
- [ ] The fake HID probe must still show the same read counts and zero writes.

## I. What to report

Attach the model, firmware, link, original settings, target, final readback,
whether the restore was confirmed, and any UI/status observation. Do not attach
raw HID traffic, RF identifiers, serial numbers or private game paths. For a
failed test, stop before further writes and inspect the current profile.

The automated checks for this candidate are summarised in the main test suite and
the [Game Profiles guide](GAME_PROFILES.md). The independent review, raw
measurements and remaining launch/hardware gaps are in the
[0.11.0 reliability review](audit/0.11.0-reliability-review.md). The earlier
[0.11.0 refinement report](audit/refinement-0.11.md) is historical; its
"title-specific automation is not enabled" statement has been superseded.
