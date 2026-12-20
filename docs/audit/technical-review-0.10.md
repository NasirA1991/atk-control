# Technical review for ATK Control 0.10.0

Prepared on `review/technical-audit-0.10.0`, based on
`feature/unified-capabilities-0.10.0` commit `29513f9`. This branch has not been
merged into `main`; no version bump, tag, release or docs-branch merge was made.

This review starts from `main` (`3a4d9f5`). The reviewed feature range is
59 files with 4,840 insertions and 662 deletions. The previous 0.9.22 review
(`2e10e6b`) is included in that range, so its fixes were rechecked rather than
assumed.

## Method and boundaries

- Read the new resolver, both controllers, protocol changes, CLI, GTK, tray,
  worker, diagnostics and tests.
- Re-downloaded the current ATK HUB Web entry point and reviewed 3.2.37.
- Re-generated the HUB identity, angle and sensor data from the pinned modules;
  compared the result with the checked-in files.
- Ran the unit suite, lint, type checks, documentation/version checks, GTK
  smoke on Wayland, X11 and GTK4 Broadway, and the previous audit probes.
- Used a connected MAD R+ only for read-only `status`, `caps` and battery
  observation. No setting was written to physical hardware.
- Did not merge `docs/consumer-guide-overhaul`; its compatibility is reviewed
  below.

## Confirmed defects and fixes

| Finding | Severity | Status | Regression coverage |
| --- | --- | --- | --- |
| **F1. `atkctl caps --probe` always failed.** `_open()` returns a `_PersistingController`, so the `isinstance(controller, V2Controller)` test was false for a real Bitmouse V2. The probe test bypassed `_open()`, hiding it. | High | Fixed: use the wrapped V2 controller for the probe and test through `_PersistingController`. | `test_cli_probe_displays_advertisement_and_actual_toggle` in `tests/test_capabilities.py` |
| **F2. Compx split-axis DPI was over-exposed.** HUB computes `XyDpi` from a sensor list, not only from an explicit filter flag. The resolver only consulted the explicit flag, so V1 `2,31`, `2,32` and the verified `2,67` kept separate X/Y writes even though HUB says their SE sensor keeps the axes together. | High | Fixed: generate the HUB sensor list, apply its merge precedence, and test all affected local identities. The existing V1 controller check now rejects unequal writes. | `test_compx_sensor_list_controls_split_axis_dpi`; generator test in `tests/test_hub_catalog.py` |
| **F3. The “231 recognised identities” claim needs qualification.** The counts are reproducible, but 112 of the 161 Compx rows are HUB FF04 filter names. ATK Control's V1 transport is the FF02 report-8 collection; these rows have no reviewed codec and no owner/protocol proof that the identity is reachable on FF02. The 175 additional rows are catalog labels, not 175 tested devices. | High / release-content risk | Documented in `CAPABILITIES.md` and `HARDWARE.md`: named HUB filters, not an owner-verification or FF02-reachability claim. Consumer wording still needs the same correction. | Inventory counts; `docs/audit/catalog.md`; `tests/test_capabilities.py`, `tests/test_hub_catalog.py` |
| **F4. The LED and bottom-button evidence is inconsistent for local FF02 devices, notably F1 V3 Ultimate+ `1,62`.** HUB says `DpiRgb: false` and `BottomButton: false`, while the owner report documents lighting, stage colours and six button records. The branch honours the HUB flags, with reviewed LED exceptions, but there is no bottom-button exception. This is a direct HUB-versus-owner conflict. | Medium / owner decision needed | Explicitly documented in `CAPABILITIES.md`, `audit/hub.md` and this review. Not silently “fixed” because the direct owner evidence has not been re-tested. | Existing local recovery tests; test for `1,62` bottom exclusion; flags in generated data |
| **F5. `--demo` bypassed the capability resolver.** It showed the experimental MAD R profile (`2,49`) as “Settings available”, with an empty support level and a feature set the model does not declare. The live demo and screenshots/reviewers could see capabilities that the real device path would not grant. | Medium (UX/architecture) | Fixed: the demo is now the verified MAD R+ `(2,54)` with a resolved snapshot and resolved capabilities. | `test_demo_state_uses_the_capability_resolver` in `tests/test_worker.py`; live demo inspection |
| **F6. Some read-only reason strings blamed the database for supported models.** A supported experimental or verified profile forced read-only by its connection was reported as “not in the supported model database”. | Low | Fixed in `read_only_reason()` with explicit supported-but-locked wording. | `test_supported_but_locked_states_do_not_blame_the_database` in `tests/test_state.py` |
| **F7. Changed access reasons did not invalidate the GTK redraw signature.** Access could stay `read-only` while the firmware/connection reason changed, leaving stale tooltips. | Low | Fixed: `feature_reasons` is part of `state_signature()`. | `test_access_reason_change_updates_tooltips` in `tests/test_view_state.py` |
| **F8. The HUB generator did not pin the utility module used by the new `XyDpi` merge.** The checked-in angle and filter data were pinned, but default/merge behavior depended on an unpinned shared module. | Low | Fixed: `utils-Ci1u0yIL.js` is digest-checked; the generator and documentation now require it. | `test_xy_dpi_sensor_list_is_extracted_from_compx_controller`; reproduced generator diff |

