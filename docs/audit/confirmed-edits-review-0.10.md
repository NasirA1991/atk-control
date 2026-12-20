# Independent review: confirmed edits and stale-session handling

Reviewed `fix/confirmed-edits-0.10` at `abe32f9`. Its parent is the
release-readiness review commit `54454c4`, which is based on
`integration/0.10-tray-review` at `e5a6992`. The comparison baseline for
this change is therefore `54454c4` (the same source as `e5a6992`).

No release, tag, merge or physical mouse write was performed. The physical
device was used only for status, full-refresh, live-poll, profile and
identity reads.

## Verdict

**Proceed to controlled physical validation: yes.** The follow-up closes the
post-write-confirmation and worker-stale-session defects identified in the
previous review. The new tests fail on the parent and pass here, and I did not
find a new wrong-target write path beyond the inherent non-atomic windows.

**Not ready for release.** Two minor, non-safety software issues remain, some
test coverage is still missing, the new per-edit confirmation cost has not
been measured on physical writes, and the existing owner/hardware evidence
gaps remain.

This review is recorded on `review/confirmed-edits-0.10`. It adds this report
and its docs index link; application source is unchanged from `abe32f9`.

## What is implemented

The controller decorator now:

- keeps a private copy of the published state for ordinary setters;
- checks the active profile and paired receiver identity after the setter
  returns;
- reports a target loss as `StaleSession` even when the command has already
  reached the mouse;
- restores the previous state with feature permissions removed on a stale
  result.

Delegating setters (`set_active_stage_dpi`, `set_performance_mode`) rely on
their inner setter's final check. Profile selection already confirms the
destination bank and therefore gets an additional final identity check.
Compx save retains its own checks.

The worker now:

- verifies that a full refresh has the edited CID/MID and expected profile
  before storing it;
- treats a stale result after a save, profile switch or verification read as
  a cancellation and disconnect;
- clears pending edits and advances the request generation through the
  existing disconnect path.

## Verification

- All **5 new tests** in `tests/test_confirmed_edits.py` pass.
- The same test file applied to parent `54454c4` produces **14 failures**, so
  the tests exercise the new behavior rather than passing accidentally.
- The full suite passes: **437 tests**.
- Ruff and mypy pass for 20 source files.
- GTK smoke tests pass on Wayland, X11 and GTK4 Broadway.
- Documentation and version checks pass; version sources agree at `0.9.22`.
- Read-only status on the connected **MAD R+** succeeds: CID 2, MID 54,
  firmware 3.00, verified support, profile 1, battery 100%. No writes were
  issued.

## Remaining actionable software defects

### 1. Generic profile-switch failure can notify after recovery disconnected

`_apply_operation()` checks `self._controller is not controller` after
`_recover_state()`, so it stops when recovery has cancelled the session.
`_switch_profile()` has no equivalent guard in its generic
`(ProtocolError, ValueError)` path:

```python
except (ProtocolError, ValueError) as exc:
    self._recover_state(controller)
    message = f"Could not switch profile: {exc}"
    ...
    self._toast(message)
```

If the profile operation raises a normal `ProtocolError` and recovery detects
a target/profile mismatch, `_recover_state()` calls `_cancel_stale_edits()`,
disconnects, and returns `False`. `_switch_profile()` still emits its own
"Could not switch profile" toast afterward. I reproduced the sequence with
the fake V1 transport:

```text
toasts = [
  'Mouse or profile changed while verifying the edit. Queued changes cancelled.',
  'Could not switch profile: hardware kept profile 1',
]
controller = None
generation = 1
pending = []
```

This is a user-visible error-path defect: two notifications, the second from
the operation that already lost its controller. It does not appear to cause
further controller access or a write bypass, so I do not consider it a reason
to stop physical validation. It should be fixed before release.

### 2. Tentative state is restored only for `StaleSession`

The new wrapper copies the previous state and restores it in an
`except StaleSession` block, but other exceptions leave the copied state in
place. Several setters mutate the copied state before a possible
`ProtocolError` (for example, an active-stage read or a fresh button read).
A direct controller caller that catches such an error can therefore observe
an unconfirmed snapshot with permissions still present. The worker catches
the error and performs a full recovery read, and the one-shot CLI exits, so
this does not defeat the worker target checks. It is nevertheless an
inconsistency with the stated "keep tentative readback private" invariant.
Restore the previous state on all failures after the copy is made, or
explicitly document that non-stale failures leave the last readback visible.

### 3. Test coverage gaps

The new tests are useful, but do not cover:

- the generic profile-switch failure path that produces the duplicate toast;
- non-stale exception state restoration;
- final confirmation for the delegating setters and profile selection;
- worker target mismatch after a full-refresh operation;
- V2 worker stale handling (the worker tests use V1);
- the real V2 transport's own confirmation read, which is not represented by
  the current fake budget assertion.

