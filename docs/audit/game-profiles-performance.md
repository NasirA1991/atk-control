# Game Profiles performance comparison

**Candidate:** `feature/game-profiles` at `b910c0c` (the implementation commit
that precedes this documentation commit). **Baseline:** the audit worktree at
`audit/performance-baseline-0.10.0`, commit
`7f92e73027f72fe2bed0841f1fd622bd38c4a99c`, using the 0.10.0 application code.

This is a lightweight comparison of the new feature off versus armed with an
optional GameMode rule. It does not repeat the completed audit's entire
30-minute suite. Where the absolute numbers below differ from the completed
0.10.0 baseline (branch `audit/performance-baseline-0.10.0`, commit
`7f92e73027f72fe2bed0841f1fd622bd38c4a99c`, report
`docs/audit/performance-baseline-0.10.0.md` on that branch), the reason is
sample duration, load and governor; the same-session quick baseline is the
direct comparison.

## Method

The audit branch's `scripts/benchmarks` were copied into a temporary copy of
the feature tree. The audit branch was not merged or cherry-picked. The
feature's benchmark copy only added page/session fields to the measurement
probe and the optional `game_profiles` page to the navigation list; production
code and the feature tree were not modified by the benchmark.

The same-session runs used `atk_bench.py quick`: three startup runs, a 15-second
visible idle sample (Wayland), and a 20-second UI navigation/stability run. The
host was CachyOS, kernel 7.3.7-2-cachyos, Ryzen 7 5800X3D, 16 logical CPUs,
Wayland/KDE, Python 3.14.10, GTK 4.24.2, libadwaita 1.10.0, with the `powersave`
CPU governor. Load averages were 3.44 for the 0.10.0 baseline, 2.62 for the
feature-off run and 2.82 for the armed run. All runs used isolated temporary
XDG directories, no instrumentation in production code, and no physical mouse.

"Armed" seeds an enrollment with `automation.enabled=true` and target 1 in the
isolated store before launch. The benchmark's private session bus has no
GameMode portal, so the armed measurement captures the optional observer
watching an absent source; it does not claim a live active portal. A separate
run of the production app on the host session bus checked the real portal.

The HID probe is the audit's in-memory MAD R+ fake transport. It exercises the
production worker and records every write; no physical HID device is opened.

## Startup and idle

| Scenario | Window map median | State ready median | Idle CPU | Idle PSS | Idle RSS | Threads | FDs | Context switches / 15s | Timer FDs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.10.0 quick baseline | 0.440 s | 0.501 s | 0.000% | 119.5 MiB | 175.1 MiB | 28 | 25 | 3 | 0 |
| Feature, automatic off | 0.457 s | 0.518 s | 0.071% | 123.6 MiB | 180.3 MiB | 28 | 25 | 2 | 0 |
| Feature, automatic armed | 0.447 s | 0.519 s | 0.000% | 123.5 MiB | 180.4 MiB | 28 | 25 | 5 | 0 |

The off case still builds the local profile page, service and session manager;
only the GameMode observer is inactive. The armed case adds the one observer.
No run reported timer descriptors. The small off-vs-armed CPU and memory
differences are within the observed single-run variation.

For context, the completed audit's 5-run source startup was 0.403 s window map
and 0.454 s state ready, with a 60-second visible idle at 110.1 MiB PSS,
0.068% CPU, 14 threads and 25 FDs. Those conditions are not the same as this
quick run (and the thread count varies with sample timing), so they are not
used as the regression delta.

Raw: [baseline quick](game-profiles-performance/baseline-quick.json),
[feature off](game-profiles-performance/feature-off-quick.json),
[feature armed](game-profiles-performance/feature-armed-quick.json).

## UI and resource accumulation

The UI probe navigates the pages, opens and closes the tray chooser, and hides
and shows the window. The feature copy additionally navigates the new
`game_profiles` page and records session-manager fields.

| Scenario | UI CPU mean | UI PSS | Python objects start -> final | GTK widgets start -> final | Tray chooser weakrefs after 3 cycles |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.10.0 quick baseline | 2.52% | 75.3 MiB | 32,058 -> 32,944 | 229 -> 370 | 3 |
| Feature, automatic off | 2.64% | 79.3 MiB | 34,443 -> 35,328 | 280 -> 421 | 3 |
| Feature, automatic armed | 2.64% | 79.0 MiB | 34,578 -> 35,466 | 280 -> 421 | 3 |

- The feature adds **51 GTK widgets and about 2,400 Python objects at startup**
  for the page, controls and game-library state. It does not increase the
  per-cycle growth: 885–888 objects and 141 widgets in both feature runs, versus
  886 objects and 141 widgets in the 0.10.0 baseline.
- The known tray style-chooser retention issue remains exactly at 3 live
  weakrefs after three open/close cycles in every run. It is pre-existing and
  outside this feature's scope.
- The new Game Profiles page switch median was **0.033 ms** over 10 samples in
  both feature runs. Common page medians were in the same sub-millisecond range
  as the baseline.
- In the UI samples, the off session manager stayed `idle` with no timer and an
  inactive observer. Armed stayed `waiting` with the observer running and still
  no session timer. There were no accumulating timers across three bursts.

The session manager also has a focused 15-cycle unit test that starts and ends
a session repeatedly: after every cycle there are no scheduled timers, no
pending worker requests, and the observer was started only once.

## HID polling

The candidate's fake-transport counts match the completed baseline exactly,
with zero writes in every scenario:

| Probe | Baseline calls | Candidate calls | Writes |
| --- | ---: | ---: | ---: |
| Read cost | 47 | 47 | 0 |
| Visible, 35 s | 1 discover, 47 device-path checks, 16 identity, 3 firmware, 16 profile, 55 EEPROM, 13 battery, 13 receiver-online | Identical | 0 |
| Hidden, 35 s | 1 discover, 36 device-path checks, 3 identity, 1 firmware, 3 profile, 16 EEPROM, 2 battery, 2 receiver-online | Identical | 0 |
| No device, 15 s | 7 discover | 7 discover | 0 |

Raw: [fake HID probe](game-profiles-performance/hid-fake.json).

## Live GameMode portal check

On the real host session bus, the production app with the seeded rule reported:

```text
auto_enabled True observer_state inactive observer_version 4 phase waiting
worker profile 2 target 1
recovery None pending None
```

That confirms the opt-in observer attaches to the shared portal v4, sees it
inactive, and starts no session or recovery record. A no-tray idle comparison
on the real session bus (20 seconds, 8-second settle) was 0.000% CPU, 14
threads, 24 FDs and no timer descriptors for both off and armed. Its one-run PSS
was 134.2 MiB off and 130.0 MiB armed; the lower armed value is noise, not a
saving.

Raw: [real-session observer](game-profiles-performance/real-session-observer.txt),
[real-session idle off/armed](game-profiles-performance/real-session-armed.txt).

## Conclusion

The Game Profiles feature costs a small one-time footprint when it is present
but idle: about 17–18 ms in the quick startup medians and about 4 MiB of idle
PSS, with the same thread and FD counts. The off idle CPU showed a single
0.071% sample against 0% baseline and 0% armed; no timer descriptor was present
and the context-switch counts did not show a sustained wakeup change. Enabling
the GameMode observer did not add a measurable idle cost in these runs. The
HID read/write counts are unchanged.

These are single-session quick measurements under an active desktop and
varying load, not a statistically robust benchmark. No speculative
micro-optimisations were made. The normal release validation should repeat the
completed audit's 60-second and long-stability runs on a quiet host.
