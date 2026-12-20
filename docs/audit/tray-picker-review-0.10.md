# Tray picker review and implementation for 0.10

Reviewed `origin/feature/tray-gallery-v2` at `172a678` against its main base
`3a4d9f5`. The implementation is on `review/tray-picker-0.10.0`, based on
`integration/0.10-docs` at `6dcf8ac`.

No version, tag, release or merge was made. No physical mouse setting was
changed. The receiver identity findings in
[receiver-review-0.10.md](receiver-review-0.10.md) remain separate release
blockers and were not changed by this UI work.

## Summary

The feature branch supplied useful artwork and native tray rasters, but its
Preferences gallery was not the requested picker. It showed 48 and 22 px
duplicates for every style, added preview-state and background selectors, and
put appearance controls inside the style grid. Its charging decoration also
added a bolt and moved numerals. It retained a weak Quad Cell style.

This branch keeps the shared Cairo renderer, the original seven style IDs and
the new icon concepts. It implements the compact selected-style row, a
dedicated accessible chooser, and a separate appearance card. Quad Cell is
retired, and charging no longer changes geometry.

## Feature branch assessment

| Area | Finding | This branch |
| --- | --- | --- |
| Shared artwork | A pure Cairo `tray_icons` module supplies the SNI icon and preferences previews. | Ported. |
| Native rasters | 64, 48, 32, 24, 22 and 16 px are advertised. | Ported. |
| Style IDs | The original seven IDs and the new concepts are useful. | Ported eight new styles; Quad Cell retired. |
| Preferences gallery | Duplicate 48/22 px tiles, preview-state and background dropdowns, and a selected-style sentence repeat the same task. | Replaced with the compact selected row and chooser. |
| Appearance controls | Colour and status-colour preferences are valid, but should not be mixed into style selection. | Kept as a separate Tray appearance card. |
| Charging | A bolt and a 3 px number offset changed geometry; charging should only recolour the existing meter or number. | Glyph and offset removed; cyan is the charging colour. |
| 0.10 permission gates | The feature branch was based before 0.10. Its tray class would replace the integration branch's `capabilities.snapshot_ranges` fallback, feature-access menu key and per-feature permission checks. | Integration's 0.10 tray logic retained and covered by regression tests. |
| Screenshots | The feature branch explicitly left the old seven-style screenshots in place. | Preferences, tray gallery and chooser refreshed from the demo app. |

## Preferences and chooser

The Tray icon card now contains only the selected 32 px preview, its style
name and **Change…**. A separate **Tray appearance** card contains the colour
or monochrome choice and the monochrome status-colour switch. The page no
longer has the 48/22 preview grid, preview-state control or preview-background
control.

The chooser is a modal libadwaita dialog:

- One 32 px preview and short name for each of the 15 styles.
- One sample level (76% battery) throughout.
- A single selected checkmark, moving with the keyboard selection.
- Responsive four-to-two-column FlowBox layout.
- Arrow-key navigation, Enter to choose, Escape or the close button to cancel.
- Accessible names for the grid, every choice and the selected preview.

## Quad Cell decision

Quad Cell was evaluated at native 16 and 22 px against a simpler four-segment
meter. The current four-cell grid has partial fills that become mushy at those
sizes. The discrete alternative is crisper but still only offers four coarse
levels, overstates low readings and duplicates the role of Signal bars and
Stacked.

![Quad Cell and simpler four-segment meter at 16 and 22 px](tray-picker/quad-comparison.png)

**Recommendation: retire Quad Cell.** This leaves 15 styles. A stored
`tray_icon_style` value of `quad` (or any unknown value) sanitizes to the
default Hex gauge, so older preferences remain loadable.

## Charging and battery states

The charging bolt and the charging-only numeral offset are removed. Charging
now changes the existing meter or number to cyan without changing geometry.
The same geometry/colour contract is kept for 0%, 9%, 28%, 76%, 100%,
charging 0/100%, unknown and offline states at 16, 22, 32 and 64 px.

![Native tray sizes at 76% battery](tray-picker/native-sizes.png)

Colour, light-monochrome and dark-monochrome modes are retained. In light or
dark monochrome with the explicit Status colours switch off, the rendered icon
has no chromatic pixels and charging remains geometrically identical to the
idle state. The tray tooltip still says “charging”, and the main-window battery
status is unchanged.

![Battery states at 32 px, including charging without a glyph](tray-picker/battery-states.png)

## Before and after

