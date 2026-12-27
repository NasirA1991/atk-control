# 0.11 integration log

## 26 December 2026

The integration branch starts at `4dc724f`. The measurements below cover
native source builds on one shared Linux host with synthetic devices.
No physical mouse, installed Flatpak or published AppImage was tested.

| Commit | Accepted change | Check |
|---|---|---|
| 8520748 | Recheck DPI data and targets on edits, handle lost profile-switch replies, retry only known V2 reads at transport level | 11 of 12 proposed checks failed on the original code. All 12 and a stale V2 range-probe check passed after the fix. |
| d5d607e | Isolate packaged Python entry points | Five GUI and CLI invocations in temporary package trees |
| cbc5982 | Limit RF identifiers, discovery paths and lock details | Synthetic privacy tests |
| c3eca35 | Correct catalogue counts and dry-run help | Documentation checks |
| 93aef47 | Copy enrollment data separately and reuse validated, unchanged games | Rollback, revision and rescan tests |
| eec07d2 | Keep identical visible game rows, including file warnings | GTK refresh tests and UI smoke |
| a5acf1e | Explain locked polling and shared local names, hide internal hint identifiers | GTK smoke |
| cbc5ed2 | Inspect nine additional Bitmouse identities with exact USB matching | Capture-derived fixtures, invalid payloads, read-only checks |
| c33e4d3 | Refresh the screenshot gallery | Isolated GTK rendering |
| 26128f5 | Reduce allocations and cache repeated arguments within each optional file scan | Synthetic process directories and alias tests |

### Performance

| Operation | Reference | Integrated | Method |
|---|---:|---:|---|
| Assign a game with 5,000 stored | 37.51 ms | 10.54 ms | 16 edits per build, including atomic save |
| Rescan 5,000 unchanged games | 61.78 ms | 32.61 ms | 16 rescans per build |
| Refresh an unchanged page of 1,000 games | 14.67 ms | 0.16 ms | 30 calls per build |
| Refresh when the visible games change | 10.87 ms | 11.55 ms | 30 calls per build, no demonstrated benefit |
| Scan 500 synthetic processes, 50 emulators | 4.76 ms | 2.15 ms | CPU time, two batches of 30 samples |
| Window appears | 362.6 ms | 345.6 ms | 12 warm paired starts against v0.10.4 |
| Device name appears in title | 393.8 ms | 385.9 ms | Same launches |
| Visible proportional memory | 90,105 KiB | 90,334 KiB | 350 ms after title update |

The first five rows compare with `4dc724f`. GTK refresh times exclude the
search debounce and drawing. The last three use a virtual X11 display and
alternating launch order with a warm-up per build. The startup differences
are small relative to run variability. These results do not establish a
whole-app speedup or predict USB response times.

### Decisions and follow-up

- Keep the simpler page-level refresh optimization. Reusing individual rows
  across reordered lists adds handler and focus bookkeeping. Keep checking
  real filter changes and long sessions.
- Keep standard path resolution. A custom recursive symlink resolver increases
  the risk of misidentifying a game. No new background timers were added.
- Keep the original first-state save timing until there is reproducible
  evidence that deferring it helps without risking recovery or persistence.
- Keep existing support actions and profile target placement. Review the
  refresh interval clamp separately for customized intervals below the live
  interval. Defaults remain unchanged.
- Only the read-only ZERO profile accepts a 17-byte config and maps its
  fine lift-off levels. The other eight new profiles leave levels unmapped.
  Retain the existing A9 Plus write gates. Defer receiver LED polling, broad
  sensor-mode decoding and changed system row lengths pending device evidence.
- Validate on physical hardware before release. The safety checks add reads
  during explicit DPI edits. Check latency, persistence and reconnects with a
  wired mouse and receiver. The tests do not establish real firmware behavior.

The integrated suite passed 896 unit tests, 492 launcher checks, 22 external
GTK checks, 10 dialog lifetime cycles and 4,480 simulated game sessions.
The session harness recorded 1,974 expected simulated writes and zero unexpected
writes. Documentation, generated device list, version agreement, GTK smoke,
Ruff and mypy checks passed.
