# Game Profiles — manual test plan

Game Profiles is implemented and checked in this branch with simulated devices,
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
- [ ] Add a manual game with a title, shortcut path and PNG, JPEG and WebP
  icons. Confirm the icon is copied into the private store and the source file
  is untouched. Clear the icon and confirm the fallback avatar.
- [ ] Link games to the target. Close and reopen the page, then verify the
  links persist. Change the target and verify the linked list follows it.
- [ ] Search/filter the library, remove a local game, and verify profile links
  to that game are removed without touching the game or launcher files.
- [ ] Native install: scan on demand and compare discovered Steam entries,
  desktop shortcuts and RetroArch playlists with the files you expect. Confirm
  no credentials or login databases are read.
- [ ] Flatpak: **Scan games** is unavailable; manual entries, file-picker icons
  and linking work without extra filesystem permission.
- [ ] Preview each profile: the active one is live; another profile shows its
  last snapshot with age and **SCOPE UNVERIFIED**. Nothing is written when you
  open a preview.
- [ ] The page, tray and window follow a profile rename without a device write.

## B. Manual sessions — controlled writes

Run only with the owner's approval.

- [ ] Start from profile 1, select a target other than 1, use **Start gaming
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

## C. Automatic GameMode — controlled writes, opt-in

Confirm GameMode portal version 4 and a working GameMode client first. The
portal is shared; other applications can set it.

- [ ] With automatic switching off, launch a GameMode session. Confirm no
  profile switch and the warning remains visible.
- [ ] Enable automatic switching with target != current. Launch a GameMode
  client. After the 1-second start debounce and confirmed readback, confirm the
  target is active. Open the app and verify the status and tray action.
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

## D. Disable, quit and rearm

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

## E. Recovery and failures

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

## F. Field-level profile scope — research only

The UI deliberately says **SCOPE UNVERIFIED** until this is proven. Do not
imply proven per-profile storage in user docs or screenshots.

- [ ] With owner approval, use two banks with distinct DPI, polling and button
  settings. Switch 1 -> 2 -> 1 and record which fields changed and which
  persisted. Repeat after reconnect and power cycle.
- [ ] Check whether settings changed in one bank affect the other. Do not
  enable automatic switching based on this test.
- [ ] Return the original settings and verify them.

## G. Performance verification

The benchmark tooling from the audit branch is kept separate from this feature.
The checked results are in
[performance comparison](audit/game-profiles-performance.md).

- [ ] Idle with the feature off: no GameMode observer subscriptions, no session
  timers, no extra threads or file descriptors beyond the documented app base.
- [ ] Idle with the feature enabled and a valid GameMode portal: one observer,
  no periodic timers after the initial baseline, and no measured idle CPU
  regression within benchmark noise.
- [ ] After repeated start/end cycles, confirm at most one source observer and
  no accumulating session timers or objects. The existing tray style-chooser
  retention issue is independent and is not fixed here.
- [ ] The fake HID probe must still show the same read counts and zero writes.

## H. What to report

Attach the model, firmware, link, original settings, target, final readback,
whether the restore was confirmed, and any UI/status observation. Do not attach
raw HID traffic, RF identifiers, serial numbers or private game paths. For a
failed test, stop before further writes and inspect the current profile.

The automated checks for this branch are summarised in the main test suite and
the [Game Profiles guide](GAME_PROFILES.md).