No other public controller mutator was found outside the resolved write map.
The 0.9.22 profile-ordering, stale-edit, report-safety, queue, refresh,
low-battery and permission-exit fixes still pass their regression tests.

## ATK HUB research

The current entry point is <https://hub.atk.pro/> and still references HUB
**3.2.37**. The reviewed files were:

| Module | SHA-256 |
| --- | --- |
| `filter-WLBxHWcC.js` (Compx) | `001c4bd14cdd68622450aa1dd35527939802bf2d91a1bca48d30e1bb341e925a` |
| `filter-Bb91Xg54.js` (Bitmouse) | `22ea7d988484a1fd40b155e1b33073aa032af0c1953259a87f1d38b0cd866493` |
| `useDevice-Bb8fueP-.js` | `0f1b3339f87d1de53902a33f3db23f52337e327e8e9475f1dc3b9fa4c1ffe929` |
| `utils-Ci1u0yIL.js` | `1977fa27b9042f8e8904fde865afed6ddb136939ef75613b8ffddbd59ed352eb` |
| `en-us-U1Wck6Xl.js` | `fe26a6c6fc366c16d54dc3b60f3c2dc8790b0721a8ae9f379d15b50944fb1fa9` |

### Identity counts

The HUB filter files contain 167 Compx and 87 Bitmouse CID/MID rows: 254 in
total. Six Compx and 17 Bitmouse rows are labelled `Mouse`; excluding only those
generic labels gives **231 named rows** (161 Compx, 70 Bitmouse). Of those, 56
are local profiles (49 Compx, 7 Bitmouse) and 175 are additional read-only
labels. There are no duplicate protocol/CID/MID identities.

The count is justified as an inventory count. It is not a count of owner-tested
devices, and it is not a guarantee that every Compx FF04 label can be opened
through this app's FF02 V1 transport. `docs/audit/catalog.md` now says this at
the top. The local profiles remain the only profiles with approved codecs.

### What was independently verified in the driver

- **Compx identity rows are FF04 filters.** The app uses the FF02 report-8
  collection for V1. The previous audit's warning remains true; HUB FF04
  metadata can supply labels/flags, but it is not a transport mapping.
- **Compx `XyDpi` is sensor-derived.** `getMouseFeatureSupport()` merges the
  filter's explicit `deviceFeatures` with
  `[PAW3395, PAW3395Ultra, PAW3950, PAW3950DM, PAW3950Ultra, PAW3955MASTER].includes(sensor)`.
  The utility merge keeps an explicit `false`; otherwise the computed sensor
  result wins. This is now data-generated and enforced.
- **Bitmouse B1 is a one-byte advertisement mask.** Command `0xb1`, parameter
  length 3, command length 1. The eight bits and names match the app decoder:
  DPI toggle, reverse scrolling, sensor center/offset V2, 13K, turn-around,
  glass, LOD 26 and frame sync. Static filter false flags still override the
  advertisement through the same merge utility.
- **Bitmouse DPI-toggle state is config byte 17**, read only when B1 advertises
  it and the identity permits it. The app's read-only probe follows that.
- **Compx rotation minima** are the `sensorAngle` entries with the
  `cordedMode` fallback from the shared UI table. The checked table has 43
  identities; MAD R+ `2,54` is 3.00, and `2,78`/`2,83` are 1.30.
- **Wheel guard** uses a checked pair in system byte 6/7, CID 1 except MID 26,
  or the `bhop` upgrade exceptions `2,134`/`2,135` from 1.00. HUB's model logic
  matches the generated code.