These are test-quality items, not evidence that the current implementation
writes to the wrong target.

## Inherent protocol limitations

These remain after the follow-up and are not defects that another software
check can eliminate:

- A target change after the last identity/profile check but before the HID
  command can still redirect a write.
- A profile change during the final identity read is not observed; the last
  profile read and the last identity read cannot be one atomic operation.
- Two physical mice with the same CID and MID cannot be distinguished.
- Direct USB links do not perform receiver identity checks; the receiver
  checks are deliberately scoped to receiver transports.
- `set_active_stage_dpi()` reads the active stage and then writes that stage;
  a concurrent physical stage-button change is not revalidated as part of
  the final confirmation.
- Wireless latency and a mouse going to sleep during the new confirmation
  reads can make an already-applied edit report as uncertain. The code's
  conservative handling is appropriate, but the real behavior needs
  measurement.

The first two are the same non-atomic-window class documented in the previous
review. They need owner risk acceptance, not another unit test.

## Additional HID traffic

HID reads per simulated operation, controller-visible calls, before
(`54454c4`/`e5a6992`) and after this change:

| Operation | V1 before | V1 after | V2 before | V2 after |
| --- | ---: | ---: | ---: | ---: |
| `read_full` | 22 | 22 | 8 | 8 |
| `read_live` | 4 | 4 | 5 | 5 |
| `set_profile` | 4 | 5 | 4 | 5 |
| `set_polling` | 4 | 6 | 3 | 5 |
| `set_motion_sync` | 8 | 10 | 4 | 6 |
| `set_button_action` | 10 | 12 | 8 | 10 |
| `reset_buttons` | 31 | 33 | 23 | 25 |
| `commit_settings` | 8 | 8 | n/a | n/a |

The added guard is one profile read plus one identity read after each
successful setter method. That is **two extra HID transactions per edit** on a
receiver; direct USB adds the profile read but no identity read. Delegating
setters place the extra confirmation in their inner setter, so they do not
pay twice. The header/footer full-refresh, live-poll and Compx save paths are
unchanged in this follow-up.

For `set_polling`, the new test's assertion is three identity calls and two
bank reads (V1 profile/V2 config) at the controller level. The real V2
`set_rate()` also performs a confirmation `read_config()` internally; that
read is not represented by the fake transport used for the budget test. The
test therefore measures guard traffic, not the complete physical HID count.
Physical validation should account for the transport-level read as well.

### Read-only timing

Read-only measurements on the connected MAD R+ V1 receiver:

- Full refresh median: **160.93 ms** (the parent was 159.95 ms; the small
  difference is noise).
- Live poll median: **43.94 ms** (parent 43.93 ms).
- A standalone profile read median: **8.94 ms**.
- A standalone identity read median: **8.94 ms**.

The new final confirmation therefore adds roughly **17.9 ms per successful
edit** on this receiver before any transport-internal readback. Write-path
latency was not measured because this review did not write to the mouse.

## UI review

`abe32f9` changes no UI source. The earlier tray-picker fixes remain in place,
and Wayland, X11 and GTK4 Broadway smoke tests pass. I found no new visual or
focus regression.

The worker error-path defect above is a UI-visible duplicate notification on
one failure path; it does not change mouse targeting. The prior immediate
disconnect on a stale poll also remains a deliberate safety/reliability
trade-off, not a new regression from this commit.

## Physical validation

I would proceed to **controlled physical validation**, using owner-approved
test settings and restore points, with these goals:

1. Measure actual per-edit latency and success/failure behavior on both a V1
   and a V2 receiver, including the new final profile/identity reads.
2. Exercise polling, motion sync, button, reset, DPI, profile-switch and
   Compx-save paths; include the CLI auto-save path.
3. Verify that every setter's readback agrees with the saved value and that
   no change is silently applied to an unintended bank or mouse.
4. Observe the frequency of false `StaleSession` results, disconnects and
   "may have been applied" messages on a healthy link and a deliberately weak
   link.
5. Confirm that a final-confirmation failure does clear UI permissions and
   that a successful confirmation leaves the worker connected.
6. Treat same-model swaps, concurrent physical profile changes and the
   final-check window as accepted limitations or explicitly test them under
   owner supervision.

This validation should not be treated as release evidence until the results
and the remaining minor software/test items are reviewed.

## Release blockers

1. **Physical write validation remains outstanding.** The new final
   confirmation adds HID reads after every successful setter; only read-only
   latency has been measured.
2. **Minor software defects:** the duplicate worker notification and the
   non-stale state-restoration gap should be fixed or explicitly accepted.
3. **Inherent limits need owner risk acceptance:** final-check races and
   same-identity physical swaps cannot be eliminated by the client.
