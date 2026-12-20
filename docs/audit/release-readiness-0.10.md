# Release-readiness review for 0.10

Reviewed `integration/0.10-tray-review` at `e5a6992`, including the receiver
identity fix in `6b78cc8` and the tray-picker follow-up in `e5a6992`.
The comparison baseline for the receiver change is `6dcf8ac`.

No release, tag, merge or physical mouse write was performed. The only
physical-device work in this review was read-only discovery/status, full
refresh and live-poll reads.

This review is recorded on `review/integration-0.10-tray`. It adds this report
and its docs index link; the application source is unchanged from `e5a6992`.

## Verdict

**Not ready for release.** The receiver fix closes the specific injected
failures from
[receiver-review-0.10.md](receiver-review-0.10.md), and its new tests are
meaningful. The remaining blockers are the unmeasured write-path cost and
physical pairing behavior, the non-atomic windows that software cannot close,
and owner/release evidence that is still open. The tray integration itself is
in good shape; the only UI concern is a deliberate contrast background in
monochrome previews that conflicts with the previous review brief and needs
design sign-off.

## What `6b78cc8` fixes

- `_check_target()` checks the paired identity before and after the bank read.
- Compx save checks identity around each bank read, recovery bank read and
  final confirmation.
- Identified full and live refreshes check identity before publishing.
- Live refreshes work on a new state object, so a rejected poll cannot mutate
  the previously published battery/DPI snapshot.
- A rejected poll disconnects the worker and clears pending edits.

The four new receiver tests pass. When copied onto `6dcf8ac`, they fail with
eight failures and five errors, so they are exercising real new behavior.

## Remaining hardware-safety gaps

### 1. The last-check-to-write window is still open

`_check_target()` now ends with an identity read. A profile switch during that
final identity read is not checked again before the write. With the fake
transports, changing the active bank during the second identity read caused
`set_polling(500)` to report success after the write:

- V1: state profile 2, backend changed to profile 3 during the final identity
  read, one EEPROM write sent and success returned.
- V2: state profile 1, backend changed to profile 2 during the final identity
  read, rate command sent and success returned.

This is not a new class of failure: separate HID requests cannot be atomic, as
the receiver review itself says. It does mean that the new ordering leaves a
post-identity profile window in addition to the ordinary post-profile window.
The branch closes the identity-during-profile case but does not make the
sequence atomic. The current tests do not cover it. If that residual is
unacceptable, it needs owner risk acceptance or a protocol-level atomic
indicator, not another check in the same sequence.

### 2. Same identity, different physical mouse

An identity check cannot distinguish two physical mice with the same CID/MID.
The receiver review documents this. This remains a release risk for any
receiver shared between two mice of the same model.

### 3. Post-write confirmation is not identity-checked

The new checks sit before writes and at full/live publication, not after the
confirmation read inside an ordinary setter. With a fake receiver,
`set_polling(500)` returned success after the identity changed during the
write/confirmation path. The write was sent to the old mouse, but the success
and cached state were not identity-validated. The next full/live poll will
clear the session; this is a snapshot/error-reporting gap rather than a
wrong-target write.

### 4. Worker save/profile stale paths differ from the poll path

`_poll()` now disconnects on `StaleSession`, and the new worker test covers
that. `_commit_segment()` still catches `StaleSession` as a generic
`ProtocolError` and returns a failed save, and `_switch_profile()` catches it
as a generic protocol error and attempts recovery. Those paths do not perform
the poll path's immediate disconnect/generation handling. The controller
has already cleared permissions, so this is not an obvious write bypass, but
the worker/UI state and failure semantics are inconsistent.

### 5. Test coverage still has gaps

The new tests cover identity changes during bank reads, saves, recovery,
full/live publication and the worker poll. They do not cover:

- a profile switch during the final identity read;
- a receiver change during post-write confirmation or the final button read;
- stale handling in the worker save/profile paths;
- physical write latency, V2 receivers or the identity-change-to-disconnect
  timing on hardware.

## Additional HID traffic

Simulated receiver reads, before and after `6b78cc8`:

| Operation | V1 before | V1 after | V2 before | V2 after |
| --- | ---: | ---: | ---: | ---: |
| `read_full` | 21 | 22 | 7 | 8 |
| `read_live` | 3 | 4 | 4 | 5 |
| normal `set_polling` | 3 | 4 | 2 | 3 |
| `set_motion_sync` | 6 | 8 | 3 | 4 |
| `set_button_action` | 8 | 10 | 6 | 8 |
| `reset_buttons` | 25 | 31 | 16 | 23 |
| V1 `commit_settings` | 5 | 8 | n/a | n/a |

The normal write paths add one extra identity request per target check.
Methods already revalidated after an internal read gain two extra requests.
Compx save adds three identity requests across current/temporary/final bank
reads. The receiver review states that each target check with a bank read
adds one identity request; that is true per target check, but a save uses
several such checks and is more expensive.

### Read-only hardware measurement

The MAD R+ was awake and answered as a verified V1 receiver (profile 1,
100%). No settings were written.

- Full refresh median: **150.98 ms** before, **159.95 ms** after
  (**+8.97 ms**).
- Live poll median: **34.97 ms** before, **43.93 ms** after
  (**+8.96 ms**; one base outlier of 91.9 ms).
- A standalone identity command median: **8.94 ms**.

That is consistent with one extra identity round trip per added check. The
write paths could therefore add roughly 9 ms per extra request—for example
about 54–63 ms for the added identity checks in a reset and about 27 ms for a
Compx save—but write-path latency was not measured because this review did
not write to the mouse. Only the V1 MAD R+ receiver was measured; V2
receivers and marginal wireless links remain unknown.

