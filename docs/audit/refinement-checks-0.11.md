# Independent refinement checks · 21 December 2026

Reviewed `feature/0.11.0-refinement` at `cc64e49` against `5abd3fd`.
Fixes are on `review/0.11.0-refinement`. The version stays at 0.10.0.

## Findings and changes

| Finding | Change |
|---|---|
| An enabled flag could survive loading a store without consent. An open prompt could apply to a different mouse. | Require stored consent and check the original enrollment when accepting the dialog. |
| The GUI could attach an observer without a linked Steam game. The scope fallback could report unrelated titles in CLI output. | Cache eligible IDs per rule, filter before creating unit proxies and restrict published observations. No eligible links means no observer. |
| A native Steam directory without its activity log could wait forever. | Try the scope fallback at startup. An explicitly selected diagnostic log can still be created later. |
| Rotation or truncation could look like every game exiting. Reused unit paths could accept late callbacks. | Break observation continuity on a log gap. Check callback ownership across unit recreation and manager changes. |
| Long bursts repeatedly copied the remaining file buffer. | Advance an offset through the batch and enforce line limits across complete and partial records. |
| Flatpak disabled the visible switch but the CLI and saved rules could still try host observation. | Gate GUI initialization and CLI entry using runtime markers. No permission changes. |
| Two buttons could start the same session. | Show the suggested action once. Label the alternative with its profile when it differs. |

The [updated screen](../screenshots/game-profiles.png) uses simulated data.
The session manager and HID write paths are unchanged in this follow-up.

## Evidence

- 709 original application tests passed. The revised suite passed 719 tests,
  including synthetic logs, private D-Bus and controlled child processes.
  All 26 design tests passed. Ruff, mypy, version and documentation checks passed.
- Native GTK smoke passed. Ten dialog cycles and three library scans stayed at
  288 GTK widgets per cycle. Icon loading and invalidation passed. The earlier
  30-minute run belongs to the [previous review](refinement-0.11.md).
- Rebuilt the bundle with the isolated GNOME 50 SDK and inherited VIPSHOME
  override. AppStream generation succeeded. Ran the GTK smoke script against
  the built application tree using the Platform runtime, X11, Cairo and
  disabled devices. Mesa logged GPU initialization warnings. Smoke passed.
  No installed package was replaced.
- No mouse, game or launcher was started by this review. See the prior
  [Faugus incident](refinement-0.11.md#operational-incident). The two paths
  exist. Their contents may have changed since the incident. Do not assume
  all files are disposable.

## Next validation

Use a native checkout with two linked Steam titles. Run
`./atkctl detect-games --duration 300` before launching either game. This
command opens no mouse. Compare against the same test with `--source scopes`.
Check a native title, a Proton title, a launcher that stays open, overlap,
relaunch and a crash. Keep only aggregate outcomes and delays. A suggestion
must disappear when evidence is lost. A stale event must never start a
session. No physical switching is required for these checks.

Live Steam coverage remains unverified. Keep title-based actions manual.
GameMode can independently activate one selected profile. A successful
suggestion does not prove that a tracked helper's lifetime matches gameplay.
