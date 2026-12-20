# Independent review of the 0.9.23 HUB follow-up

Reviewed 2026-12-20 against `main` at `3a4d9f5`, the complete
`review/technical-audit-0.9.22` branch through `bc7bd9e`, and the later
README/device-list follow-ups `94af55f` and `8340610`. No mouse setting was
changed, and this review did not merge or release anything.

## Method

- Downloaded the pinned ATK HUB Web 3.2.37 files referenced by
  [hub.md](hub.md): the Compx and Bitmouse filter modules, the shared
  `useDevice` module and the English labels. Both filter SHA-256 digests match
  the digests in `docs/audit/hub_catalog.py`.
- Regenerated the inventory with
  `PYTHONPATH=. python3 docs/audit/hub_catalog.py /tmp/atkhub-3.2.37`; it is
  byte-for-byte identical to [catalog.md](catalog.md).
- Independently checked the inventory counts and local intersections: Compx
  167 identities with 49 local matches, Bitmouse 87 with 7 local matches,
  56 total; no local-only identities. All identity-bearing Compx rows use
  FF04; the omitted `usagePage:65282` declarations are non-identity filters.
- Read the vendor controller code for the feature flags, readback field
  offsets, checksum helper, Bitmouse `0xb1` request/response shape and the
  feature-bit constants. Compared those with `atk_control/controller.py`,
  `scripts/decode_hub_features.py`, the model tables and the new GTK/CLI/docs
  surfaces.
- Ran the complete unit suite and static checks, plus GTK smoke tests.

## Confirmed defects fixed in this review

1. **GTK and CLI described read-only devices differently.** The GTK notice had
   one generic read-only sentence while the CLI distinguished battery-only,
   recognized-but-unverified and unknown models. Both now use
   `read_only_reason()` from `atk_control/state.py`.
2. **Telemetry-only CLI status was labelled as an unknown model.** `atkctl
   status` now reports battery-only read-only support and unavailable settings,
   matching the window and the CLI write-command rejection.
3. **A failed live system read kept stale experimental readbacks.** `read_live`
   now clears `wheel_guard_ms` and `dpi_toggle_enabled` when the system row is
   unavailable, matching the documented null/unknown rule.
4. **ATK HUB's `noZeroKeyDebounce` flag was not applied to four V2
   identities.** The A9 Pro Max 2.0 identities `2,1`, `2,14`, `2,27` and VXE
   R1 NK `2,8` now omit 0 ms from their debounce choices, consistent with the
   vendor flag and with the existing verified `2,22` and `2,34` entries.
5. **The generated device list was described as covering every vendor
   variant.** The README, hardware guide and guide index now say it covers
   supported/identified models and link to the wider HUB inventory for the
   remaining vendor entries.
6. **The HUB comparison described the omitted FF02 filters too broadly.** It
   now says the inventory contains only rows with a CID/MID and that receiver,
   recovery and boot filters are outside the comparison.
7. **The new overview link badge kept a dead `offline` CSS hook.** The
   `.hero-badge.offline` style was added so the disconnected state remains
   visually distinct.

Regression tests added or extended for the shared support wording, CLI status
and readback output, live-read clearing, the no-zero debounce gate, failed
Bitmouse feature replies, new fields in the redraw signature, report output
and the GTK notice paths.

## Verified as correct

- **V1 feature decode.** For `wheel_guard_ms`, the vendor helper reads byte 6
  with byte 7 as the `85 - value` check byte and multiplies by 10 ms. For DPI
  toggle it reads bit 7 of byte 8 with byte 9 as the check byte. The local
  `decode_pair`, identity selection and unit conversion match. Unsupported or
  invalid pairs remain `None`. Tests replay the issue #11/#19/#29 system rows
  and simulate nonzero values.
- **No new protocol writes.** The follow-up adds no HUB-side setter and the
  normal app still never sends the Bitmouse `0xb1` feature query. The new
  values are read from the existing ten-byte V1 system block.
- **Rotation gating.** V1 rotation now requires both a model that permits it
  and a readable/supported angle row; the CLI capability and GTK control agree.
- **Bitmouse decoder shape.** The vendor feature mask order and constants
  (1,2,4,8,16,32,64,128), parameter length 3, command length 1, status and
  report-ID handling in the offline decoder were checked against the 3.2.37
  module. Failure status is rejected. This remains an offline research tool;
  the app does not query it.