## UI review

The `e5a6992` follow-up fixes two real UI issues:

- The focused-tile Enter handler now uses the correct GTK descendant test.
  Independent opening of the chooser showed a `FlowBoxChild` focused on the
  selected style, and the updated smoke test covers both accepted and
  unrelated focus paths.
- Dark-monochrome previews are now shown on a light backing plate, and light
  monochrome on a dark plate. The before/after images in the tray review
  demonstrate the contrast failure and repair.

![Monochrome previews before the contrast fix](tray-picker/mono-before.png)
![Monochrome previews after the contrast fix](tray-picker/mono-after.png)

That contrast fix is a deliberate reintroduction of a per-preview sample
background in monochrome mode. The previous tray-picker brief asked to remove
repeated preview backgrounds; the new plates are limited to monochrome and
are needed to keep the icons visible. I would accept them, but the design
brief should be amended explicitly to permit the panel-colour backing plates
rather than leaving the two documents in conflict.

No other UI regression was found. Wayland, X11 and GTK4 Broadway smoke tests
pass, as do the tray icon, configuration, tutorial and focus regression tests.
The new immediate disconnect on a stale poll is a deliberate reliability
trade-off: a single missing final identity read now causes a reconnect rather
than using the prior miss-count retry. It should be watched on real wireless
links, but it is consistent with the safety policy.

## Verification

- **432 tests pass** in the full suite.
- The four new receiver tests pass; copied onto `6dcf8ac`, they produce 8
  failures and 5 errors.
- **Wayland, X11 and GTK4 Broadway GTK smoke tests pass**.
- Ruff and mypy pass for 20 source files.
- Documentation checks pass (22 files, 250 local links); version sources agree
  at `0.9.22`.
- No release, version bump, tag or merge was performed.

## Release blockers and owner decisions

1. **Real receiver/write validation.** The added identity traffic is real and
   measurable; only V1 read-only timings were collected. Write-path latency,
   V2 receivers and weak-link behavior need validation or owner acceptance.
2. **Accept or constrain the non-atomic windows.** A profile switch during the
   final identity read can still redirect a write, and same-model physical
   swaps cannot be detected. These require explicit owner risk acceptance.
3. **Close or accept the remaining snapshot/reporting gaps.** Post-write
   confirmations are not identity-checked, and worker save/profile stale
   paths do not match the poll path. These are lower-risk than wrong-target
   commands but should be fixed or explicitly accepted before RC.
4. **Inherited owner evidence.** The F1 V3 Ultimate+ `1,62` bottom-button/LED
   conflict in the [0.10 technical review](technical-review-0.10.md) still
   needs owner reconciliation. The B1/nonzero Compx captures and the SE
   split-axis policy remain owner-evidence items.
5. **Tray host and design sign-off.** Verify the 15 styles on real KDE Plasma
   and GNOME AppIndicator hosts at native and fractional scales, and approve
   the monochrome sample plates described above.
6. **Release mechanics.** Version bump, release notes, tag and the approved
   release branch/merge remain to be done, as instructed.

## Conclusion

The receiver identity fix is a substantive improvement, and the new tests
correctly catch the injected bank-read, save-recovery and mixed-snapshot
failures. I would not block the branch for those specific software cases.
I would still **hold the 0.10 release** until real receiver/write-path
measurements and the owner risk decisions are recorded, and until the two
remaining code-level snapshot/worker gaps are either fixed or explicitly
accepted. The application is not release-ready as of `e5a6992`.

## Follow-up on confirmed edits

The `fix/confirmed-edits-0.10` branch builds on the report at `54454c4`.
The original findings above describe the earlier client.

- Ordinary edits now verify the active bank and paired identity after successful
  readback. Profile selection already checks the destination bank, so it only
  needs the final identity check. Delegating setters use their inner setter’s
  verification. Compx save retains its dedicated checks.
- If verification loses the target, the controller discards the tentative
  snapshot, revokes permissions and reports that the change may have occurred.
  The CLI skips the automatic save. The worker disconnects and clears pending
  changes on stale edits, saves, profile switches and verification reads.
- A successful full refresh can itself describe a replacement mouse. The
  worker checks the returned identity and expected profile before allowing the
  batch to continue. An intentional profile switch expects the requested bank.
- The monochrome preview backgrounds remain intentional. They simulate the
  contrasting panel colour without adding another preference or changing the
  transparent tray artwork. See the [visual comparison](tray-picker-review-0.10.md#independent-integration-review).

### Reproduction and cost

Run `python3 -m unittest discover -s tests -p test_confirmed_edits.py` from
the repository root. The [fake transport tests](../../tests/test_confirmed_edits.py)
cover both protocols, stale worker paths, mismatched refreshes and the read
budget. Eight stale-confirmation and worker cases failed before the first fix.
Four additional refresh mismatch cases failed before the target comparison.

A simulated receiver polling edit now uses three identity reads and two bank
reads across the guards on both protocols. This adds one identity and one bank
read over the reviewed version. Setter-specific readback is separate. Full
and live polling are unchanged. The timings above predate this patch and
cannot establish physical write latency.

All 437 unit tests passed, as did GTK smoke checks on Wayland, X11 and
Broadway, Ruff, mypy, documentation, catalog and version checks. No physical
writes were used for this follow-up.

### Remaining limits

A profile change during the last pre-write identity request can still redirect
the command. The new tests demonstrate rejection of the resulting success
claim when the changed bank persists. They do not demonstrate prevention or
rollback. A swap between identical models or a change and return between
checks can remain invisible. The hardware evidence, latency and desktop
validation items above are still open. Keep the release on hold.
