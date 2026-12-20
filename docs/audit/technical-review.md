# ATK Control technical review · 0.9.22

Reviewed 2026-12-20 at ee555493cc0639fc1e7e479e612aad4bf14317fa on local main. Line references use this revision. On 2026-12-20 GitHub confirmed push access and the published review branch at `530e945`. The follow-up used a clean archive of that commit, excluding in-progress local edits. Only the changelog and audit files differed from the original review revision.

**Fix write ordering first.** The queue can apply an edit to the previous profile. Protect the target of each edit before tuning throughput. Next protect diagnostic exports and make failures visible. The original review is preserved here; the implemented fixes and test coverage are recorded in [resolution.md](resolution.md), and the later HUB/device-list follow-up is reviewed independently in [hub-followup-review.md](hub-followup-review.md).

## Evidence and limits

- Python 3.14, Linux. All 276 tests passed with `python3 -m unittest discover -s tests`. Version and documentation checks passed via `python3 scripts/check_versions.py` and `python3 scripts/check_docs.py`.
- From the repository root run `PYTHONPATH=. python3 docs/audit/probes.py`. It prints observations using mock devices and temporary files. It deliberately does not assert today's defects as required behavior. Convert each corrected case to an assertion in tests/.
- **Reproduced** means observed in the offline probes or the stub test described below. **Trace** means control flow inspected, including timing scenarios that still need simulation. **Proposal** means a design choice or measurement opportunity. Priority reflects potential impact, including writes to unintended targets. No hardware persistence, latency, battery drain or exploit was demonstrated.
- Reviewed worker scheduling, selected protocol/controller paths, CLI, GTK callbacks, tray integration, configuration, report handling and distribution permissions. The initial GTK run failed at display initialization. The follow-up below supersedes that result.

### Follow-up verification · 2026-12-20

All 276 unit tests passed again on CachyOS with Python 3.14.10. Version and documentation checks passed. The offline probes still reproduced the profile ordering defect and the other previously recorded failures.

**MAD R receiver.** `./atkctl scan` found one supported interface. Run `bash scripts/verify-device.sh --device "$node" --output "$private_dir"` with the discovered node and a fresh private directory. Status, capabilities, battery and sanitized support export succeeded. The report masked the receiver RF identifier and omitted raw registers. No device report or local logs are included here.

| Observation | Readback |
|---|---|
| Identity | ATK MAD R +, firmware 3.00, PAW3395 |
| Transport | MAD 8K Dongle, USB `373b:1040`, V1 `0xFF02` |
| Active settings | Profile 1, stage 1 of 1, 1600 × 1600 DPI, 1000 Hz |
| Other settings | Motion sync and ripple off, 1.0 mm lift-off, 0 ms debounce, 120 s sleep |
| Battery | 100% in status and in a separate successful `./atkctl --device "$node" battery` call |

A second `status` matched the first byte for byte. The advertised 8000 Hz ceiling comes from capabilities. Actual event rate was not measured. The device permits writes, but all operations were read-only. No profile switch, setting change, save, reconnect or power cycle was attempted. Cable, V2 and persistence remain untested.

**GTK.** With GTK 4.24.2 and libadwaita 1.10.0, both `wayland` and `x11` exited 0 using `GDK_BACKEND="$backend" GSK_RENDERER=cairo python3 scripts/ui_smoke.py` with a separate temporary `XDG_CONFIG_HOME` per run. The demo worker exercised window construction, navigation across disconnect and reconnect, support notices, read-only controls and rollback after preference and autostart failures. This did not exercise live HID through GTK or assess visual layout.

## P1 · Protect settings across profiles and devices

### 01 · Last value can run in the wrong profile — reproduced

`atk_control/worker.py:150–153,368–409`. Assigning an existing OrderedDict key replaces its value in its original position. Submit polling 500, profile 2, polling 1000 before one drain. The mock saw polling **1000**, profile 2, read, commit, read. The final request reaches the original bank and the first request disappears. Slow reads or a prior commit extend the window. Moving a key to the end alone still loses the first bank's edit.

Treat profile selection as an ordering barrier. Coalesce absolute settings only within the same target and segment. Finish saving the previous segment, select and verify the new profile, then accept its edits. If selection fails, cancel dependent edits and show which ones were skipped. Test both success and failure with a fake holding separate bank dictionaries. Assert 500 in bank 1, 1000 in bank 2, and no writes to bank 1 after a failed selection. Test button edits around reset as another barrier. Preserve repeated add/remove actions or disable the buttons while pending. Identical action keys currently collapse multiple clicks.

### 02 · Delayed GTK edits outlive their target — trace

`atk_control/ui.py:1775–1857,1895–1897,2563`, `worker.py:327–340,543–570`. Pick a stage color and immediately change profiles. The 250 ms callback captures the old color and stage but no profile or device. It can enqueue after the switch. Disconnect clears the worker queue only. A callback can refill it while disconnected and an automatic fallback can select a different mouse. DPI (650 ms) and angle (350 ms) also read mutable controls later.

