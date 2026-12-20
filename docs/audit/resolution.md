# Resolution of the 0.9.22 technical review

This is the follow-up to [technical-review.md](technical-review.md). It was
prepared on `review/technical-audit-0.9.22`; it has **not** been merged into
`main`.

The review's probes were run against the unmodified branch and reproduced the
profile-ordering, export, CLI, parser and worker-recovery observations. The
same probes now show the corrected ordering and failure handling. The review
branch also added finding 12 at `829d323` and finding 13 in the web-driver
follow-up at `f0ed766`; both are included below.

No numbered finding was found to be factually wrong. The following
interpretations were adjusted while fixing them:

- An explicit report destination may intentionally replace that file. Only
  automatic names are made unique. The UI file dialog is an explicit
  destination, while `atkctl support` without `-o` is automatic.
- The broad udev and Flatpak permission scopes are accepted compatibility
  trade-offs, not narrowed here. Broadening comments and documentation now
  mention both configuration protocols; narrowing needs an interface
  inventory across tested hardware.
- Checksums in the same GitHub release detect corruption, not a compromised
  release channel. No trusted signing infrastructure exists in this repository,
  so that limitation is documented rather than simulated.
- The performance numbers in the review are estimates. Idle scheduling and
  preference caching were fixed and unit-tested, but no sustained CPU or
  hardware-latency measurement was made.
- The larger UI proposals (save-state presentation, report preview, quit-time
  edit handling) need a separate UI design pass. The device-specific CLI help
  was implemented; no layout or screenshot changes were made here.

## Findings

| Finding | Status | Regression coverage |
| --- | --- | --- |
| 01 profile write ordering | Fixed: profile switches are ordering barriers; each bank is committed and verified before the switch; dependent edits are cancelled with a visible summary if the switch fails. Button reset and stage operations preserve order and repeated stage actions are no longer collapsed. | `QueueOrderingTests` in `tests/test_worker.py` |
| 02 delayed GTK edits | Fixed: timers capture values plus a connection/profile/stage-layout guard; target changes cancel timers and show a toast; worker rejects stale guarded requests; app state/link callbacks carry the connection generation. | `tests/test_ui_deferred.py`, guard tests in `tests/test_worker.py`, generation test in `tests/test_app.py` |
| 03 report replacement | Fixed: automatic exports reserve names atomically with a suffix; explicit destinations use atomic replacement; new exports are mode 0600; report writes are centralized in `diagnostics.py`. | `tests/test_diagnostics.py`, automatic-name and report-error tests in `tests/test_cli.py` |
| 04 non-finite lift-off | Fixed: non-finite and out-of-range values are rejected before a write; in-range values map to the nearest exposed option. | `LiftOffTests` in `tests/test_cli.py` |
| 05 permission exit code | Fixed: typed permission failures survive discovery; any denied candidate gives exit 3 and the udev hint while usable candidates still win. | `PermissionErrorTests` in `tests/test_cli.py` |
| 06 report filesystem errors | Fixed: both report paths catch `OSError`, print the destination and reason to stderr, return nonzero and close the controller. | `ReportErrorTests` in `tests/test_cli.py` |
| 07 huge config integers | Fixed: both numeric validators catch conversion overflow and preserve unrelated preferences. | `test_huge_integers_are_ignored_without_losing_other_preferences` in `tests/test_config.py` |
| 08 save/verification errors | Fixed: save failures and post-save read failures have separate messages; verification failure schedules a full refresh without replaying writes. | `SaveAndReportTests` in `tests/test_worker.py` |
| 09 report queue | Fixed: immutable report requests are queued in order with per-request raw mode, wake the worker, and are cleared on stop. | report-queue tests in `tests/test_worker.py` |
| 10 refresh loss | Fixed: refresh requests survive pending writes, are consumed after successful polling, bound retries, and `refresh(full=False)` now performs a lightweight live poll. | `RefreshSemanticsTests` in `tests/test_worker.py` |
| 11 low-battery latch | Fixed: hysteresis is keyed by mouse identity; unknown samples do not clear it; charging and recovery rearm only that device. | `test_low_battery_latch_is_per_device_and_hysteretic` in `tests/test_app.py` |
| 12 verification script battery result | Fixed: a failed battery command increments the failure count and prevents a clean summary. | `VerifyDeviceScriptTests` in `tests/test_install_scripts.py` |
| 13 rotation capability mismatch | Corrected in the web-driver follow-up (`f0ed766`) and independently verified in this pass; no further change was needed. | `test_rotation_requires_model_and_valid_row` in `tests/test_controller.py` |

## Performance, security and UI work

**Performance.** The worker now waits until the earliest unplug-check, poll,
heartbeat or refresh-retry deadline and wakes on submit, refresh, report, device
switch and stop instead of polling every 40 ms. Preferences are cached by file
identity/mtime/size. Writes are still batched only within one profile bank;
firmware commit delays, readbacks and V1 profile bounces were deliberately not
removed. The V2 protocol still lacks a firmware commit step and is unchanged.

**Security.** The V1 controller's write-method table now includes the
active-stage DPI write, and both transports have read-only write-rejection
coverage. The AUR route now records a version only after the installed package
matches it. The accepted vendor-wide hidraw scope and the release-checksum
limitation remain documented in `SECURITY.md` and the udev/Flatpak comments;
narrowing or signing needs infrastructure and hardware inventory outside this
corrective branch. No new protocol writes or privilege paths were added.

**UI.** The CLI now distinguishes telemetry-only, recognized-but-unverified and
unknown read-only devices with the appropriate next action. The remaining UI
proposals are design work, not correctness regressions: device/connection/
profile context is already present in the sidebar and header, while queued/
saving status, report preview and quit-time edit confirmation need a separate
interface pass. The stale-edit protections those proposals depend on are
implemented here. The web-driver follow-up also adds model-specific capability
display, split-axis DPI and read-only HUB readbacks; those merged changes were
included in the UI smoke runs.

## Verification

- Full unit suite (342 tests), Ruff, mypy, documentation and version checks.
- The updated offline probes in `docs/audit/probes.py`.
- GTK smoke run on Broadway, Wayland and X11.
- Installer tests, including the AUR version mismatch and the verification
  script's battery failure.
- No hardware writes were used for this branch. The read-only MAD R+ evidence
  recorded in `technical-review.md` remains the only hardware pass; profile
  switching, other-bank persistence, reconnection and cold-start persistence
  still need an authorized hardware check before promoting this branch.

The later HUB readback, capability-detection and device-list work is reviewed
independently in [hub-followup-review.md](hub-followup-review.md).
