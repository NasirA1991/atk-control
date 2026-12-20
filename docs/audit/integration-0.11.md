# 0.11.0 integration review

Candidate branch `review/0.11.0-integration` combines Game Profiles
`239a3ec`, Ultra Long Range `e788392` and the performance audit `7f92e73`.
The version stays at 0.10.0 during review. No release or physical mouse
operation was performed. The [range hardware evidence](ultra-long-range-hardware.md)
predates this integration.

## Regressions found after combining the branches

All 660 existing tests passed in a temporary merge. Two additional tests failed.

- With the USB connection, CID, MID and profile held constant, changing the
  simulated RF pairing between queue and baseline still produced a write.
  The worker now binds the request to the enrolled identity, compares the
  baseline, rechecks available RF pairing after recovery persistence and
  verifies the returned device. An identity change interrupts ownership.
  Missing profile permissions fail closed. Dongle serials alone and padded
  status frames cannot authorize automatic switching. Explicit manual edits
  on weak devices still depend on the user confirming the correct mouse.
- Opening Performance submitted a read through the manual-edit queue. An
  active GameMode session silently lost its return action. Probes still run
  serially but no longer count as edits, cancel requests or trigger a save.
  The actual range setter remains an edit.

See [worker tests](../../tests/test_game_automation_worker.py) and
[session tests](../../tests/test_game_session_manager.py). Software checks
narrow the time window for a pairing change. No hardware transaction makes
identity verification and a subsequent profile change atomic.

The [page](../screenshots/game-profiles.png) now keeps the GameMode limitation
visible without a permanent warning panel. The [active view](../screenshots/game-active.png)
keeps the actual return bank and target stable even when no target preference
has been saved. The screenshots use demo data and initials.

## Individual game detection

Links currently organize games. The shared GameMode trigger uses one selected
profile. No title-specific switching is enabled.

A [Steam Linux issue report](https://github.com/ValveSoftware/steam-for-linux/issues/13953)
describes a transient user unit named `app-steam-app<appid>-<pid>.scope`
for a non-Steam shortcut. This is a candidate signal with no established
coverage for native games, Proton, other clients or sandboxes. The
[systemd D-Bus interface](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.systemd1.html)
documents that UnitNew and UnitRemoved describe loading and unloading.
They cannot establish a game lifetime alone.

Run `python3 docs/design/game-profiles/scope_study.py` before, during and
after launching a known game normally. The [one-shot probe](../design/game-profiles/scope_study.py)
requests only matching names from the user manager and prints counts.
The local idle query succeeded with zero matches. No live game was started.
Synthetic tests cover duplicates, overlaps, inactive units and malformed names.

For a subsequent experiment, subscribe before taking the initial snapshot.
Require a fresh transition, loaded/active/running state and an exact linked
AppID. Suppress initial, conflicting and unrecognized activity. Track multiple
units per title and recheck state on property changes. Discard evidence on
bus owner loss. Users can create arbitrary scopes, and helpers can survive
game exit. Use a confirmation suggestion only. Validate against real launches
and the [Steam process study](../design/game-profiles/lab.md) before considering
automation. Preserve manual mode on non-systemd hosts and in Flatpak without
new permissions. Never use a detector to bypass the session manager.

## Combined performance

The new navigation benchmark includes Game Profiles. The existing 0.10.0
[baseline](performance-baseline-0.10.0.md) identified a tray chooser leak.
The combined client reproduced it. The completed-close callback now disconnects
the dialog's selection, activation, map and keyboard handlers. The benchmark
checks actual weak references after collection, in addition to the window's
pointer to the chooser.

| Source demo, quick suite | [Before](integration-0.11/before-chooser-fix.json) | [After](integration-0.11/after-chooser-fix.json) |
|---|---:|---:|
| Median window map | 405 ms | 398 ms |
| Median state ready | 466 ms | 459 ms |
| Visible idle CPU | 0.071% | 0.000% |
| Median visible idle PSS | 128.6 MiB | 129.7 MiB |
| GTK widgets, start → end | 281 → 422 | 281 → 281 |
| Closed choosers still alive | 3 | 0 |

Three demo startups per run, 15 seconds of visible idle and 20 seconds of UI
activity on CachyOS. Treat small timing and memory differences as noise.
These results establish short-run object cleanup only. The [fake transport](integration-0.11/hid.json)
recorded zero writes during read and polling checks.

## Verification and handoff

- 671 application tests and 26 design tests passed. GTK smoke, both screenshot
  generators and the demo quick benchmark completed. Lint was scoped to
  changed Python files. No physical mouse, actual game or packaged build was
  tested in this integration pass.
- Independently reproduce the two regressions against the pre-fix merge and
  confirm green on the candidate. Inspect enrollment loss, read failures,
  post-write swaps, disabled automation, recovery, manual overrides and repeated
  queued probes. Check short receiver status frames against vendor captures.
- Recheck the chooser over 30 minutes and apply the same lifetime test to the
  game picker, preview and editor. Profile the session UI callbacks before
  refactoring. Keep the library, session policy and HID worker separate.
- Rebuild Flatpak with its current permissions. Verify the earlier
  [AppStream failure](game-profiles-flatpak.md) independently. Test native,
  Flatpak, X11 and Wayland where available. Document untested combinations.
- For title detection, start with an opt-in, observation-only Steam experiment.
  Record aggregate false matches and missed starts/exits across native, Proton,
  helpers, overlapping games and crashes. Never change launch options or
  enable unattended title-based writes on this evidence.
- Keep work on a separate branch. Ask the owner before any actual mouse
  change, including a profile switch. Do not merge, tag or release.
