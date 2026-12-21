# Engineering review archive

This directory keeps the technical evidence and independent reviews behind ATK
Control. Older reports describe the branch and commit they reviewed; they are
historical evidence, not current release instructions. The latest pre-release
gate is listed first.

## Release readiness

- [0.11.0 release-readiness report](0.11.0-release-readiness.md) — current
  follow-up validation, resolved audit findings, performance and packaging
  evidence, remaining owner gates and the manual test checklist.

## Integration review

- [0.11.0 reliability review](0.11.0-reliability-review.md) — interim independent
  hardware and detection review, launcher coverage, stale-library safety,
  synthetic scale measurements and the isolated `fix/0.10.2-hardware` branch.
- [Independent refinement checks and next game tests](refinement-checks-0.11.md)

- [0.11.0 integration, safety checks and next steps](integration-0.11.md)
- [0.11.0 refinement review](refinement-0.11.md) — independent review fixes,
  opt-in Steam launch observation, performance, full Flatpak/AppStream
  validation and the remaining limits.

## Game Profiles (Beta) checks

- [Independent design review](game-profiles-review.md) — the shared GameMode
  limitation, local library/identity boundaries and session/recovery design
  review.
- [Performance comparison](game-profiles-performance.md) — feature-off and
  armed GameMode measurements against the 0.10.0 baseline, plus HID counts and
  the repeated-cycle resource check.
- [Flatpak verification](game-profiles-flatpak.md) — portal v4 access, session
  and library behavior inside the unchanged sandbox with `--nodevice=all`.

## 0.10.0 review series

- [Performance and efficiency baseline](performance-baseline-0.10.0.md) —
  measured startup, idle, UI, HID and a 30-minute stability run for source,
  AppImage and Flatpak, including the confirmed tray-chooser retention defect.
- [Pre-release engineering review](pre-release-0.10.0.md) — consolidated
  findings, implemented fixes, measurements, feature parity and release plan.
- [Owner acceptance checklist](owner-acceptance-0.10.0-rc1.md) — the short
  read-only and optional write checks for the locally testable 0.10.0
  candidate.
- [0.10 release-readiness review](release-readiness-0.10.md) — receiver, HID
  traffic, tray UI and release blockers.
- [Confirmed-edits review](confirmed-edits-review-0.10.md) — post-write
  confirmation, stale-session handling and physical MAD R+ evidence.
- [Receiver safety follow-up](receiver-review-0.10.md) — simulated pairing
  changes during edits, saves and live reads.
- [Hardware-safety review](hardware-safety-review-0.10.md) — independent review
  of the 0.10 safety follow-up and remaining blockers.
- [0.10 technical review](technical-review-0.10.md) — capability audit, HUB
  3.2.37 evidence, defects and roadmap.
- [Tray picker review](tray-picker-review-0.10.md) — chooser redesign, icon
  comparison, monochrome contrast and validation.

## ATK HUB research and inventory

- [Ultra Long Range Mode](ultra-range.md) and [model matrix](ultra-range.csv) — vendor evidence and read-only implementation plan.
- [Ultra Long Range Mode implementation and hardware verification](ultra-long-range-hardware.md) — MAD R+ read/write check, scope and limits.
- [Ultra Long Range Mode performance assessment](ultra-long-range-performance.md) — foreground probe cost and background-read checks.

- [ATK HUB Web protocol notes](hub.md) — feature gates, protocol findings and
  offline research tools.
- [HUB follow-up review](hub-followup-review.md) — readback verification,
  capability conflicts and outstanding owner questions.
- [Identity inventory](catalog.md) — generated comparison of HUB identities
  with the local model tables.
- [Feature-parity matrix](../FEATURE_PARITY.md) — prioritized parity status and
  read-only opportunities.

## Earlier reviews

- [0.9.22 technical review](technical-review.md)
- [0.9.22 finding resolutions](resolution.md)

## Research tools

- [HUB catalog generator](hub_catalog.py)
- [Offline audit probes](probes.py)

[Back to all guides](../README.md) · [Back to the project](../../README.md)