4. **Inherited owner evidence:** the F1 V3 Ultimate+ `1,62` bottom-button/LED
   conflict, B1/Compx captures and the SE split-axis policy remain open.
5. **Tray host validation and sign-off remain** for real KDE Plasma/GNOME
   AppIndicator hosts, native and fractional scaling, and the previously
   reviewed monochrome sample plates.
6. **Release mechanics remain undone:** version bump, release notes, tag and
   approved merge. They were not performed here.

## Conclusion

The follow-up resolves the previously identified post-write confirmation and
worker stale-session gaps in the tested software paths. I found no remaining
actionable wrong-target path, only a minor worker error-path notification
issue, an internal state-restoration inconsistency and some test omissions.
**Physical validation can proceed; release should remain on hold.**

## Edit recovery follow-up

Branch `fix/edit-recovery-0.10` addresses both software issues found above
on `0bc0872`. If recovery disconnects the controller during a failed profile
switch, the worker stops after reporting the cancellation. If the controller
remains connected, it still reports the original switch failure.

A failed setter restores the previous in-memory state and capability snapshot.
A stale session also clears write permissions. Restoring the app's snapshot
does not undo a command that may already have reached the mouse. Refresh
before relying on the displayed value after a failed write.

The [six recovery tests](../../tests/test_edit_recovery.py) produced five
failing cases on the parent revision. Both protocols reproduced duplicate
notifications and tentative active-stage changes. Bitmouse also retained a
partial DPI reload. Additional cases cover final identity checks for delegated
setters and profile selection, a target change during a stage refresh, and
the V2 polling command sequence. With only the command exchange mocked,
the V2 transport issued three identity reads, three configuration reads
and one rate command. One configuration read belongs to the transport's
own confirmation. These counts exclude retries.

On the connected MAD R+ (Compx, firmware 3.00, profile 1, 1,000 Hz), seven
read-only samples per operation gave median times of 161 ms for a full
refresh, 44 ms for a live poll and 9 ms each for profile and identity reads.
No physical settings were changed. These measurements do not establish
write latency or V2 receiver performance.

All 443 unit tests passed. GTK smoke tests passed on Wayland, X11 and
Broadway. Ruff, mypy, device catalog, version and documentation checks passed.

The earlier verdict still applies. Controlled physical validation is the next
step. Keep release on hold pending that evidence, the documented protocol
limits, model-specific checks and desktop tray validation.

## Physical polling validation on the MAD R+

With owner permission, I tested the controller at `dbf5d0b` on a MAD R+
(CID 2, MID 54, firmware 3.00) through the Compx MAD 8K receiver
(`373b:1040`). The starting rate was 1,000 Hz on profile 1.

| Requested change | Setter time including confirmation | Full readback |
| --- | ---: | ---: |
| 1,000 → 500 Hz | 213.76 ms | 500 Hz |
| 500 → 1,000 Hz | 214.85 ms | 1,000 Hz |

These are single observations of the controller call, including its 120 ms
settling delay and target checks. The separate full reads are outside those
times. I closed the connection, waited one second and reopened it. The mouse
still reported 1,000 Hz on profile 1. Every field in the final device snapshot
matched the starting snapshot.

Only the polling field was written. This test did not switch profiles, run the
CLI auto-save sequence, power-cycle the device or measure actual USB report
intervals. Persistence across power loss and V2 hardware behavior remain
untested.

## Physical edit and profile validation on the MAD R+

With owner permission, I followed up on the same receiver and firmware at
`c97db2c`. I tested one setting at a time on profile 1, checked each change
with a full read and restored the original value before continuing.

| Setting | Test value | Setter time | Restored value | Restore time |
| --- | --- | ---: | --- | ---: |
| DPI, stage 1 of 1 | 1,700 × 1,700 | 121.85 ms | 1,600 × 1,600 | 122.86 ms |
| Debounce | 2 ms | 167.82 ms | 0 ms | 167.91 ms |
| Motion Sync | On | 167.81 ms | Off | 167.92 ms |

Each time is one controller call including its internal checks. Separate full
reads and saves are excluded. The intermediate snapshots changed only the
expected setting fields, excluding battery telemetry.

The Compx save operation switched from profile 1 to 2 and back, verifying both
banks. Motion Sync remained on after the first save (669.77 ms). I restored it
to off, repeated the save (673.89 ms) and confirmed it remained off. No edits
were made on profile 2. Only Motion Sync was tested at its temporary value
across a profile cycle.

I closed the connection, waited one second and reopened it. All reported
fields matched the initial snapshot, including profile 1 and 1,000 Hz.
This checks profile cycling and reconnecting the software. Persistence
after a power cycle, physical V2 behavior and other models remain untested.