- **`FarDistance` means Ultra Long Range Mode**, not lift-off distance. The app
  does not expose this HUB feature; it is a missing feature, not a wrong
  lift-off gate.
- **`DpiRgb` is the DPI Light Effect switch.** Its explicit false value is
  honoured for lighting, with the reviewed LED exceptions. Per-stage colours
  remain a separate local gate; the owner evidence for `1,62` still needs
  reconciliation as described in F4.

## Missing HUB features, ranked

These are feature gaps, not hidden write paths. The current app remains
read-only where it cannot decode or verify a feature.

1. **Bitmouse feature parity.** Reverse scrolling, turn-around, glass mode,
   frame sync, LOD 26, sensor-offset V2, dynamic sensitivity and 13K mode have
   static filter/B1 evidence but no state decoder or control. Real B1 captures
   are still absent.
2. **V2 wheel guard and V1/V2 DPI toggle/fast-trigger controls.** The app reads
   some of these (V1 system row and V2 probe), but none has a write path. HUB
   has additional firmware upgrade maps.
3. **V2 sensor rotation and V2 Competitive MAX / 13K settings.** The Bitmouse
   driver has candidate rotation and mode paths; the local V2 profiles currently
   expose neither rotation nor stage count.
4. **Ultra Long Range Mode (`FarDistance`), receiver lighting
   (`noDongleRGB`), dynamic sensitivity and virtual sensor position.** HUB
   documents these across multiple families; owner captures are needed.
5. **Middle DPI button, per-device profile count, V2 button/macro and receiver
   pairing features.** These are outside the current app surface. Macros and
   firmware updates remain an ATK HUB task by design.
6. **More local profiles from the 175 additional labels.** Promotion requires
   raw reports, a reviewed codec, capability flags from evidence and an owner
   check; the HUB name alone is not enough.

## GTK UX review

The current layout remains coherent and focused: battery/verification on the
overview, per-feature pages, a clear Device page, profile context in the
sidebar and a support-report workflow. The resolved read-only labels now
distinguish a HUB identity, a recognized local profile and battery-only
support.

The `--demo` state now matches the reviewed MAD R+ `2,54` profile and displays
“Verified model”, the same hardware used in the public screenshots. The demo
was checked visually after the resolver change.

Remaining UX limitations:

- Individual read-only reasons are mainly tooltips. A supported model can have
  one blocked feature without an explanatory inline note (for example, an
  excluded LED or sensor axis). The notice explains whole-device locks better
  than per-feature locks.
- `scripts/ui_state_preview.py` still constructs synthetic states with
  `replace()` rather than resolving access. It is a developer preview, not the
  production path, but it can show combinations that the resolver would not
  produce.
- The docs screenshots still display version `0.9.22`; this review did not bump
  or regenerate release artifacts, as instructed.

The GTK smoke test passed under Wayland, X11 and GTK4 Broadway. The demo
window was inspected with Spectacle at the Device page.

## Verification

Final checks on this review branch:

- **379 unit/integration tests**: baseline 374 plus five new regression tests.
  All pass.
- **Ruff** clean; **mypy** clean for 19 source files.
- **Documentation checks**: 18 files, 117 local links, no pinned versions.
- **Version checks**: version sources still agree at `0.9.22`; deliberately not
  bumped.
- **GTK smoke**: Wayland, X11 and GTK4 Broadway pass (`scripts/ui_smoke.py`).
- **HUB regeneration**: generated data and `docs/audit/catalog.md` match the
  pinned HUB 3.2.37 modules. `scripts/device_list.py` produces no diff.
- **Previous audit probes**: `docs/audit/probes.py` still shows the intended
  ordering, report and error behavior.
- **Coverage, with caveats**: a stdlib `trace` run recorded 3,739 of 8,706
  executable lines (42.9%) in the main test process. This undercounts the GTK
  smoke, subprocess tests, thread-run worker paths and generated data tables.
  The resolver itself was covered at 144/176 executable lines (81.8%). This is
  a diagnostic estimate, not a CI coverage gate.
- **Read-only hardware check**: a later `atkctl status --json` read the
  connected MAD R+ (`2,54`, firmware `3.00`, PAW3395) through the MAD 8K
  receiver: battery 100%, firmware reported, `feature_access` fully populated,
  `support: verified`, receiver online. No setting was changed. An earlier
  verify-device pass found the paired mouse asleep and returned attention;
  this was not treated as a code failure.
- **No physical writes** were used by this review.

