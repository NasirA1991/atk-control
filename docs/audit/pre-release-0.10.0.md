# ATK Control 0.10.0 pre-release engineering report

> **Versioned release candidate:** `release/0.10.0-rc1` is the local,
> owner-testable 0.10.0 candidate. See [Release candidate
> 0.10.0-rc1](#release-candidate-0100-rc1) and the [owner acceptance
> checklist](owner-acceptance-0.10.0-rc1.md). The sections below record the
> earlier review stages.

## Release candidate 0.10.0-rc1

This candidate starts from `integration/0.10.0-rc-prep` at `f20ea8b` and adds
the issue #29 save-confirmation hardening, the 0.10.0 version and AppStream
metadata, refreshed screenshots and release validation. No merge, tag, release
or package publication was performed.

### Issue #29: VXE R1 SE+ CID/MID 2,32

The attached report decoded as the existing experimental `2,32` profile
(PAW3395SE, firmware 3.15, one 1300 DPI stage, lighting and six button
records). The contributor's later owner-sequence feedback reported broad
success with one intermittent error while saving a sensor sampling mode change.
The reporting version and exact error text were not included, and the final
status' 1200 DPI differs from the report's 1300 DPI.

The write path now retries one incomplete profile or sensor-mode readback
without repeating the setting write, checks the receiver identity again before
a retry, and reports an unconfirmed persistence separately from a rejected or
confirmed-unsaved change. New tests use the raw issue report registers and
cover delayed sensor readback, transient profile replies, persistent reply
loss, and a receiver identity change during retry. `2,32` remains experimental
until the targeted sensor-mode/power-cycle retest and clearer per-control
evidence arrive.

### Validation

- 481 tests pass; Ruff, mypy, documentation links, version sources, generated
  device list, AppStream, desktop entry, shell syntax and workflow YAML checks
  pass.
- GTK smoke passes on X11, Wayland and Broadway, and the installed Flatpak runs
  the same smoke test without device access.
- The local AppImage (executed at 0.10.0), Arch package and rendered stable AUR
  package build successfully. The isolated GNOME 50 Flatpak builds, installs
  and runs its CLI and packaged GTK smoke test; the host AppStream media worker
  lacks JPEG-XL, so local AppStream compose was skipped while the source
  metadata passed `appstreamcli validate`. The release workflow remains the
  authoritative compose check.
- The screenshot gallery is regenerated at 0.10.0 with the new
  `scripts/generate_screenshots.py`; the README and screenshot documentation no
  longer call them development previews.

### Remaining acceptance gates

The owner must evaluate the candidate, and the maintainer must decide whether
to accept the documented linked-axis restriction on verified `2,67` and `2,22`.
The targeted `2,32` retest is still open. Physical Bitmouse V2/power-cycle
persistence, B1 captures and real desktop panel scaling remain hardware
evidence gaps. The known no-P0 status, known limitations and compatibility
notes are documented in the changelog and the owner acceptance checklist.

## Integration decision

**Proceed with candidate evaluation. Hold publication.** This check covers
`review/release-candidate-0.10.0` through `d1af886` and the subsequent fixes
on `integration/0.10.0-rc-prep`. Earlier sections below retain the findings
from their respective revisions. The local Flatpak validation gap is closed.

### What was independently verified

- All 471 tests passed on the reviewed branch. The integration suite passed
  all 473 tests both at 0.9.22 and in a disposable 0.10.0 source archive.
- Compared with `main` at `3a4d9f5`, all 56 local profile IDs and support
  levels, 26 CLI commands and their options, six preference keys and seven
  original tray IDs remain. The integration adds two preference keys, eight
  styles and the optional capability probe. Preserving an ID does not mean
  every control has identical availability.
- The release rehearsal used the proposed changelog and a new AppStream entry
  in a disposable tree. The simulated version check, release notes, staged
  install and uninstall, archive, AppImage and Flatpak builds and all three
  artifact checksums passed. Both packaged CLI and GUI version commands
  reported 0.10.0. Local Arch and rendered stable AUR packages built from
  the rehearsal sources. The development PKGBUILD also built against a local
  Git checkout using the existing 0.9.22 tag.
- The installed Flatpak used an isolated user directory, Flatpak Builder
  1.4.12 and GNOME 50. The packaged GTK smoke test passed with device access
  disabled on both Wayland and X11. The host suite also passed on Broadway.
  This validates window construction and simulated device states. Physical
  Flatpak HID access and desktop panel rendering were outside this test.
- Ruff, mypy, generated device list, documentation, shell syntax, desktop
  entry, AppStream and workflow YAML checks passed. No GitHub-hosted workflow
  or publication action ran as part of this independent check.

### Corrections and remaining decisions

The release renderer previously accepted a candidate heading as the final
release. The bump script also accepted a relabelled previous AppStream entry.
Regression tests now cover both. The GTK harness no longer needs a second
well-known D-Bus name, so the Flatpak workflow can test the installed client
without broadening its permissions.