The current integration gallery showed seven large tiles. The feature branch
replaced it with the reviewed 16-tile gallery, including the duplicate 48 and
22 px previews and its simulation controls.

![Current Preferences before this branch](tray-picker/current-preferences-before.png)

![Feature branch gallery before this branch](tray-picker/feature-gallery-before.png)

The resulting Preferences card is compact, and the chooser provides one
accessible preview per style:

![New compact Preferences and separate appearance card](../screenshots/preferences.png)

![New tray icon chooser](../screenshots/tray-chooser.png)

## 0.10 preservation

The controller, capabilities resolver, CLI, worker, device list and merged
consumer documentation are unchanged. The tray still:

- uses the controller-supplied capability snapshot when available;
- uses feature access for polling, DPI, profiles, motion sync, ripple and
  straight-line actions;
- invalidates its menu layout when feature access or the live model changes.

The existing 0.10 permission tests continue to pass, and new checks cover
style/appearance changes in a read-only state and the supplied capability
snapshot. The receiver-review identity failures remain open and are not
masked by this branch.

## Verification

- **428 tests pass**; 16 regression tests were added for native icon states,
  charging geometry/colour, monochrome opt-out, the appearance preferences,
  old-style fallback, tray capability use, tooltip text and the retired style.
- **Ruff** and **mypy** pass for 20 source files.
- **Documentation checks** pass; version sources remain `0.9.22`.
- **GTK smoke** passes on Wayland, X11 and GTK4 Broadway. The smoke covers
  the compact Preferences row, appearance reverts, the chooser, its single
  selection marker, its keyboard handlers and the absence of the old
  preview/simulation controls.
- Screenshots use demo data and temporary configuration, with the footer
  override used for the existing 0.10 development previews.
- No physical mouse writes or settings changes were made. The actual SNI host
  rendering on KDE Plasma and GNOME AppIndicator, including fractional
  scaling, still needs a manual desktop check.

## Release blockers outside this UI branch

1. [Receiver safety review](receiver-review-0.10.md): identity changes during
   target checks, save paths and live reads remain release blockers.
2. The previously recorded owner/HUB evidence decisions remain open.
3. A real StatusNotifier host must be checked visually at native and
   fractional scales; the pytest/GTK smoke can verify structure but not the
   panel host's chosen raster.

## Recommended follow-ups

- Verify the chooser and tray rasters on KDE Plasma and GNOME AppIndicator at
  100% and fractional scale factors.
- Run an AT-SPI screen-reader pass over the chooser and style row.
- If the style list grows further, consider adding group headings while
  keeping a single selected marker and a single keyboard grid.
- Keep the exact-source checks for the charging alpha mask so future artwork
  cannot reintroduce a geometry-changing charging badge.

## Conclusion

The feature branch's tray artwork was a useful starting point, but the
Preferences implementation, charging geometry and Quad Cell did not meet the
brief. The compact selector, dedicated chooser, 15 preserved styles, cyan
charging and refreshed screenshots are ready for independent review on
`review/tray-picker-0.10.0`. The branch is not release-ready because the
separate receiver-safety blockers remain and the real tray hosts still need
manual validation.

## Independent integration review

Reviewed `e4dafb0` on top of the consumer guides. The compact Preferences row and separate chooser keep 15 styles available without filling the page with duplicate previews. Quad Cell falls back to Hex gauge. The charging indicator uses colour without adding a glyph.

Two issues appeared when opening the chooser in a running GTK window. Dark monochrome previews almost disappeared against the dark desktop. The custom Enter handler also checked the focus hierarchy backwards and returned false when an icon tile held focus. GTK could still process the key separately. The original smoke test exercised the handler without a focused tile.

| Dark icons on a dark desktop | After adding a light preview background |
| --- | --- |
| ![Low contrast before the fix](tray-picker/mono-before.png) | ![Dark artwork on light samples](tray-picker/mono-after.png) |

The integration branch gives monochrome previews a contrasting background in both Preferences and the chooser. The panel icon itself stays transparent. The Enter handler now accepts a focused tile and leaves unrelated controls alone. The updated smoke test covers both focus paths and colour-mode changes.

The branch also includes the [receiver fix](receiver-review-0.10.md). The injected changes sent zero commands to the replacement identity and rejected both mixed live snapshots. All 432 unit tests passed, along with Wayland and X11 GTK smoke tests, Ruff, mypy, device catalog, version and documentation checks. Physical receiver latency, scaled tray rendering in desktop panels and owner verification remain open.
