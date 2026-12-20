# Hardware-safety follow-up review for 0.10.0

Prepared on `review/hardware-safety-0.10.0`, based on Codex's
`fix/hardware-safety-0.10.0` commit `ba24bf1`, which in turn follows
`review/technical-audit-0.10.0` commit `bb2242a`.

This branch has not been merged into `main`, the documentation overhaul or the
hardware-safety source branch. No version bump, tag or release was made. No
physical mouse setting was changed.

## Bottom line

Codex's 21 new tests all pass, and the work genuinely improves the profile,
left-click, DPI, reset and reply-validation paths. It is not complete as
submitted: 9 of the 12 independent review cases still fail on `ba24bf1`.
Those failures are fixed on this review branch, with 12 new regression tests.

The remaining release-candidate blockers are therefore not just
documentation. The review fixes need to be accepted, the earlier HUB/owner
evidence conflicts still need resolution, and the much larger number of HID
reads introduced by the safety checks needs a hardware-latency check.

## Verification of the seven safety targets

| Codex safety target | Independent result | Status on this review branch |
| --- | --- | --- |
| Profile isolation and externally triggered profile switches | Full refreshes bracket the profile; writes check it before entry; live polls check it at their start; queued edits are invalidated. A switch after a live poll's profile check, during its other reads, was still published; a profile read failure during V1 save could leave the mouse on the temporary bank. | Fixed: V1/V2 live reads check the profile after their reads; V1 save uses a strict temporary-profile read and retries restoration after failed return verification. |
| Left-click lockout prevention | Fresh button reads are performed before remapping. An independent V1 stale-button test passes. | Resolved in the tested paths. |
| Stale queued operations and receiver re-pairing | Queued work is invalidated when a target/identity/profile change is observed; per-write checks are present in reset and stage loops. In-method reads left a gap before several writes. | Fixed for the pre-read write paths in both controllers; residual non-atomic window remains. |
| Complete DPI record validation and split-axis restrictions | Split-axis activation, colour, copy and typed writes are rejected where HUB keeps the axes linked. Independent V1 typed, V2 colour and existing activation checks pass. | Resolved in the tested paths. |
| Button reset, rollback and failed verification | Fresh snapshots, per-write target checks, rollback after partial writes and no-cached-default verification are present. The reset UI and CLI now use a separate `buttons_reset` decision. | Resolved for the tested failure paths; a final button read can still race a profile switch. |
| Strict hardware-response validation | V2 rate, sensor mode, lighting, switch flags, profile/config confirmations and 30-byte button reads reject missing/unknown values. Compx polling requires a valid checksum. | Resolved for the applicable transports. V1 optional reads rely on the transport's exact-length guarantee. |
| Probe stale permissions | The DPI-toggle-advertised path cleared stale permissions. A profile change without that bit, or a failed feature read after a change, still left the probe using stale state. | Fixed: probe revalidates before the feature request, after it, and on a failed request. |

## Independent failure cases

The review added `tests/test_hardware_safety_review.py`. Nine of its twelve
cases fail on Codex's commit:

- V1 and V2 live reads publish a bank switch that happens after their initial
  profile check during the same poll.
- `probe_features()` leaves writable permissions and old state when the
  profile changes without a DPI-toggle advertisement; it also misses a switch
  made during the feature read.
- V1 `commit_settings()` leaves the temporary profile selected after a profile
  read raises, returns no profile, or the return switch is ignored.
- V2 button remap and V1 advanced-setting writes can write after a receiver
  re-pair that occurs during their own input read.

The three additional cases that pass on the Codex commit are the fresh V1
button-map left-click check, the V2 colour-write split-axis rejection and the
V1 typed split-axis rejection. They were retained as independent coverage.

## Fixes on this review branch

1. **Live-poll isolation.** V1 checks the profile after collecting its rows
   instead of only before them. V2 reads configuration at the end of a live
   poll, so a switch during the active-stage read is caught by the existing
   full-refresh path. This keeps the live-poll HID-query count unchanged from
   Codex's commit.
2. **Probe target checks.** The V2 probe now revalidates the paired mouse and
   profile before the B1 feature request, after it, and when the request fails.
   A failed revalidation clears the permission snapshot and is not undone by
   the `finally` capability refresh.
3. **Save failure recovery.** V1 commit uses a strict profile read for the
   temporary-bank confirmation, treats a missing reply as a read failure, and
   keeps the restoration path armed until the return profile is verified.
   One-shot read failures now restore the original bank instead of leaving the
   mouse on the temporary bank. The existing early-mismatch behavior remains:
   an already-switched target is not bounced blindly.
4. **Target revalidation after in-method reads.** Writes that read a settings
   row, button map or colour group before writing now call the existing target
   check after that read and before the HID write. Coverage was added for the
   V2 button path and the V1 advanced-settings path.

## HID-query overhead