- **Device list generation.** `scripts/device_list.py`, `docs/devices.csv`,
  the generated contents and the README verified table agree on the seven
  verified variants and the three support labels.

## Outstanding concerns

These are release-blocking questions about hardware assumptions, not new
protocol writes:

- **HUB explicit exclusions versus local writable capabilities.** The HUB
  filters explicitly disable `DpiRgb` for local models including `1,3`,
  `1,62`, `2,83`, `2,115`, and the V2 A9 Pro Max 2.0 identities `2,1`, `2,14`
  and `2,27`, while the local tables still enable lighting and/or stage
  colours. `1,62` also has HUB `BottomButton: false` while the local model
  exposes a bottom button and the report documents six records. Some of the
  read-only recognised F1/X1/A9 entries have the same `DpiRgb` mismatch.
  `PROTOCOL.md` records owner lighting/stage-colour writes for `1,62`, so the
  vendor flag may be incomplete or refer to a narrower capability. These need
  reconciliation against owner evidence before either the controls are removed
  or the HUB audit is treated as authoritative.
- **Other explicit feature flags.** HUB's `middleDpiButton` flag on local
  read-only VXE V3 `2,72` and V3 Pro `2,73` is not represented (those entries
  have `button_remap` disabled), and the Bitmouse `DpiToggle` and fast-trigger
  flags are not exposed as controls. These do not add write paths today, but
  they are missing capability work rather than verified parity.
- **Split-axis DPI.** HUB explicitly sets `XyDpi: false` for Bitmouse `2,8`,
  `2,19` and the verified `2,22`. The app has no split-axis capability flag and
  can present/select separate X/Y values. The new overview now displays
  `dpi × dpi_y` when they differ. The owner evidence for `2,22` covers stage
  writes but not separate-axis behavior; verify before release.
- **Rotation firmware minima.** HUB's `sensorAngle` policy has per-identity
  firmware gates (for example `2,78`/`2,83` at 1.30 and the `2,54` 3.00
  fallback). The controller currently checks model permission plus a valid row,
  not the minimum firmware. Older firmware could expose a valid-looking row
  without supporting rotation.
- **HUB identities without local mappings.** The inventory contains 198
  identities not represented in the local tables. The new search list is only
  a supported-device list; this is now stated in the docs. Bitmouse feature
  discovery, reverse scrolling, 13K mode, turn-around, glass mode, LOD 26,
  frame sync and the Bitmouse wheel-guard table remain research candidates,
  not app features.
- **Experimental readings are not hardware-confirmed.** The issue rows only
  prove valid zero/off values. Nonzero wheel guard and DPI-toggle cases are
  synthetic unit-test data. The Bitmouse reply decoder has no hardware capture
  in the repository. No owner has confirmed these readings' physical effects.
- **Vendor naming and sensor differences.** Local names are not always HUB's
  names. The more substantive examples are `2,133` (local `MAD R`, HUB
  `MAD R+`) and `2,19` (local `VXE Dragonfly R2` with `Unknown sensor`, HUB
  `VXE R2 SE NK` with PAW3315). `2,83`, `2,72`, `2,73` and several spacing
  variants also differ. These are user-visible but do not add write paths.
- **HUB supports a wider capability set than this branch exposes.** The
  Compx wheel guard is gated for more identities and the Bitmouse feature
  masks and wheel-guard firmware table cover more models than the three
  selected V1 readbacks. Treat the branch as an audit/research update, not
  feature parity with ATK HUB.

## Release readiness

The code-level checks pass: **342 unit tests**, Ruff, mypy, documentation and
version checks, and GTK smoke runs on Broadway, Wayland and X11. The previous
audit fixes (profile ordering, report safety, queue recovery, stale UI edits,
refresh handling and low-battery latching) still pass their regression tests.

The branch is **not yet ready for a 0.9.23 release** unless the outstanding
HUB capability conflicts are accepted as documented limitations or resolved
with owner/hardware evidence. The missing owner confirmation for the
experimental readings, split-axis DPI and rotation firmware gates is the main
remaining risk. This review did not bump the version, edit a release, or merge
into `main`.
