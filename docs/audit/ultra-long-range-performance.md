# Ultra Long Range Mode — performance impact assessment

Date: 2026-12-20. Scope: `feature/ultra-long-range` on the 0.10.0 base.

## Short answer

The feature has **no effect on startup, 3-second live polling, battery polling,
hidden-window heartbeats or tray refresh loops**. It adds one explicit,
foreground-only probe transaction (seven HID requests) on the V1 receiver
path. On the measured MAD R+ hardware the probe took about 55 ms; the seven
requests were the range read plus target/profile revalidation.

## Read timing by path

| Path | Added HID traffic | Notes |
| --- | --- | --- |
| Normal startup / full read (`read_full`) | none | No range request in the default startup or refresh loops. An explicit `--page performance` launch triggers the same page-open probe as opening that page later. `test_range_is_not_probed_during_full_refresh` asserts zero range reads and no writes. |
| 3-second live poll (`read_live`) | none | No range request. |
| Battery read (`battery`, `watch`) | none | The range state is not refreshed by these commands. |
| Hidden/tray refresh | none | The worker only requests the device read in its normal full/live loops, neither of which probes range. |
| Performance page opened (GTK) | one probe, only while that page is visible | The first page entry and profile/reconnect changes request it once; re-entering the page refreshes it. The request is queued through the worker and does not block the GTK main thread. |
| Profile change/reconnect | one probe on the next Performance view | The observation is cleared on identity/profile change; it is not polled in the background. |
| `atkctl caps --probe` | one probe | Explicit CLI request. It first performs the normal full read. |
| `atkctl ultra-long-range on/off` | one probe plus the setter/readback | Explicit command. |
| `atkctl report` / `support`; GUI “Save support report” | one probe when the value is unknown | Explicit read-only diagnostic. Reports should not omit a current-range observation that can be read without writing. |

The feature is deliberately excluded from the normal full refresh. That keeps
the startup and tray paths at their previous transaction counts. It also means
`atkctl status` does not read the live range position; use `atkctl caps --probe`
(or the toggle command) when a current CLI value is needed. On the GUI, the
Performance page performs the read itself, and an explicit support report
performs it once when the value is still unknown. The capability summary
reports the unknown state in the meantime.

## Measured probe cost

Hardware: MAD R+ `2,54`, firmware `3.00`, PAW3395, MAD 8K receiver
`373b:1040`. The read-only capture on 2026-12-20 recorded:

```text
18:44:09.846  identity (0x10)
18:44:09.855  active profile (0x0e)
18:44:09.865  identity (0x10)
18:44:09.874  GetFarDistanceMode (0x17)
18:44:09.883  identity (0x10)
18:44:09.892  active profile (0x0e)
18:44:09.901  identity (0x10)
```

Seven requests completed in roughly 57 ms including the final reply. The
range request itself took about 2 ms. The two `_check_target` brackets are
required by the existing write-safety pattern: identity and active profile are
confirmed before and after the feature read. On a wired (non-receiver) V1 path
the identity checks are skipped, and the two profile reads plus the range read
remain.

The measured value is a single-link observation, not a latency guarantee. A
sleeping or unresponsive mouse can hit the normal 0.6 s per-request timeouts;
the probe runs on the worker thread and leaves the state unknown rather than
inventing an off state.

## UI and CPU cost

- One hidden-by-default `Gtk` card (title, description, switch) is built with
  the other Performance controls. If the model is excluded or the feature is
  unreadable, the card stays hidden.
- No timer, thread, signal handler or additional background task is added.
  Range reads are submitted as ordinary worker operations only when the
  Performance page is visible or the user explicitly probes/toggles.
- The rendered state signature gains one boolean and already-present
  capability/reason tuples, so live polls that do not change the range value do
  not cause an extra window relayout.
- The switch follows the existing access mapping: excluded/unknown states are
  hidden or non-writable, and recognised models remain read-only.

## Write cost and persistence

The setter is a single 16-byte vendor command plus the normal guard target
checks and a getter readback. It does **not** trigger the V1 profile-bounce
save used by EEPROM-register settings. The vendor path has no paired save
command; the controlled hardware test sent only `0x16` and `0x17`, saw the
setting survive a HID close/reopen, and confirmed it in the HUB UI. This avoids
the extra profile-switch traffic that an inferred commit would add.

Power-cycle persistence was not tested. If a future test shows it is needed,
the performance cost would be the existing save round trip and would need a
separate owner decision because it is not part of the vendor setter.

## Regression checks

- `test_range_is_not_probed_during_full_refresh`
- `test_range_probe_is_opt_in_and_never_commits`
- `test_range_write_does_not_trigger_a_profile_commit`
- `test_cli_report_probes_the_range_for_diagnostics`
- `test_report_probes_and_records_the_range_state`
- `test_probe_runs_only_for_eligible_unprobed_state_once`
- `test_probe_skips_excluded_and_read_only_devices`
- `test_cli_toggle_probes_and_does_not_commit`

No new source dependencies, threads or timers were introduced. The full test
suite passed 514 tests on 2026-12-20, along with Ruff, mypy and
`scripts/ui_smoke.py` (run with X11 GTK).