Cancel timers on target changes and stage removal. Bind requests to a connection generation, profile and stage layout, then recheck before I/O. Reject stale requests even if Linux reuses the same path. In a fake clock test advance past all timers after switching, disconnecting and reconnecting. Assert zero stale writes and a visible cancellation. Also tag state callbacks in `app.py:195–218`. A connected boolean alone accepts an old snapshot once a new link exists.

### 03 · Support exports can replace earlier evidence — reproduced

`diagnostics.py:313–343`, `cli.py:125–134,445–458`, `worker.py:421–456`. Automatic names have minute precision. The probe seeds the generated path and observes its previous contents disappear. Two support runs in one minute can lose a before/after comparison. A raw run can replace a sanitized file intended for sharing. The GTK worker duplicates file handling.

Centralize both report types in one writer. Reserve automatic names with exclusive creation and retry with a suffix. Keep explicit overwrite intentional and use a temporary sibling plus atomic replacement for confirmed updates. Default to private file permissions for new exports. Test same-minute concurrent exports, existing explicit destinations, interrupted writes and raw versus sanitized content. Show the actual saved path and raw status.

## P2 · Correctness and recovery

| ID and evidence | Failure and location | Repair and acceptance test |
|---|---|---|
| 04 · Reproduced | `cli.py:549–563` converts nan to a float. The nearest-choice search picks the first entry and the mock records a write with success. Infinity also gives meaningless distances. | Reject nonfinite values before choosing a code. Define behavior for out-of-range finite values. Assert no setter or commit for nan and ±inf. Keep supported aliases. |
| 05 · Reproduced | `cli.py:64–99,536–543` reduces open-time PermissionDenied to a string and raises ProtocolError. A sole denied candidate exits 1 instead of 3 and skips the udev hint. | Keep typed failures through discovery. Try usable alternatives first. Test all denied, denied followed by success, and mixed failures with an explicit precedence rule. |
| 06 · Reproduced | `cli.py:125–139,445–458,536–546` lets IsADirectoryError escape on report output. A failing export produces a traceback. | Catch filesystem errors around both output paths, print the destination and reason to stderr, return nonzero and close any controller. Test directory and simulated disk-full failures. |
| 07 · Reproduced | `config.py:55–71,103–109` converts a valid 400-digit JSON integer to float before the finite check. OverflowError escapes load. `app.py:431` loads preferences at startup. | Handle conversion overflow locally in both validators. Test all three numeric keys with huge signed integers and verify unrelated preferences survive. |
| 08 · Reproduced | `worker.py:406–418` groups commit and verification. A successful mock commit followed by a failed read produces “not saved”. V2 commit is a no-op by design in `controller.py:1746`. | Separate save and refresh errors. Report “Could not verify settings” for a failed read, schedule a retry and avoid automatically replaying writes. Test both failure points independently. |
| 09 · Reproduced slot behavior, timing by trace | `worker.py:213–217,473–477,543–573` keeps just one report path and raw flag. Two requests retain only the second and leave the wake event unset. While disconnected a hidden worker may wait up to 60 seconds. | Queue immutable requests or expose one busy export and reject duplicates visibly. Wake on enqueue. Test export while sleeping, two destinations with different privacy options and cancellation on quit. |
| 10 · Trace | `worker.py:155–159,578–600` clears force before the pending-write branch. A simultaneous refresh can vanish when a write fails without a successful full read. The full argument is ignored. | Consume the request after a successful qualifying read, bound retries and define lightweight refresh semantics or remove the unused argument. Test a simultaneous refresh and failed operation. |
| 11 · Trace | `app.py:222–247` uses one low-battery latch. Mouse A at 10% triggers a notification. Switching directly to B at 8% can suppress B's warning. An unknown sample can also rearm A prematurely. | Scope hysteresis to device identity where available. Test A low, B low, B unknown, B low, then charging and discharge. Avoid repeated notifications across transient reconnects. |

### 12 · Verification can report success after a battery failure — reproduced

`scripts/verify-device.sh:178–179,220` ignores the battery exit code. With `ATKCTL` pointing to a stub that prints `/dev/null supported` for scan, succeeds for status and caps and exits 1 for battery, `bash scripts/verify-device.sh --no-report` printed the battery failure followed by `result: OK` and exited 0. Count failed battery calls and test for a nonzero exit and an accurate summary. Until then, check the battery command independently as above.

## Performance and reliability investigations

1. **Idle scheduling** — `worker.py:543–607` waits 40 ms every connected loop, roughly 25 timeout returns per idle second even when hidden. This is a scheduling estimate. Measure idle thread CPU, wakeups and p95 submit-to-operation latency over equal visible and hidden intervals. Wait until the earliest path check, poll or heartbeat deadline. Signal on submit, refresh, report, switch and stop. Test a submit racing the wait and preserve unplug detection.
2. **Write cost** — `controller.py:1057–1091` includes 180 + 220 ms of intentional V1 waits per successful commit, before transport and readback costs. `worker.py:376–412` can read all settings after a stage change and again after commit. Instrument read counts, queue depth and time to confirmed state for a burst. Batch only independent edits within one bank. Preserve firmware timing and verify persistence after power cycling before removing any read. Test shutdown during commit because the daemon thread has a bounded join at worker.py:94–103.
3. **GTK workload** — `app.py:207–223` reads preferences synchronously for every applied state. Worker snapshots are deep-copied for storage and delivery. Profile the main loop with a slow configuration directory and repeated identical snapshots. Cache preferences with explicit invalidation on save or external change. Keep thread isolation intact unless profiling justifies immutable snapshots.

