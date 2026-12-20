# ATK Control 0.10.0 pre-release engineering report

Prepared on `review/comprehensive-pre-release-0.10.0`, based on
`fix/edit-recovery-0.10` at `8d02ec0`.

This pass did not release, merge into `main`, bump the application version,
create a tag, publish a package, or modify physical mouse settings. Physical
MAD R+ work was read-only: status, full refresh, live poll, identity and
profile reads.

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