The follow-up adds safety reads. A simulated V1 receiver needs 22 reads for a
full refresh instead of 21, one profile read on every live tick, and two target
reads per checked write. A V2 receiver needs 9 reads for a full refresh
instead of 8, and two configuration reads for an ordinary setting write
instead of one. The increase is larger for loops that revalidate every write:

| Simulated operation | Previous review branch | Codex branch | This review branch |
| --- | ---: | ---: | ---: |
| V1 `read_full` | 21 | 22 | 22 |
| V1 `read_live` | 3 | 4 | 4 |
| V1 `set_motion_sync` | 3 | 4 | 6 |
| V1 `set_performance_mode` | 4 | 6 | 8 |
| V1 `set_button_action` | 2 | 6 | 8 |
| V1 `reset_buttons` | 14 | 25 | 25 |
| V2 `read_full` | 8 | 9 | 9 |
| V2 `read_live` | 4 | 4 | 4 |
| V2 `set_motion_sync` | 2 | 3 | 3 |
| V2 `set_performance_mode` | 3 | 5 | 5 |
| V2 `set_button_action` | 2 | 4 | 6 |
| V2 `reset_buttons` | 2 | 16 | 16 |

These counts are simulated HID calls, not measured milliseconds. The
safety reads are justified, but the duplicate calls in nested methods and
per-write reset checks have not been measured on a real receiver. This is a
release-readiness risk, not a reason to remove the checks.

## Test and hardware verification

- Codex's 21 safety tests pass, including on this branch.
- The 12 independent review tests pass on this branch; 9 fail on `ba24bf1`.
- Full suite: **412 tests pass** (379 at the previous review base, 21 from
  Codex, 12 independent).
- Stdlib `trace` coverage of the main test process recorded 5,586 of 8,870
  executable `atk_control` lines (**63.0%**), compared with 5,447 of 8,719
  (**62.5%**) on the previous review base. This undercounts the GTK smoke,
  subprocess tests, thread-run worker paths and generated data tables; in the
  main process the GTK UI is only 11.2% covered and the tray 67.4%.
- Ruff and mypy pass; documentation checks cover 19 files and 121 local links;
  version sources still agree at `0.9.22`.
- GTK smoke passes on Wayland, X11 and GTK4 Broadway.
- The previous audit probes still show the intended config fallback, retained
  report, denied-open exit, invalid LOD refusal, operation ordering and report
  queue behavior. The Codex branch did not change HUB data or generation.
- No physical writes were used. A read-only status attempt on this pass found
  the connected MAD R+ paired mouse asleep, so no successful new hardware
  status was recorded for this branch. The earlier read-only MAD R+ evidence
  from the previous review remains available; the new safety paths still need
  owner hardware validation.

## Release blockers

1. **Accept these safety fixes.** Do not cut the RC from `ba24bf1` alone; the
   review branch fixes nine reproducible gaps.
2. **Resolve earlier evidence blockers.** The documentation overhaul is still
   unmerged, the 231 HUB names must retain the FF04-versus-FF02 reachability
   caveat, and the F1 V3 Ultimate+ `1,62` bottom-button/LED conflict still
   needs an owner decision.
3. **Measure the extra HID traffic.** The safety branch substantially increases
   identity/profile/config reads, especially around resets. Validate latency
   and reliability on the documented receivers before RC.
4. **Capture real discovery evidence.** Bitmouse B1 and nonzero Compx extras
   remain synthetic-only. The SE split-axis policy and the previously verified
   models' behavior need owner confirmation.
5. **Finish the release process** later: version bump, tag, release notes and
   the approved documentation merge. None was performed here.

## Recommended improvements

- Consolidate nested target checks (for example performance-mode methods that
  call another checked method) and other duplicate reads before measuring.
- Consider an identity check at the end of full and live reads, so a receiver
  re-pair during a read cannot publish a mixed mouse/profile snapshot.
- Make the direct `commit_settings()` early-mismatch path explicit in its API
  or callers (for example return a status or emit an event) instead of silently
  returning success; a hardware switch may have flushed the old bank, but the
  caller cannot tell.
- Add final target checks around the button reset/readback path and consider a
  query-count budget test for safety-critical operations.
- Keep the target checks centralized so a future write method cannot omit one.

## Optional future enhancements

The missing HUB parity work from the previous review is unchanged: Bitmouse
feature controls (reverse scrolling, turn-around, glass/frame sync, LOD 26,
sensor offset, dynamic sensitivity, 13K), V2 wheel guard and rotation,
Ultra Long Range Mode, receiver lighting, middle DPI button, and additional
verified local profiles. These should wait for real captures and owner checks.

## Conclusion

**Not ready for the release-candidate phase as submitted.** The hardware-safety
work fixes most of the seven targeted classes, but nine independent failure
scenarios remain on `ba24bf1`; they are fixed here. After this review branch is
accepted, documentation integration can proceed with the earlier HUB/evidence
corrections and the query-latency check. A release candidate should wait for
those items and for owner confirmation of the physical behavior.