The proposed release notes and [hardware guide](../HARDWARE.md#verified)
now explicitly describe linked X/Y DPI for VXE R1 NK (2,67) and R1 SE+
HyperCore 26K (2,22). Keep the conservative gates pending an owner decision.
Physical Bitmouse V2 behavior, power-cycle persistence and native panel scaling
still need evidence. The development version remains 0.9.22. The actual
changelog, AppStream entry, version change, merge and tag require release
authorization.

## Original engineering review

Prepared on `review/comprehensive-pre-release-0.10.0`, based on
`fix/edit-recovery-0.10` at `8d02ec0`.

This pass did not release, merge into `main`, bump the application version,
create a tag, publish a package, or modify physical mouse settings. Physical
MAD R+ work was read-only: status, full refresh, live poll, identity and
profile reads.

> **Release-candidate update:** The later release-candidate stage is documented
> under [Release-candidate preparation](#release-candidate-preparation). It
> incorporates the integration follow-ups and the final release-candidate
> fixes. The current gates are listed there.

## Verdict

The software is materially safer and the packaging paths are better covered
than the starting branch. **I found no new P0 wrong-target write or settings-
loss path in the reviewed code.** The previously reported edit-recovery and
receiver-safety defects remain fixed.

**0.10.0 is not tag-ready yet.** The intentional pre-release blockers are:

- version sources and the first AppStream entry still describe `0.9.22`, and
  `CHANGELOG.md` has no `0.10.0` section;
- physical Bitmouse V2 validation and power-cycle persistence are still
  outstanding;
- the documented HUB/owner conflicts (`2,67`/SE split-axis, `1,62` bottom
  button and lighting, `2,8` AthleticsMax timing) still need owner decisions;
- the full Flatpak build/install was not exercised here;
- a few P2 packaging/maintenance issues remain (below).

The branch is ready for Codex review and, after the release-version step and
the owner/physical gates, for release-candidate preparation.

## What was implemented

### Configuration and desktop integration

- A deeply nested JSON preference file no longer crashes startup; corrupted
  preference loading still returns defaults.
- A user-owned read-only preference directory (for example `0500`) is no longer
  silently made writable. Group/other bits are still removed from permissive
  directories, but owner read-only bits are preserved.
- Autostart entries now resolve an actual launcher: `APPIMAGE`,
  `ATK_CONTROL_LAUNCHER` from the installed wrapper, `atk-control` on `PATH`,
  or the known user/system/source locations. The old bare
  `Exec=atk-control --tray` entry is migrated only when it is the exact legacy
  file; custom autostart files are untouched.
- Autostart writes are atomic, retain a safe mode, and are disabled/refused
  inside Flatpak. The Flatpak application menu now disables the autostart
  action as well as the Preferences switch.
- Per-user, custom-prefix and AppImage desktop launchers carry the installed
  runtime path. Literal `%` characters are escaped for Desktop Entry syntax.
- `install.sh` records the runtime launcher path in the generated wrapper, and
  the source checkout launcher does the same for local development.

### Packaging and installation

- AppImage desktop metadata now uses the app ID (`io.github.atkcontrol.AtkControl`)
  for both the desktop file and `.appdata.xml`; appimagetool validates it
  successfully instead of warning/failing on a filename-to-CID mismatch.
- AppImage includes the licence and a pinned, checksum-verified type2 runtime
  (`20251108`, SHA-256 `2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d`).
- AppImage and Flatpak build scripts reject a version argument that differs
  from `atk_control/config.py`.
- CI now builds and validates the AppImage and checks
  `python3 scripts/device_list.py --check`; the release AppImage job installs
  the AppStream validation tools so its check is deterministic.
- `scripts/device_list.py --check` now exists and fails without rewriting a
  stale `docs/devices.csv`.
- The guided installer reports the actual scope for Flatpak (user) and AUR
  (system), records state before host udev setup so a failed sudo/udev step
  cannot leave an untracked installation, and rejects an AUR install when the
  AUR package version differs from the requested release.
- The staged-install tests verify all runtime modules, desktop metadata,
  icons, udev rules and licence. Custom-prefix DESTDIR installs use the
  runtime launcher in the desktop entry.

### Performance and resource use

- A successful connect no longer immediately performs an extra live poll after
  the full snapshot it already emitted.
- V1 stage-colour groups are read once per two-stage group; a four-stage full
  read drops from 22 to 20 simulated HID reads.
- `set_performance_mode()` no longer pays a duplicate outer target check before
  calling the guarded `set_sensor_mode()`. The inner pre-write and final
  identity/profile checks remain.
- The hidden-mode comment now reflects reality: the slower cadence still
  performs target-checked live reads; it is not battery-only.

### Hardware identity and HUB metadata

- Live ATK HUB Web is still **3.2.37**; all five pinned module digests still
  match. No newer model identities were found.
- `2,133` now uses the HUB name **MAD R+** instead of the older local **MAD R**.
- Bitmouse V2 `2,19` now displays the HUB read-only label **VXE R2 SE NK** and
  **PAW3315** (the owner report called it Dragonfly R2), while remaining
  strictly read-only until the raw report arrives.
- New fixture coverage exercises the previously under-specified V1 verified
  variants: VXE R1 Pro `2,8` and VXE R1 NK `2,67`.

### Documentation and UI

- Added [the feature-parity matrix](../FEATURE_PARITY.md) with implemented,
  read-only, vendor-identified and evidence-gated features.
- Added a compact [engineering review archive](README.md) and replaced the
  individual audit rows in the main guide table with feature-parity and archive
  links.
- Updated the hardware/protocol references for the two model-label corrections.
- Fixed the AppStream description that still said “three distinctive icon
  styles”; it now says fifteen.
- Documented that Flatpak cannot edit host autostart entries.

No layout, artwork or user-visible page design was changed. Existing
screenshots were inspected for the overview, Device, Preferences and tray
chooser; they still match the current UI and the monochrome contrast fix.

## ATK HUB findings

The live entry point was rechecked on 2026-12-20. The five pinned files have
the same SHA-256 digests as the checked-in research, and the generated
inventory still has:

- **254** filter identities: 167 Compx and 87 Bitmouse;
- **231 named identities** (161 Compx, 70 Bitmouse), with 23 generic `Mouse`
  rows skipped;
- **56 local profiles**: 7 verified, 23 experimental, 26 read-only;
- **175 additional HUB-only names**, which remain read-only labels.

HUB now also fetches mutable `mouse-upgrade.json`, `mouse-endurance-v2.json`
and `axon-type.json` resources. They matched the embedded fallbacks on this
date, but they bypass the pinned module digests. Future gate changes should be
reviewed as evidence, not imported automatically.

The detailed feature classifications are in
[the feature-parity matrix](../FEATURE_PARITY.md). The main outcomes are:

- Existing verified write paths are unchanged for the supported controls.
- Bitmouse B1 advertisements and DPI-toggle probing remain opt-in read-only
  discovery.
- Bitmouse angle, reverse scrolling, sensor offset, turn-around, glass mode,
  far distance, frame sync and LOD 26 are vendor-identified or safe-read
  candidates without a local decoder; none is a write path.
- Compx fast-trigger timing, sensor-center and dynamic-sensitivity reads are
  known vendor paths but need captures before being exposed.
- HUB FF04 Compx filters still cannot establish the local FF02 report-8
  transport; separate Waizowl, Holtek, Hechi and Evision providers are outside
  the current support boundary.

## Model-specific questions

### ATK F1 V3 Ultimate+ — CID/MID `1,62`

The owner report shows six button records and lighting/stage-colour controls.
HUB disables `BottomButton` and `DpiRgb` for this identity. The existing LED
exception preserves the owner-tested lighting path, while the bottom button is
still omitted by the HUB flag. No new owner reply was available to resolve the
conflict. Keep the current conservative behavior and obtain an explicit
bottom-button/lighting retest before changing it.

### SE, PAW3311 and PAW3315 X/Y DPI

HUB derives `XyDpi` from its sensor list: PAW3395SE, PAW3311, PAW3315 and
CORE26K are linked-axis, while PAW3395/Ultra, PAW3950 family and PAW3955
Master are not. The local resolver already enforces that rule, including the
verified VXE R1 NK `2,67` and VXE R1 SE+ `2,22`. That is a deliberate
restriction relative to the old 0.9.22 behavior and still needs owner
confirmation before release; no code change was made.

### Bitmouse V2

The seven verified variants have owner evidence in the model table and
dedicated regression fixtures now cover the V1 R1 Pro and V1 R1 NK cases that
were previously only covered indirectly. The B1 advertisement map, DPI-toggle
state and read-only probe remain intact. Real B1 captures and physical V2
validation of the new safety/edit-recovery paths are still required.

### AthleticsMax firmware gate

HUB applies `cordedMode` firmware thresholds to Competitive MAX; the local
resolver currently uses the model/sensor flag plus the `AthleticsMax` metadata.
Owner evidence for `2,8` firmware 1.20 writes mode 2 despite HUB having no
`cordedMode` entry. This is a real policy difference, not a safe automatic
change. Keep it documented and ask the owner to confirm.

## Packaging validation

Executed locally in temporary directories or with a separate fake release
server:

- staged system install, per-user install, custom-prefix DESTDIR install;
- install/uninstall upgrades and module presence;
- local `makepkg -f --nodeps` from the checkout: package `atk-control 0.9.22-1`
  contains `capabilities.py`, `hub_data.py`, `tray_icons.py`, desktop/udev
  integration and both CLI wrappers;
- AppImage build with the pinned appimagetool/runtime, AppStream validation and
  `atkctl version` through `--appimage-extract-and-run`;
- local fake-release guided-installer tarball install/uninstall and
  failed-sudo state preservation.

Not executed:

- full Flatpak build/install (`flatpak-builder` and the GNOME 50 runtime/SDK are
  not installed on this host); the manifest and module layout were inspected
  and simulated only;
- final AUR publication (read-only/no release);
- GUI screenshots through an actual tray host.

Remaining packaging issues:

- `pyproject.toml` still exposes console scripts without shipping the `data/`
  tree or pip dependencies. This is explicitly unsupported, but the metadata is
  misleading to a pip user.
- `get.sh --uninstall` removes the shared host udev rule for user/flatpak
  installations, while `uninstall.sh --user` intentionally leaves it. A shared
  rule can affect another installation; this policy should be made explicit.
- CI covers AppImage but not a Flatpak or PKGBUILD build.
- Flatpak's sandboxed autostart is disabled; users must add it manually.

## Upgrade and configuration compatibility

No migration is required for released 0.9.22 preferences:

- all six 0.9.22 keys remain; two new keys default to colour mode and enabled
  status colours;
- all seven 0.9.22 tray style IDs remain in order; eight new styles are
  appended;
- invalid, missing or wrong-typed values fall back safely;
- deep recursion, malformed JSON, unreadable files and read-only directories are
  handled without crashing or blindly widening permissions;
- an exact legacy autostart entry is upgraded; custom entries are preserved.

“Quad Cell” was never in the 0.9.22 release; it existed only on an unmerged
pre-release gallery branch and falls back to Hex.

No configuration-load or startup path writes physical mouse settings. The
pending-write queue starts empty and is populated only by user actions.

## Performance results

- Idle worker, hidden mode, fake controller, 10.2 s: **11 wakes (~1.08/s) and
  2.34 ms CPU**, versus v0.9.22 **255 wakes (25/s) and 10.71 ms CPU**. The
  remaining wake is the 1 s unplug-path check.
- MAD R+ V1 read-only medians: full refresh **161.81 ms**, live poll
  **44.03 ms**, identity/profile reads **8.94 ms** each.
- The 1 s unplug check is the dominant idle wakeup; removing it would slow
  unplug detection, and measured CPU is already negligible.
- Tray updates are content-gated; an unchanged update is ~0.044 ms, a battery
  change ~1.05 ms, and rendering all six native sizes across 15 styles is
  0.31–1.02 ms per content change.
- GTK signature gating keeps unchanged updates at ~6 µs; no periodic GTK timers
  were found.
- No-mouse reconnect handling remains exponential with a 60 s hidden cap and
  4 s foreground cap; no busy loop or callback churn was measured.

Write latency was not re-measured in this pass because no physical writes were
authorized. Earlier owner-ready MAD R+ observations are recorded in
[confirmed-edits-review-0.10.md](confirmed-edits-review-0.10.md): polling
~214 ms, DPI ~122 ms, debounce/Motion Sync ~168 ms, profile save ~670 ms.

## Test and check results

- **461 unit/integration tests pass** (`python3 -m unittest discover -s tests`).
- New coverage includes configuration corruption/read-only permissions,
  autostart resolution/migration/Flatpak gating, staged and custom-prefix
  packaging, AUR preflight/state handling, device-list `--check`, stage-colour
  read de-duplication, performance-mode target budget and post-connect polling.
- Ruff and mypy (20 source files) pass.
- Documentation checks pass; device-list `--check` passes; version sources
  agree at the intentionally unchanged `0.9.22`.
- GTK smoke passes on Wayland, X11 and GTK4 Broadway.
- AppImage build, AppStream tree validation and AppImage CLI execution pass.
- Local AUR package build passes; staged install/uninstall tests pass.
- Flatpak build was not executed.

## Regressions versus 0.9.22

No preference-loss or startup crash regression was found. The intentional
behavior changes that should be part of the upgrade notes are:

- **Linked-axis DPI:** HUB’s sensor rule makes independent X/Y DPI read-only on
  SE/3311/3315/CORE26K sensors, including verified VXE R1 NK `2,67` and VXE R1
  SE+ `2,22`. This is vendor-supported behavior but removes an earlier V1
  capability and needs owner confirmation.
- **HUB lighting/bottom-button exclusions:** some experimental profiles lose
  lighting or bottom-button controls where HUB explicitly disables them. The
  previous owner exceptions for the reviewed LED paths remain; `1,62` bottom
  button still needs reconciliation.
- **More conservative write confirmations:** extra HID reads make safety-critical
  edits slower; no functional write path was removed beyond the HUB gates.
- **Hidden mode** runs at a slower cadence, and the tray chooser intentionally
  has 15 styles instead of the old seven. Quad Cell was pre-release only.

## Proposed 0.10.0 release plan

The following is proposed text for the eventual changelog and GitHub release.
It is not applied here because the version and tag must remain under separate
review/authorization.

### Proposed changelog section

```markdown
## 0.10.0 — YYYY-MM-DD

- Added a unified hardware capability resolver and expanded read-only ATK HUB
  recognition to 231 named identities, including 175 label-only entries.
- Added receiver identity/profile protection, post-write confirmation, stale
  edit cancellation, snapshot recovery and stronger reset/save safety.
- Expanded the tray chooser to 15 styles, retained the original seven style IDs,
  retired the pre-release Quad Cell style and improved monochrome contrast.
- Reworked the README and hardware guides, added a searchable device list, a
  feature-parity matrix and an engineering review archive.
- Improved configuration startup, autostart resolution and Flatpak behavior.
- Hardened AppImage metadata/runtime pinning, release validation, staged
  installers, AUR preflight checks and the guided installer state.
- Included read-only HUB metadata corrections for MAD R+ (2,133) and VXE R2 SE
  NK (2,19); no new writable profile was promoted.
```

### Proposed GitHub release description

> ATK Control 0.10.0 is a safety- and compatibility-focused release. It unifies
> hardware access decisions, expands read-only ATK HUB recognition, strengthens
> receiver/profile/write confirmation and recovery, and expands the tray
> chooser to 15 styles. The MAD R+ has been physically validated for polling,
> DPI, debounce, Motion Sync, profile switching/save and reconnect; Bitmouse V2
> and power-cycle persistence still need physical validation. Seven variants
> remain verified; read-only HUB labels do not imply write support. See the
> upgrade notes for linked-axis DPI and lighting restrictions.

### Breaking changes and upgrade notes

- Existing 0.9.22 preferences are preserved; no config migration is required.
- Linked-axis DPI restrictions for SE/3311/3315/CORE26K sensors, including
  `2,67` and `2,22`, need owner acceptance before upgrading if those users rely
  on independent X/Y DPI.
- HUB-derived lighting/bottom-button exclusions may remove controls on
  experimental profiles; the F1 V3 `1,62` conflict remains open.
- Flatpak autostart is disabled; users add a host autostart entry manually.
- Pre-release Quad Cell and custom legacy layouts are not part of the stable
  0.9.22 configuration.
- Autostart entries using the exact 0.9.22 template are migrated; custom files
  are left alone.

### Known limitations

- Seven verified variants, 23 experimental and 26 read-only profiles; 175
  HUB-only names are inspection labels, not tested devices.
- No macros, firmware flashing, receiver pairing, import/export or factory
  reset. Use ATK HUB for those.
- Receiver checks are not atomic; same-CID/MID physical swaps cannot be
  distinguished, and direct USB links do not perform receiver identity reads.
- Bitmouse B1 and nonzero Compx discovery reads remain synthetic-only.
- Physical V2 and power-cycle persistence remain outstanding.
- Full Flatpak build/install and real desktop tray hosts are not validated in
  this pass.
- Pip installation is unsupported.

### Hardware support statistics

- 231 named HUB identities: 161 Compx and 70 Bitmouse.
- 56 local profiles: 7 verified, 23 experimental, 26 read-only.
- 175 additional HUB-only read-only labels; 23 generic HUB rows skipped.
- Verified variants: ATK MAD R+, ATK A9 Ultimate, ATK A9 Ultra Max 2.0
  Tri-Mode, ATK A9 Plus 3.0, VXE R1 Pro (V1), VXE R1 NK (V1) and VXE R1 SE+
  (HyperCore 26K).

### Release checklist

1. Codex reviews this branch and accepts or rejects each change.
2. Resolve the owner conflicts and V2/physical validation requirements.
3. Add the 0.10.0 CHANGELOG section and first AppStream release entry.
4. Run `scripts/bump-version.sh 0.10.0` and verify
   `python3 scripts/check_versions.py --tag v0.10.0`.
5. Run the full test suite, static checks, documentation/device-list checks and
   GTK smoke tests after the version bump.
6. Build and validate AppImage, Flatpak and AUR packages through the release
   workflow; confirm checksums and the AUR package contents.
7. Tag the reviewed commit, publish the GitHub release and AUR package, and
   verify the published assets.

### Roadmap

- **0.10.1:** physical V2 fixes, host-udev/shared-rule policy, pip metadata
  clarity, Flatpak/AUR build coverage, and any regressions found during release
  validation.
- **0.11.0:** safe read-only Bitmouse/Compx feature discovery from captured
  responses, additional verified local profiles and any owner-approved new
  write paths. Do not add speculative setters.

## Codex review and next actions

Codex should:

1. Review and accept the branch diff; focus on the autostart/Flatpak behavior,
   AppImage metadata/runtime pinning and the controller guard changes.
2. Obtain owner confirmation for F1 V3 `1,62` bottom-button/lighting, the
   linked-axis SE/3311/3315/CORE26K policy (especially `2,67` and `2,22`) and
   the `AthleticsMax` `2,8` difference.
3. Perform physical Bitmouse V2 validation and power-cycle persistence checks.
4. Decide whether to accept the remaining P2 packaging items or fix them before
   release.
5. Perform the version bump, CHANGELOG/AppStream entry, release build and tag
   only after the above gates.

**No release, merge, version bump, tag or physical write was performed in this
pass.**

## Release-candidate preparation

Prepared on `review/release-candidate-0.10.0` on 2026-12-20. The branch starts
from `integration/0.10.0` at `d2251b3`. The requested branch and worktree
already existed with commit `c2b52ef` (`Fix guided system installs and add
Flatpak validation coverage`); that commit was preserved, independently
reviewed, and this pass added `2ba3804`, `45a463a`, the review report and the
smoke-isolation follow-up. No release, tag, merge, version bump, package
publication, system-wide dependency installation, or physical mouse write was
performed in this pass.

### Findings from the independent review

The integration commits `32381d2`, `f11a773`, `9b85aa3` and `d2251b3` were
checked against their claimed behavior:

- **Malformed and private autostart files:** invalid UTF-8 is skipped without
  aborting startup, symbolic links are not migrated, and an existing private
  mode is preserved. The new tests exercise each case.
- **Launchers and desktop entries:** installed wrappers resolve a home
  directory containing spaces, `$`, and `%`, and an installed desktop file
  with those characters passes `desktop-file-validate`. The generated Exec
  value decodes back to the exact literal path through GLib's key-file and
  argument parsers.
- **Shared udev policy:** user tarball and Flatpak uninstalls leave the shared
  host rule in place and print the explicit `uninstall.sh --udev-only`
  follow-up. The old destructive removal path is gone.
- **AppImage isolation:** the package tree, tool, and runtime are created
  under one private temporary directory, the runtime checksum is verified
  before use, and the staged checkout's `AppDir` is no longer deleted. A full
  AppImage build was repeated in the release dry run below.
- **System tarball installation:** `get.sh` now invokes `install.sh` through
  `sudo` for the system scope. A staged end-to-end run of the tarball path,
  using a fake `sudo` and real installer, completed and recorded
  `METHOD=tarball`/`SCOPE=system`; the matching staged uninstall removed the
  staged files and state file.
- **Flatpak validation coverage:** the integration follow-up's validation
  workflow was inspected. It validates package metadata, builds the bundle,
  installs it per user, and runs both version commands. Independent review
  found that the release workflow's Flatpak job installed `flatpak-builder`
  without the AppStream/desktop validation packages used by that workflow;
  this was fixed in `45a463a`.
- **Release tooling:** no existing defect was found in the rendered release
  notes or version-sync checks. A new guard was added because the bump script
  could previously replace the old first AppStream version if the maintainer
  forgot to insert the new release entry.

No new P0 wrong-target write or settings-loss defect was found. The earlier
review's packaging P2s that are now resolved are the shared host-udev policy,
AppImage temporary storage, and release-history safety. The remaining P2
items are listed below.

### Implemented fixes

- `2ba3804` makes `bump-version.sh` validate `MAJOR.MINOR.PATCH`, require the
  first AppStream release entry to already be the target version, and update
  only that entry. Missing entries can no longer overwrite the previous
  release's history. New tests cover refusal, successful version updates and
  invalid versions; the tests derive the current version so they remain valid
  after a release bump.
- `45a463a` adds the missing AppStream and desktop-file validation tooling to
  the release Flatpak job, and adds a static manifest test for the full
  package copy, wrappers, desktop/AppStream/icon/license integration,
  StatusNotifier permissions, `--device=all`, source path and the validation
  workflows' dependencies.
- The GTK smoke harness now points `XDG_CONFIG_HOME` at a temporary directory.
  A validation run had created a preferences file in the invoking user's real
  config; that file was removed, and re-runs on all three backends left the
  real config untouched.
- The release-candidate preparation also verified the pre-existing `c2b52ef`
  system-install and Flatpak-workflow changes rather than replacing them.

### Remaining regressions and compatibility changes

All 56 local profiles from 0.9.22 remain and no verified profile was demoted.
The local support counts are still **7 verified, 23 experimental and 26
read-only**. The 175 additional HUB-only names are read-only inspection
labels, not tested devices. The two metadata changes are the `MAD R` →
`MAD R+` label for `2,133` and `VXE Dragonfly R2` → `VXE R2 SE NK` with
`PAW3315` for the read-only Bitmouse `2,19`.

| Previously verified variant | 0.9.22 → 0.10 behavior |
| --- | --- |
| ATK MAD R+ `2,54` | All controls remain; rotation is gated at firmware 3.0, which the owner hardware reports. |
| ATK A9 Ultimate `1,3` | Controls remain; the reviewed lighting exception preserves the owner-tested LED path despite HUB's `DpiRgb` false. |
| ATK A9 Ultra Max 2.0 Tri-Mode `1,37` | No capability loss found. |
| ATK A9 Plus 3.0 `2,34` | No capability loss found; lighting was not a local write path before. |
| VXE R1 Pro `2,8` (V1) | No capability loss found. |
| VXE R1 NK `2,67` | Independent X/Y DPI is now linked by the SE sensor rule; polling, DPI, lighting, buttons and other controls remain. |
| VXE R1 SE+ `2,22` (HyperCore 26K) | Independent X/Y DPI is now linked; other documented controls remain. |

The 26 commands in the 0.9.22 CLI and their options remain; the command set is
unchanged. `caps`, `status` and support reports now include capability
access/read-only detail, and `caps` has the opt-in read-only `--probe`.
Existing preference keys remain; `tray_color_mode` and `tray_status_colors`
are new. All seven 0.9.22 tray identifiers remain in their original order,
with eight new identifiers appended. Existing config files, installation
methods (AUR, Flatpak, AppImage, source and tarball) and verified write paths
remain.

The functional differences are classified as follows:

- **Intentional improvements:** explicit HUB read-only labels, the capability
  resolver, protected profile/receiver checks, write readback, stale-edit
  cancellation, recovery behavior, the 15-style tray chooser, safer
  autostart, special-character installation paths, AppImage isolation and
  system-tarball installation.
- **Intentional hardware safety restrictions:** SE/3311/3315/CORE26K
  linked-axis DPI, HUB `DpiRgb`/`BottomButton` gates, zero-debounce removal
  for applicable models, unmapped lift-off locking and firmware-gated
  rotation/Competitive MAX.
- **Compatibility change requiring documentation:** the verified `2,67` and
  `2,22` split-axis loss; the experimental lighting and bottom-button
  exclusions; Flatpak autostart remaining host-managed; and the removal of the
  pre-release Quad Cell style (never part of 0.9.22). The release notes below
  record these.
- **Genuine regression requiring correction:** none found. The split-axis
  change is vendor-supported behavior, but its effect on two verified models
  still needs owner acceptance. No other 0.9.22 preference, CLI command,
  installation method or verified write operation disappeared.
- **Unresolved hardware evidence:** the F1 V3 `1,62` bottom-button/lighting
  discrepancy, the `2,8` Competitive MAX firmware policy, Bitmouse V2 and
  B1 physical behavior, power-cycle persistence, and real tray-host scaling.
- **Accepted limitation:** macros, firmware flashing, receiver pairing,
  import/export and factory reset remain outside ATK Control; receiver checks
  are not atomic across same-CID/MID swaps and direct USB links do not perform
  receiver identity reads. Pip installation remains unsupported and is
  documented as such.

### Flatpak validation

The manifest was reviewed for runtime/SDK 50, package layout, Python/GTK
dependencies, entry points, desktop/AppStream/icon installation, tray D-Bus
names, `--device=all`, sandbox behavior, autostart disabling, configuration
persistence and upgrade/uninstall behavior. The GNOME runtime supplies
Python/PyGObject/GTK4/libadwaita/pycairo; `dbus-python` is built from the
pinned source archive. The full `atk_control` and `data` trees are copied by
the manifest, so the new capability, HUB-data and tray-icon modules are
included. A static test now locks in that package-copy and permission set.

The Flatpak validation workflow added in `c2b52ef` is the intended pre-release
gate. It runs manually or when a `flatpak` label is added to a pull request,
validates metadata, builds the bundle with `packaging/flatpak/build.sh`,
installs it per user and runs `atkctl version` plus `atk-control --version`.
The release Flatpak job now also installs AppStream tooling.

**No local Flatpak bundle was built in this pass.** `flatpak-builder` and the
GNOME 50 runtime/SDK are not installed on this host; no system-wide
dependencies were installed. The workflow has not yet run because it is only
on this review branch: a manual dispatch attempt returned HTTP 404 because
`workflow_dispatch` requires the workflow on the default branch. Static
validation, manifest tests and workflow checks passed. The actual GNOME
runtime/SDK build and launch remain a release gate.

### Release automation dry run

A disposable clone of this branch was updated in a temporary directory to
simulate the full 0.9.22 → 0.10.0 transition. The following succeeded:

- the guarded bump updated `atk_control/config.py`, `pyproject.toml`,
  `PKGBUILD` and the AUR git template to 0.10.0 while preserving the previous
  AppStream entries;
- `check_versions.py --tag v0.10.0`, `release_notes.py 0.10.0`,
  `check_docs.py`, `device_list.py --check` and AppStream validation passed;
- all 471 tests passed at the simulated version;
- a source archive whose directory root was `atk-control-0.10.0/` included
  the new modules, workflows, tests, license and audit report;
- SHA256SUMS generation, AppImage generation with the pinned runtime and
  tool, the AppImage CLI version check, a local `makepkg -f --nodeps` package
  at 0.10.0, and rendered stable AUR PKGBUILD generation all succeeded;
- the staged system tarball install and uninstall, plus the existing
  installer/upgrade regression tests, passed.

The missing-AppStream-entry refusal, invalid-version refusal and missing
CHANGELOG-section failure are covered by unit tests. The dry-run AppStream
history retained 0.9.22 and earlier entries. No simulated version changes were
made on the development branch. Flatpak generation, the real AUR publication
action and the actual GitHub release workflow were not run.

The remaining release-maintenance items are the pip metadata warning in
`pyproject.toml`, the lack of a PKGBUILD/AUR build in routine CI, and the
need to refresh the documentation screenshots after the final version bump;
none of these is a new wrong-target write or settings-loss defect.

### Final user-experience and tray review

The GTK smoke suite passed on X11, Wayland and Broadway. The Xvfb wrapper was
not present on this host, so the suite was run against the available
displays instead; it was not a product failure. The harness now uses an
isolated preferences directory. The approved visual design was not changed.

The Overview, Buttons, Performance, DPI, Lighting, Device and Preferences
pages and the tray chooser were inspected in the current screenshots and
through the demo/synthetic states. The first-run, no-mouse, experimental,
read-only, unknown, multiple-device, permission, support-report, failed-edit,
tray-chooser, start-minimized and low-battery journeys have explicit
messages or controls. The Device page already combines the support notice,
support-level summary, per-feature `Read-only`/`Unavailable` values, the
configuration-devices card and the per-page read-only reasons. Adding another
block of compatibility prose there would duplicate the notice and the
individual lock messages, so no visual change was made.

The 15 tray styles were rendered and inspected at native sizes, including 16,
20, 22, 24, 32, 48 and 64 px, with low, normal, full, charging, unknown and
disconnected states. They were also inspected in light and dark monochrome
modes with status colours on and off. The charging cue is cyan and there is
no lightning bolt, as approved; the old seven identifiers and keyboard
navigation remain. No clipping or unreadable state was found. Real KDE
Plasma/GNOME StatusNotifier hosts, fractional scaling and panel-background
compositing still require manual owner testing.

The current documentation screenshots show the pre-release
`0.10.0-dev` footer while source version remains `0.9.22`. That is expected
for the review branch; final screenshots should be refreshed or explicitly
accepted after the release bump.

### Remaining hardware compatibility decisions

| Issue | 0.9.22 behavior | 0.10 behavior and evidence | Practical effect and disposition |
| --- | --- | --- | --- |
| F1 V3 Ultimate+ `1,62` bottom button | Bottom-button control existed (experimental support). | HUB says `BottomButton` and `DpiRgb` false; the owner report shows six buttons and lighting. The reviewed LED exception keeps lighting; bottom is omitted. | Experimental; no verified user loses it. Needs an explicit owner retest before changing. Patchable in 0.10.1; not a release blocker. |
| VXE R1 NK `2,67` and R1 SE+ `2,22` X/Y | Independent X/Y DPI was available. | HUB's SE/CORE26K sensor rule links the axes; the resolver enforces it. | Verified users lose an existing setting. Owner acceptance and release-note disclosure are required; no code reversion is justified by current evidence. |
| VXE R1 Pro `2,8` Competitive MAX | Mode 2 was writable in the owner's 1.20 evidence. | HUB has no `cordedMode` entry for this identity; the resolver retains the model/flag policy and records the difference. | Experimental policy difference; needs owner confirmation. Not a release blocker. |
| Independent X/Y restrictions | All local sensors could use separate X/Y. | SE/3311/3315/CORE26K are linked, including verified `2,67` and `2,22`. | Safety restriction, not a write-safety defect. Owner decision required before release. |
| Bottom-button availability | Local six-record path existed. | HUB `BottomButton` disables it on affected profiles; `1,62` is the unresolved conflict. | Experimental only; not blocking. |
| DPI lighting exceptions | Local lighting rows were available for local profiles. | HUB `DpiRgb` false hides lighting on affected experimental profiles; reviewed exceptions preserve `1,3`, `1,62` and Bitmouse `2,1`. | No verified loss. Needs owner-led confirmation for the affected experimental models; patchable. |
| Bitmouse B1 discovery | No B1 advertisement/probe path in 0.9.22. | 0.10 adds opt-in read-only `caps --probe`; no B1 physical capture exists. | Unknown B1 features remain undiscovered. Needs a real B1 capture; not a release blocker. |
| Unmapped lift-off levels | Values outside the known map were not safely restorable. | The app detects the level and locks writes so the original value is not lost. | Accepted safety improvement; a new hardware capture is needed to expose the level. |
| Rotation firmware gates | Model-level rotation availability. | HUB/owner minimums apply; MAD R+ requires 3.0 and was tested at 3.00. | Older firmware users may lose rotation writes; already verified users at 3.00 are unaffected. Owner evidence supports the gate. |

Bitmouse V2 and power-cycle persistence remain physical evidence gaps. The
seven verified variants have existing evidence, but the new V2 safety and
edit-recovery paths have not been exercised on a physical V2 device. These
are **Hardware evidence**, not P0 code defects; the release notes must keep
the limitation visible.

### Proposed 0.10.0 release communication

**Proposed tag:** `v0.10.0`

**Proposed release title:** ATK Control 0.10.0 — Broader recognition, safer controls

Proposed `CHANGELOG.md` section (not applied):

```markdown
## 0.10.0 — YYYY-MM-DD

- Recognizes 231 named ATK/VXE identities: 7 verified, 23 experimental and
  26 read-only local profiles, plus 175 additional ATK HUB names shown only as
  read-only labels.
- On VXE R1 NK (2,67) and R1 SE+ HyperCore 26K (2,22), new DPI values must use the same X and Y resolution.
- Added a unified capability resolver so unavailable and read-only settings
  are explained consistently, while unknown devices remain blocked from
  writes.
- Strengthened hardware safety with receiver and profile checks, post-write
  confirmation, stale-edit cancellation, recovery after failed edits and
  safer reset/save behavior.
- Redesigned the tray icon chooser with 15 styles, retaining the original
  seven style IDs, cyan charging indication, monochrome modes and status
  colours.
- Improved installation and upgrades: system tarball installation, shared
  udev-rule handling, special-character paths, malformed autostart handling,
  AppImage isolation and pinned tool/runtime checks, Flatpak validation
  coverage and AUR version preflight.
- Refreshed the README, screenshots, hardware guides, feature-parity matrix,
  searchable device list and audit archive.
- Included read-only HUB metadata corrections for MAD R+ (2,133) and VXE R2
  SE NK (2,19); no new writable profile was promoted.
```

Proposed GitHub release description:

> ATK Control 0.10.0 is a recognition, reliability and safety release. It
> adds 175 read-only ATK HUB identities, makes capability decisions
> consistent across the app, strengthens device/profile/write confirmation
> and recovery, and expands the tray chooser to 15 styles. Existing verified
> controls remain, with linked-axis DPI on SE-family sensors and documented
> vendor lighting/bottom-button limits.
>
> Seven variants are verified, 23 are experimental and 26 local profiles are
> read-only; the additional HUB names are inspection labels, not tested or
> fully supported devices. Macros, firmware updates, receiver pairing,
> import/export and factory reset remain in ATK HUB. See the upgrade notes
> for the `2,67`/`2,22` split-axis change and the known hardware-validation
> limits.

Upgrade notes:

- Existing 0.9.22 preferences, tray identifiers and installation methods are
  preserved. Exact legacy autostart entries are migrated; custom entries are
  left alone.
- Independent X/Y DPI is now linked on SE/3311/3315/CORE26K sensors,
  including the verified VXE R1 NK `2,67` and R1 SE+ `2,22`. This is based on
  ATK HUB sensor data and needs owner acceptance before publication.
- HUB-derived lighting and bottom-button exclusions may remove controls on
  experimental profiles. The `1,62` bottom-button conflict and the `2,8`
  Competitive MAX policy difference remain documented owner questions.
- Flatpak cannot write host autostart entries; users should add a host entry
  manually. Quad Cell was only a pre-release style and is not part of 0.10.0.
- Rotation and Competitive MAX firmware minimums can make those controls
  read-only on older firmware.

Known limitations:

- Seven verified variants; 23 experimental variants; 26 local read-only
  profiles; 175 additional read-only HUB labels. Do not describe this as 231
  fully supported mice.
- Bitmouse V2 physical behavior, B1 feature discovery and power-cycle
  persistence still need hardware evidence. Nonzero Compx discovery reads and
  B1 advertisements are synthetic-only.
- Receiver checks are not atomic; a same-CID/MID physical swap cannot be
  distinguished, and direct USB links do not perform receiver identity reads.
- No macros, firmware flashing, receiver pairing, import/export or factory
  reset. Pip installation is unsupported. Full Flatpak build/install, real
  tray-host scaling and final screenshot version refresh remain release
  validation items.

### Proposed 0.11.0 roadmap

No large feature was implemented in this assignment. The next cycle should
start after the 0.10.0 release gates are closed.

| Priority | Candidate | User benefit and evidence | Risk and first investigation |
| --- | --- | --- | --- |
| 1 | Expand read-only HUB feature discovery | Reverse scrolling, turn-around, frame sync, far distance, wheel-guard reads, sensor-center/offset and dynamic sensitivity have identified vendor paths and affect many identities. | Low write risk. First capture and replay real B1/V2 advertisements and the relevant Compx rows; expose only verified read decoders behind the opt-in probe. |
| 2 | Configuration backup and restore | Users can preserve app preferences and per-device settings across installs. No new hardware writes. | Low safety risk. Define a versioned, validated schema; exclude onboard mouse contents unless separate audited codecs exist. Add import/export tests and clear failure messages. |
| 3 | Per-device preference and receiver management | Remember settings when more than one receiver or cable is present and make selection less ambiguous. | Moderate complexity. Persist identity-scoped preferences, display the active receiver consistently, and test reconnect/swap behavior without widening receiver identity assumptions. |
| 4 | Verified-profile expansion | More local profiles and physical verification directly improve the supported ratio and confidence. | Needs owner devices/captures. Start with Bitmouse V2/B1 and the remaining documented SE variants; never promote on a HUB name alone. |
| 5 | Setters for wheel guard, reverse scrolling and dynamic sensitivity | High user value if the decoders and firmware gates can be established. | Higher risk. Do not implement until captures, unit/endianness, readback and owner tests are available; keep read-only discovery first. |
| 6 | Receiver configuration/pairing and battery history | Useful for some users, but vendor evidence and safety are weaker; battery reads are already verified. | High risk or low incremental value. Keep pairing out of ATK Control until a later reviewed cycle; consider battery reporting improvements only after user demand. |

The first investigations for Codex after 0.10.0 should be: capture a real
Bitmouse B1/V2 feature advertisement and reverse-scrolling response, capture
the Compx sensor-center/dynamic-sensitivity and wheel-guard rows against the
HUB implementation, and draft the versioned backup/restore schema. These
produce the most evidence for the least write risk.

### Prioritized release blockers

- **P0 — must fix before release:** None found. No new wrong-target write or
  settings-loss path remains.
- **P1 — strongly recommended before release:** Run the Flatpak validation
  workflow on the integrated branch and fix any build/launch failures before
  tagging. Obtain owner acceptance (or an explicit documented exception) for
  the `2,67`/`2,22` linked-axis change. Complete the release-version,
  CHANGELOG and AppStream steps and the corresponding review/tag process.
- **P2 — suitable for 0.10.1:** Add a PKGBUILD/AUR build check to routine CI;
  clarify or remove the unsupported pip metadata; refresh release screenshots
  to the final version; exercise the AUR publication job before relying on
  it.
- **P3 — suitable for 0.11.0 or later:** the read-only discovery expansion,
  backup/restore, multi-device preference work and verified-profile expansion.
- **Hardware evidence required:** Bitmouse V2/new safety paths, power-cycle
  persistence, B1 captures, the `1,62` bottom-button/lighting retest, the
  `2,8` firmware policy decision, unmapped lift-off level mapping and real
  KDE/GNOME tray-host scaling.
- **Accepted limitations:** macros, firmware flashing, receiver pairing,
  import/export and factory reset; non-atomic receiver identity checks;
  direct-USB receiver reads; pip remains unsupported.

### Recommended next steps for Codex

1. Review the branch diff, especially `2ba3804` and `45a463a`, and accept or
   reject the two release-tooling hardening changes.
2. Once the workflow is on the default branch, trigger the Flatpak validation
   workflow by manual dispatch; alternatively use a pull request carrying the
   `flatpak` label. Record the actual build and fix any GNOME 50/runtime
   failures before release.
3. Obtain the owner decision on the verified `2,67`/`2,22` linked-axis
   behavior and on the `1,62`/`2,8` model evidence. Do not silently revert a
   conservative HUB restriction.
4. After authorization, add the 0.10.0 CHANGELOG and first AppStream entry,
   run `bump-version.sh`, the complete checks, the release dry run, the
   Flatpak build and the tag. Verify the GitHub assets, SHA256SUMS and AUR
   publication.
5. Keep physical V2/B1/power-cycle and real tray-host checks as explicit
   release notes or follow-up work; no further general code audit is needed
   before the release decision.

### Final answer to the release question

If 0.10.0 were to be released tomorrow, no known P0 code defect would prevent
it. What would prevent a *responsible* release is the unfinished release
process and one high-priority packaging validation: the version, CHANGELOG
and AppStream release entry are still deliberately at 0.9.22, and the Flatpak
bundle has not yet been built and smoke-tested. The owner must also accept or
document the verified `2,67`/`2,22` split-axis restriction. Physical Bitmouse
V2/power-cycle, B1, `1,62`/`2,8` and real tray-host evidence do not require
blocking the release when the supported/experimental/read-only distinction
and limitations are stated honestly.

### Validation log

- `python3 -m unittest discover -s tests`: **471 tests pass**; simulated
  release version 0.10.0 also passed the same suite.
- Ruff and mypy (20 source files) pass.
- Documentation link check, generated device-list check and version-source
  check pass; version remains `0.9.22`.
- AppStream validation, desktop-entry validation, shell syntax checks and
  workflow YAML parsing pass.
- GTK smoke passes on X11, Wayland and Broadway with an isolated
  `XDG_CONFIG_HOME`. The Xvfb wrapper was not installed; the equivalent
  existing display backends were used.
- End-to-end staged system tarball install/uninstall with `get.sh` and a fake
  `sudo` passed, including state-file handling.
- Release dry run passed for version bump, release notes, source archive,
  AppImage, local Arch package, stable AUR PKGBUILD rendering and SHA256SUMS.
- Flatpak build/launch, AUR publication and real desktop tray-host validation
  were not executed; the workflow dispatch returned the default-branch
  requirement described above. They are explicitly listed as remaining gates.

## Independent integration check

The `integration/0.10.0` branch includes the three reviewed commits through
`734e3d1`. The release remains on hold. This section updates the earlier
findings for the integrated checkout.

### Hardware and vendor evidence

I retrieved the five reviewed files from the live ATK HUB 3.2.37 distribution.
All five matched the reference copies byte for byte. Regenerating the Python
catalog and Markdown inventory reproduced both checked-in files exactly.
The two corrected labels agree with the filters. Compx 2,133 is MAD R+ and
Bitmouse 2,19 is VXE R2 SE NK with PAW3315. The latter remains read-only.
The generated CSV contains 231 named entries across 7 verified, 23 experimental,
26 local read-only and 175 HUB-only variants. No additional writes were enabled.

The connected MAD R+ initially did not respond. After it woke, seven samples
per operation gave median full and live reads of 160.92 ms and 43.99 ms on
firmware 3.00. Profile 1 and 1,000 Hz were unchanged. This pass used read-only
operations. The [earlier hardware tests](confirmed-edits-review-0.10.md)
cover edits on a previous revision.

### Corrections after review

- Invalid UTF-8 in a legacy autostart entry raised an exception during startup.
  Migration now skips malformed entries and symbolic links, and keeps a
  private entry private. The desktop command accounts for both key-file and
  argument escaping.
- A literal dollar sign in a home directory broke installed launchers. Both
  installed commands now run from outside the checkout in a regression test
  using a path with spaces, a dollar sign and a percent sign.
- Removing a user tarball or Flatpak with the guided installer now leaves
  shared host permissions intact and prints [removal instructions](../INSTALLATION.md#update-or-remove).
  This avoids breaking another installation. Remove the rule separately
  when no longer needed.
- The AppImage build uses a private temporary directory for its staging tree,
  tool and runtime. The default tool download is checked before being made
  executable. The build no longer deletes a checkout's existing AppDir.

### Validation and remaining decisions

All 465 tests passed with 60% statement coverage. GTK smoke tests passed on
Wayland, X11 and Broadway. Ruff, mypy, shell syntax, desktop entry, AppStream,
documentation, version and generated catalog checks passed. I built the local
Arch package and AppImage without installation or publication, verified the
three new modules in both and ran both AppImage version commands. The version
remains 0.9.22 for these development builds.

The Flatpak builder and GNOME 50 SDK were unavailable. The Flatpak uninstall
test uses a stub and cannot verify a real bundle. A full Flatpak build and
launch, real tray host scaling, physical Bitmouse V2 tests and power-cycle
persistence remain open. The model-specific evidence questions above remain
unchanged. Keep the current capability gates pending owner evidence.