## Security and privacy review

- **Permission scope, trace.** `data/udev/71-atk-control.rules` grants session access by vendor across hidraw interfaces for 373b and 3554. The Flatpak manifest requests `--device=all`. These scopes exceed the configuration collections used by the app. Actual exposure depends on host permissions. Inventory supported cable, receiver and composite interfaces before narrowing rules. Test V1 and V2, unrelated interfaces, session changes and sandboxed discovery. Document why any broad exception remains. The rule comment currently describes only FF02.
- **Release integrity, trace.** `get.sh:167–213` checks downloaded assets against a checksum list from the same release. This detects corruption but depends on the release channel for authenticity. Consider a separately trusted signing key and verified manifest. For users who require verification, document a verified bootstrap route before running downloaded shell code. Test missing, mismatched and unsigned manifests before installation.
- **Version accuracy, trace.** `get.sh:253–267,284–301,511` displays and records VERSION but the AUR method asks for the package by name, potentially keeping an existing version with --needed. Reject unsupported pins or route explicit versions to a matching release. Query the installed package version before writing state. Stub the helper and test a requested version different from the available one.
- Preserve existing defenses including the V1 controller write guard, CLI persistence wrapper, opt-in raw dumps and private lock-directory checks. Add a test that every newly exposed write has a read-only rejection case for each supported transport.

## UI and feature proposals

- **Target and save status.** Keep device, connection type and profile beside the controls. Distinguish queued, saving, verified and unverified states using text and accessible announcements. Disable conflicting actions during switches. On quit, surface outstanding edits and offer to finish or discard unsent changes.
- **Support workflow.** Preview the exact sanitized report, highlight raw data inclusion, offer a copy action and provide a before/after comparison with stable field ordering. Mark cached values when `worker.py:439–447` falls back to controller.state after a read error. Confirm that default exports never inherit raw mode.
- **Device-specific help.** `cli.py:464–469` currently sends read-only devices to the same missing-model explanation. Reuse the worker's telemetry-only and experimental distinctions. Give GTK and CLI the same reason and next action. Test keyboard navigation, focus restoration after a failed switch, 200% scaling and light/dark contrast in a real GTK session.

## Web driver follow-up · 2026-12-20

The [ATK HUB 3.2.37 comparison](hub.md) and [identity inventory](catalog.md) cover 167 Compx and 87 Bitmouse identities. Of these, 56 have local entries, including read-only models. Prioritise read-only Bitmouse capability discovery and review explicit feature exclusions before adding setters. Additional transports require separate identification.

### 13 · Rotation support disagreed across CLI and GTK — reproduced offline and corrected

On `829d323`, a simulated V1 VXE R1 NK 2,67 with a valid rotation row reported no CLI capability but accepted a mock rotation change. A MAD R + 2,54 with an invalid row had the opposite capability mismatch. V1 now requires both a permitted model and a valid row. The test `test_rotation_requires_model_and_valid_row` checks both and asserts zero writes. The earlier hardware report showed rotation off with −30° saved. The Device page now distinguishes these values.

### UI and readback

- Device shows model-specific capabilities, profile controls and the active link before the report form. The sidebar keeps the active profile visible. Overview distinguishes split-axis DPI and hides unavailable quick controls.
- Wheel guard and DPI toggle decode existing V1 data on selected models. These remain experimental and read-only. Regression tests replay the system blocks from issues #11, #19 and #29. Nonzero examples use simulated data. The Bitmouse decoder accepts captured replies offline. No new device commands were added.
- [Screenshots](../SCREENSHOTS.md) show synthetic GTK states. They do not verify F1 or A9 hardware.

The isolated follow-up passed 282 unit tests, Wayland and X11 GTK smoke tests, Ruff, mypy, version checks and documentation checks. A second process held the MAD R lock during the attempted live recheck. The hardware section above records the earlier successful read-only run.

## DeepSeek handoff

Start with 01 and 02 in a fake two-profile, two-device harness. Record target and operation order, including partial failures. Land regression tests with each fix. Handle 03 and 09 together so export ordering and privacy stay consistent. Address 04–08 and 10–11 independently. Keep installer and permission changes separate from HID behavior.

Run the full unit suite, version and documentation checks, then repeat the GTK checks above. Obtain explicit permission before changing mouse settings. Once authorized, record original settings, make a reversible change and verify the active bank, other bank, reconnection and cold-start persistence before restoring settings. Cover both protocols, cable and receiver where available, plus read-only and no-device paths. Record model, firmware, transport and measured results. Keep raw reports out of public test logs.