The previously recorded owner evidence was not re-exercised. The real B1
response, real nonzero Compx readbacks, V2 rotation and the new SE split-axis
gate still need owner/hardware confirmation.

## Architecture recommendations

1. Keep generated HUB data and local codecs separate. The resolver is now a
   useful single permission boundary; the inventory should also carry the HUB
   interface generation (`FF04` versus `FF02`) so labels can be distinguished
   from reachability.
2. Add an explicit policy matrix for every HUB feature flag. Today the policy
   is split across generated constants, model defaults and special cases such
   as LED exceptions. A table of (`flag`, families, sensor rule, firmware rule,
   access) would make contradictions such as F4 visible at review time.
3. Keep the resolver pure and test invariants across all 231 entries and all
   local profiles: no writable feature without a model, no writable feature
   when the current row is unreadable, and no catalog-only profile with a write
   path. The existing exhaustive V2 read-only loop is a good start.
4. Treat HUB-vs-owner conflicts as data with an explicit exception table and
   owner-check status, as is now done for the LED paths. Do not let a filter
   flag silently remove a directly reported hardware control without a visible
   owner decision.
5. Continue deriving facades from the write map (the CLI persistence set now
   does this) and have state snapshots in demo/preview code use the resolver.
6. Preserve the read-only boundary for new HUB features until a real capture
   and a reviewed state decoder exist. In particular, do not add speculative
   setters for B1 features, V2 rotation, wheel guard or advanced sensitivity.

## Release blockers and 0.10.0 roadmap

### Before 0.10.0 is released

- **Do not ship the consumer-guide merge as-is.** It is based on `main`, has no
  0.10 capability content and conflicts in 11 files. Its README says the device
  list contains variants tested by owners, which becomes false once the 175 HUB
  read-only labels are included.
- Update the consumer guide’s README/HARDWARE/CLI/TROUBLESHOOTING wording for:
  HUB-only read-only identities, FF04/FF02 reachability, `caps --probe`,
  `feature_access`/`feature_reasons`, `wheel_guard`, `dpi_toggle`,
  `fast_trigger`, null telemetry values, and the SE/3311/3315 X/Y rule.
- Resolve or explicitly document the `1,62` HUB-versus-owner conflicts (lighting,
  stage colours, six button records, bottom button) and the LED exceptions.
  A release note should say what evidence is currently authoritative.
- Get owner confirmation for the newly enforced SE split-axis rule, especially
  the verified `2,67` profile. HUB says no separate axes; the app previously
  exposed them.
- Capture real Bitmouse B1 and, if practical, one nonzero Compx readback before
  claiming those discovery paths are hardware-confirmed. The current evidence
  is synthetic.
- Finish the actual release process later (version bump, tag, release). None
  was done in this review.

### Suggested 0.10.0 roadmap

1. Finish the documentation/consumer-guide merge with the corrections above and
   regenerate the device list and links.
2. Preserve the new resolver and writer gates; add the HUB interface-generation
   metadata and a policy-matrix test.
3. Ask owners to confirm the SE/3311/3315 X/Y rule and the `1,62` contradictions;
   either promote or retire the remaining special cases with evidence.
4. Collect real B1/V2 readbacks and add read-only state display where the
   decoding is confirmed, without adding setters.
5. After 0.10.0, take the highest-ranked missing features (Bitmouse feature
   parity and V2 wheel guard/rotation) one at a time with reversible hardware
   evidence.

## Consumer-guide compatibility

A dry-run merge of `29513f9` and `docs/consumer-guide-overhaul` conflicts in:
`CONTRIBUTING.md`, `README.md`, `SECURITY.md`, `docs/CLI.md`,
`docs/HARDWARE.md`, `docs/INSTALLATION.md`, `docs/PROTOCOL.md`,
`docs/README.md`, `docs/TESTING.md`, `docs/devices.csv` and
`scripts/device_list.py`.

The approved consumer layout should be preserved. The merge must:

- take the 0.10 device-list generator/CSV rather than the 56-row version and
  remove the README statement that every listed variant was tested by owners;
- add `docs/CAPABILITIES.md` and the 0.10 capability/read-only wording;
- carry the new CLI/protocol/readback details into the consumer CLI, hardware
  and protocol pages;
- retain the consumer screenshots and navigation, and add the new capability
  documentation links;
- update the “Read-only or battery-only” troubleshooting wording to distinguish
  HUB catalog identities from battery-only support.

The guide was not merged into this review branch.
