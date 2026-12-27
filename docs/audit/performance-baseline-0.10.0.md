# ATK Control 0.10.0 — performance and efficiency baseline

**Release under test:** ATK Control 0.10.0 (v0.10.0, source commit
6389c713dfc1d29bd36d789f9b451223b1a1686a)  
**Audit branch:** `audit/performance-baseline-0.10.0`, measurement tooling at
3d1f1d888403e9fc0b4c5271c924b3bfd8fd610a  
**Measured:** 2026-12-20 on the reference desktop described below  
**Raw results:** [comprehensive.json](performance-baseline-0.10.0/comprehensive.json) ·
[comprehensive-timeline.csv](performance-baseline-0.10.0/comprehensive-timeline.csv)  
**Measurement tooling:** [scripts/benchmarks](../../scripts/benchmarks/README.md)

The application source is unchanged from the v0.10.0 tag. The branch adds only
the benchmark tooling, `.gitignore` entry, this report and its raw data. No
production optimisation is part of this audit.

## Headline findings

- **Startup is below the one-second aspiration on the X11/XWayland proxy.**
  Warm-to-ready was 0.45 s for the source build, 0.52 s for the AppImage and
  0.89 s for the Flatpak. First launches with an empty per-build cache were
  0.92 s, 0.86 s and 0.98 s respectively. Tray-only startup took 0.25 s,
  0.30 s and 0.41 s. Window close-to-exit took 30 ms for native/AppImage and
  40 ms for Flatpak.
- **Idle UI CPU is effectively zero when the session is stable.** Repeat
  60-second measurements were 0.0% for all builds, and a second 30-second
  check was 0.0–0.27%. The single 60-second idle samples in the main run
  contained larger outliers for the packaged builds (2.04% AppImage, 1.02%
  Flatpak) that did not reproduce. Idle work is therefore not a demonstrated
  CPU problem, but the benchmark needs repeated samples.
- **Hidden tray CPU is zero in the demo workload.** Hidden memory is
  37–56 MiB PSS (74, 76 and 57 MiB RSS) with 5–6 threads. The real
  `DeviceWorker` still performs a one-second device-path check while hidden;
  the fake-device probe measured that as 36 checks in 35 seconds and
  0.010% process CPU, with the normal 30-second hidden live poll.
- **Visible idle memory exceeds 100 MiB PSS for every build** (110 MiB source,
  113 MiB AppImage, 264 MiB Flatpak). The Flatpak’s self-contained GNOME
  runtime is the dominant cause of its footprint. The under-100 MiB
  aspiration is met by the hidden tray state, not by the visible window.
- **A real object-retention defect exists in the tray style chooser.**
  After every open/close cycle the closed `TrayStyleChooser` remains alive.
  In the 30-minute stress run, 178 closed choosers retained 8,595 GTK widget
  objects; each open added exactly 47 widgets. Page switches and show/hide
  cycles did not add widgets or timers beyond the chooser.
- **HID polling is conservative and coherent.** A full read is 22 transport
  commands and a live read is 5. Visible polling is 3 s live/30 s full,
  hidden polling is 30 s live/300 s full. Discovery runs only when connecting
  or when explicitly refreshed. No write was observed in the fake transport.
- **The 30-minute run completed, but its one large memory step and three
  show/hide timeouts were not reproduced in two four-minute controls with
  desktop idle inhibited.** The defect in the previous point is real; those
  two anomalies remain unexplained and need a display-awake repeat before
  being attributed to the application.

## Environment and method

### Reference machine

| Item | Value |
| --- | --- |
| OS / kernel | CachyOS, Linux 7.3.7-2-cachyos, x86-64 |
| CPU | AMD Ryzen 7 5800X3D, 8 cores / 16 threads, performance governor |
| Memory | 32 GiB installed (31.3 GiB reported total) |
| Session | KDE Plasma 6.8.4 on Wayland, 2560×1440 at 240 Hz, scale 1 |
| Python / GTK / libadwaita | Python 3.14.10, GTK 4.24.2, libadwaita 1.10.0 |
| Flatpak | 1.18.6; GNOME Platform/SDK 50, Mesa 26.2.8 in the isolated install |
| X11 | XWayland on the same session; python-xlib 0.33 |
| Other | existing ATK Control instance running and holding the vendor device lock; desktop load average about 1.4–1.8 during runs |

The existing vendor lock means the physical mouse was deliberately not
opened. All GUI runs were on a private D-Bus session with a minimal
StatusNotifierWatcher, isolated temporary `XDG_CONFIG_HOME`,
`XDG_CACHE_HOME` and `XDG_STATE_HOME`, `NO_AT_BRIDGE=1` and
`GTK_A11Y=none`. The source and AppImage use the host Python/GTK runtime;
the Flatpak uses its own GNOME 50 runtime. Source and AppImage get a per-build
initially empty host cache, while the Flatpak uses a persistent isolated
sandbox home/cache. `--physical` was requested, but
the suite detected the held vendor lock and skipped the physical scenario.
Launch checks confirmed that the monitored source and AppImage PIDs are the
Python application processes, not launcher wrappers; Flatpak metrics use the
child Python launcher and exclude the `bwrap`/`flatpak` parent.

The exact benchmark commands are in [Reproduction](#reproduction). No
production code path, physical device write, system cache, other user process
or preference file was changed.

### What was measured

| Measurement | Definition |
| --- | --- |
| Visible startup | Time from process launch to the first mapped X11/XWayland ATK Control window, and time until the title reports the device state (`ATK Control — MAD R +`). Startup uses X11 so the first window can be detected black-box. |
| Tray startup | Time to the StatusNotifierItem registration after launch with `--tray`. |
| Cold-proxy / warm | For source and AppImage, the first launch in a build’s sequence has that build’s host cache empty; subsequent immediate launches are warm. The Flatpak sandbox cache was not reset. OS page caches are never dropped, so this is not a reboot-cold measurement. |
| Process resources | `/proc` RSS, PSS, USS, VmHWM, thread and FD counts, CPU ticks and disk I/O for the application process; the Flatpak launcher is excluded. Context-switch deltas are accumulated across all threads by the sampler; thread creation/exit between samples can leave a small undercount. |
| Idle | 60-second process sample beginning 5 seconds after the window/tray is ready. The application is in demo mode, so the GUI idle numbers exclude real HID polling; HID polling is measured separately. |
| UI responsiveness | In-process direct operation cost, a background-thread idle-dispatch latency probe, tray-chooser open/map/close time, and minimize-to-tray/show cycles. These are not input-to-photon measurements. |
| HID | Production `Controller`, discovery and `DeviceWorker` code over a fake MAD R+ transport; every attempted write is recorded. |

The run is not a substitute for real-hardware timing. Perf, strace, valgrind,
heaptrack, smem, powertop, Xvfb and Xephyr are not installed in this
environment, so there is no hardware-wakeup count, call-graph profile or
allocation trace. The report uses process observations and execution-cost
measurements instead, and leaves unavailable values unavailable.

## Startup and shutdown

### Time to window and state

Values are seconds. The warm median is over four launches; the cold-proxy
value is the one first launch in that build’s sequence.

| Build | Cold-proxy window / state | Warm window / state | Tray registration (median, 3) |
| --- | --- | --- | --- |
| Source (`atk-control --demo`) | 0.521 / 0.917 | 0.400 / 0.451 | 0.245 (0.240–0.245) |
| Official AppImage | 0.468 / 0.864 | 0.465 / 0.519 | 0.303 (0.295–0.309) |
| Official Flatpak | 0.657 / 0.975 | 0.603 / 0.891 | 0.406 (0.388–0.766) |

The Flatpak tray series had one 0.766 s outlier; no build showed a fallback
window. The first mapped window can appear before the title state is applied;
the state-ready column is the better proxy for a populated interface. It is
still not a frame-presentation measurement.

The source and AppImage use the host Python/GTK stack and the same application
code. The AppImage is a thin app-only wrapper over that host runtime; its
first-window path adds a small launch difference. The
Flatpak adds its runtime and takes a consistent ~0.9 s to reach the device
state, still below one second in this environment. The exact true-cold result
remains unknown because the kernel page cache was not dropped and native
Wayland startup was not detected.

### Startup resource use

These are medians from the 5-second sample after the window/tray was ready.
MiB values use 1024-byte semantics. VmHWM peaks matched the sampled RSS for
these runs; the 30-minute peak is reported separately below.

| Build | Cold-proxy PSS / RSS | Warm PSS / RSS | Warm CPU (5 s after ready) | Warm threads / FDs |
| --- | --- | --- | --- | --- |
| Source | 151.2 / 235.7 MiB | 84.2 / 168.7 MiB | 0.70% | 32.5 / 15 |
| AppImage | 151.9 / 236.5 MiB | 87.8 / 171.5 MiB | 1.30% | 32.5 / 17 |
| Flatpak | 255.9 / 268.9 MiB | 263.1 / 276.0 MiB | 7.87% | 88 / 16 |

The source/AppImage cold-proxy starts are about 64–67 MiB PSS larger than their
warm starts. The isolated cache populated by the first launch was found to
contain Mesa shader cache data; warm starts reusing that cache are the
representative repeat-launch result. This is a graphics-cache effect, not an
application heap leak. The Flatpak showed no comparable cold-proxy drop; its
sandbox cache state was not reset for this audit.

At the 5-second point the hidden/tray starts used about 52 MiB PSS (source)
and 54 MiB (AppImage) with 14 threads. The Flatpak tray process transiently
used about 90 MiB PSS and 39 threads at that point, then settled to 5–6
threads and 56–58 MiB PSS in the idle tray measurement. That is a startup
transient, not a retained thread leak.

### Shutdown

Closing the main window in `--no-tray` mode (three runs per build) took:

| Build | Median close-to-exit |
| --- | --- |
| Source | 30 ms |
| AppImage | 30 ms |
| Flatpak | 40 ms |

No blocking shutdown path was observed.

## Idle resource use

### Baseline 60-second samples

The main suite collected one 60-second sample per build and state on Wayland.
It starts 5 seconds after readiness. CPU is the process CPU mean over the
window; context-switch deltas are accumulated across threads. The large
AppImage/Flatpak CPU and context-switch values in this table were not
reproduced by the follow-up checks below.

| Build | State | CPU | PSS / RSS / USS (MiB) | Threads / FDs | Context switches/s |
| --- | --- | --- | --- | --- | --- |
| Source | Visible | 0.068% | 110.1 / 175.0 / 91.2 | 14 / 25 | 2.38 |
| Source | Tray | 0.000% | 37.4 / 74.0 / 28.2 | 6 / 12 | 0.00 |
| AppImage | Visible | 2.042% | 112.8 / 177.9 / 93.8 | 14 / 27 | 114.66 |
| AppImage | Tray | 0.000% | 39.5 / 76.2 / 30.2 | 6 / 14 | 0.00 |
| Flatpak | Visible | 1.023% | 263.8 / 276.8 / 254.0 | 72 / 19 | 251.29 |
| Flatpak | Tray | 0.000% | 55.6 / 57.4 / 55.5 | 5 / 12 | 0.00 |

Read and write storage I/O were zero in all idle samples; timer FDs were
zero. PSS is the primary memory figure because it accounts for shared
pages; USS is included to show the private component.

### Idle variance check

Immediately after the baseline, the same sampler was used in two short
follow-ups. The 30-second Wayland check started 8 seconds after readiness
and measured CPU at 0.0% (source), 0.137% (AppImage) and 0.273% (Flatpak);
CPU ticks read independently gave 0.0%, 0.233% and 0.267%. A 60-second
Wayland repeat then measured **0.0% CPU for all three**, 0.08 context
switches/s for all three, and PSS/RSS of 111.4/174.9, 114.3/177.8 and
262.1/275.3 MiB. A 30-second X11 check also measured 0.0% CPU for all three.

The idle CPU aspiration is therefore supported by the repeated 60-second
check, but the single 60-second baseline samples are too noisy to use alone.
The benchmark should collect at least three idle windows per build/state,
and the desktop must be kept awake. The same applies to context-switch
rates: the baseline outliers were not repeated.

### Memory target

Using PSS, the visible window is **above** the under-100 MiB aspiration for
all builds: 110.1 MiB source, 112.8 MiB AppImage and 263.8 MiB Flatpak. Using
USS, source/AppImage visible idle are under 100 MiB but Flatpak is not; using
RSS, none of the visible states meet it. The tray state meets the aspiration
with all three builds (37.4, 39.5 and 55.6 MiB PSS; 74.0, 76.2 and 57.4 MiB
RSS). The report recommends keeping PSS as the primary metric and defining
separate visible and tray targets.

The visible Flatpak footprint is the main packaging-level cost. It is not
evidence of an application heap defect; it largely reflects the GNOME 50
runtime and its graphics/threading state (72 threads while visible). That
hypothesis needs a runtime-level profile before any packaging change is
justified.

## UI responsiveness and the 30-minute stability run

### Interaction cost

The UI probe ran inside the production `MainWindow` on Wayland. It measures
the direct call cost of page selection, background-thread idle-dispatch
latency, tray-chooser lifecycle and hide/show timing.

| Operation | Median | p95 | Max | Samples |
| --- | --- | --- | --- | --- |
| Idle-dispatch latency | 0.023 ms | 0.966 ms | 3.435 ms | 497 |
| Open tray chooser | 7.60 ms | 8.66 ms | 8.96 ms | 178 |
| Chooser map | 12.81 ms | 14.76 ms | 17.25 ms | 178 |
| Chooser close | 5.33 ms | 7.67 ms | 8.66 ms | 178 |
| Hide main window | 5.25 ms | 6.75 ms | 7.79 ms | 350 |
| Show main window | 7.67 ms | 13.76 ms | 20.66 ms | 350 |

Direct page selection (10 samples per page) had medians of 0.041–0.112 ms
and p95 values of 0.046–0.135 ms; the slowest page was DPI at 0.112 ms
median. These numbers show that page switching and ordinary tray actions
are far inside the 100 ms aspiration. They are not a substitute for a
measured click-to-frame latency under real input.

### Object retention

The probe takes a weak reference to every created chooser and records
whether it is still live after close (checked after `gc.collect()`). It also
counts GTK widget objects, GTK toplevels, Python objects and allocated
blocks.

In the 30-minute run:

- 178 chooser opens were completed.
- `window._tray_chooser` was clear after each close (`tray_chooser_closed`
  check passed), yet **all 178 closed chooser objects remained live**.
- GTK widget objects grew from 229 to **8,595** — exactly 47 per open. Python
  objects grew from 32,058 to 62,959. Allocated blocks grew from 129,411 to
  164,962.
- GTK toplevels stayed at 1 throughout. The angle, DPI and colour timers
  remained empty/zero. No timer-FD, thread or persistent FD growth was seen.
- In two four-minute controls (one with periodic object sampling, one
  without), the same 24 chooser opens produced exactly 24 live choosers and
  1,357 widgets (229 + 24 × 47). Buttons and pages did not add widgets or
  remain alive on their own.

The referrer chain in an independent probe (without the probe’s tracking
subclass) pointed to bound-method signal handlers on the chooser. The
current close handling clears only the window’s reference:

```python
# atk_control/ui.py, open_tray_chooser()
chooser = TrayStyleChooser(...)
chooser.connect("closed", self._tray_chooser_closed)
self._tray_chooser = chooser
chooser.present(self)

def _tray_chooser_closed(self, *_args) -> None:
    self._tray_chooser = None
```

The object is therefore reclaimable only if its internal GTK/PyGObject
reference graph is broken. Here it is not broken by close plus `gc.collect()`.
The most likely area to fix is the chooser’s own bound signal/controller
connections (see the line references below), for example by explicitly
breaking those connections/destroying the dialog in the completed-close path
and proving the result with this weakref/widget test. This is a proposed
lifecycle fix, not a benchmark-time change.

### 30-minute trace and controls

The stress loop performs, every 10 seconds: a page walk, one tray-chooser
open/close and two hide/show cycles. The run completed 178 bursts.

| Run | Bursts | Chooser opens | Hide/show cycles | Recorded errors | GTK widgets start → end | Live choosers end | Python objects start → end |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 30 min, periodic object samples | 178 | 178 | 350 | 3 × “window did not hide within 2 seconds” | 229 → 8,595 | 178 | 32,058 → 62,959 |
| 4 min control, periodic samples, idle inhibited | 24 | 24 | 48 | 0 | 229 → 1,357 | 24 | 32,058 → 36,538 |
| 4 min control, no periodic samples, idle inhibited | 24 | 24 | 48 | 0 | 229 → 1,357 | 24 | 32,058 → 36,535 |

The 30-minute RSS rose from 134.0 MiB at 60 seconds to 260.1 MiB at the end.
Most of that change was a single step between 190.1 and 195.1 seconds:
RSS 140.0 → 254.4 MiB and PSS 74.8 → 189.1 MiB. It then stayed essentially
flat (RSS 259.9–261.6 MiB) for the remaining ~25 minutes, even though chooser
opens continued. The 4-minute controls held RSS at 176.8–177.5 MiB and PSS
at 112.3–112.7 MiB despite 24 retained dialogs. The controls were run with
desktop idle/blanking inhibited; the 30-minute run was not. The step and the
three hide timeouts therefore remain unconfirmed environmental or graphics
effects, not an established application memory leak. A clean 30-minute
repeat with the desktop awake is required before attributing them to 0.10.0.
The 30-minute run's early RSS (134 MiB at 60 seconds) was also lower than the
controls (176.8–177.5 MiB), so its memory trajectory is not directly
comparable to the controls without that display-state question being settled.
The peak RSS (VmHWM) over the 30-minute run was 261.7 MiB. Its average
process CPU was 1.23% while it was deliberately opening dialogs and cycling
pages every 10 seconds; FDs peaked at 49 and ended at 37, and thread count
had a median of 11. The run recorded 10.2 MiB of storage reads and no
storage writes.

The three hide timeouts represent three aborted bursts out of 178; the
30-minute dataset contains 350 completed hide/show cycles rather than 356.
The probe did not observe chooser-open, chooser-map, chooser-close or
show-timeout failures, and all final timer/toplevel checks passed. The
limitation is that the run produced no timing information for the failed
hides and that display power state was not instrumented.

![Stability memory and object trace](performance-baseline-0.10.0/stability.png)

## HID polling and device access

### Read cost

The production read paths were exercised with a fake transport:

| Read | Transport commands | Breakdown |
| --- | --- | --- |
| `read_full()` | 22 | identity ×2, firmware ×1, profile ×2, EEPROM ×15, battery ×1, receiver-online ×1 |
| `read_live()` | 5 | battery ×1, EEPROM ×1, receiver-online ×1, profile ×1, identity ×1 |

The second identity call in a full read and the identity call in a live read
are receiver-verification work; they are part of the existing safety
contract and were not removed for the benchmark. A full install/first read is
meaningfully more expensive than a live poll, so the 30-second full cadence
and 300-second hidden full cadence matter.

### Schedules and observed traffic

The application defaults are 3 s live and 30 s full. Hidden mode uses
`max(30, live×10)` live and `max(300, full×10)` full, plus a receiver
heartbeat at the hidden live interval. `set_foreground(True)` forces an
immediate full read, and the 1-second device-path check remains active in
both states.

| Scenario | Duration | Transport calls | Battery reads | Device-path checks | Discoveries | CPU | Writes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Visible worker | 35 s | 116 | 13 | 47 | 1 | 0.0093 s (0.027%) | 0 |
| Hidden worker | 35 s | 27 | 2 | 36 | 1 | 0.0036 s (0.010%) | 0 |
| No device, visible | 15 s | 0 | 0 | 0 | 7 | 0.0007 s (0.005%) | 0 |

The no-device case uses the reconnect backoff. No repeated discovery is
performed while a device is connected. The hidden worker performs one
device-path check per second, and each visible poll also checks the path
before touching the transport.

The CPU values are process CPU for the fake device and include the probe
harness; real HID round-trip time is absent. They are small enough that the
dominant cost of the hidden path is likely wakeups and transport traffic,
not user-space CPU. A real battery/power measurement is needed before
changing the one-second path check.

### Safety, recovery and sleep

The controller still validates receiver identity around full/live reads and
before profile or write targets, and the worker retains its profile
confirmation and readback protections. The fake transport recorded zero
writes, including a full read and five separate live poll samples. The
existing 482-test regression suite covers simulated protocol failures,
receiver changes and rollback; the benchmark did not inject new hardware
faults.

The protocol exchange retries each command up to three times with a 0.6 s
timeout, and EEPROM reads can add another retry and a 0.03 s delay. The
identity path avoids stacking an extra outer retry loop because the
transport already retries. Those are sensible protections, but they mean a
sleeping or out-of-range mouse can create multi-second waits; no reliable
physical timing was possible while the existing instance held the lock.
A sleep/wake test, a real receiver-loss test and a battery-impact
measurement remain open physical-hardware work.

## Architecture and code review

### Startup and window construction

The startup sequence is already deliberately split:

- [`app.py:57`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/app.py#L57)
  starts the worker, then the tray; the UI module is imported lazily in
  [`app.py:171`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/app.py#L171)
  when the first window is needed.
- [`ui.py:696`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/ui.py#L696)
  constructs the window. All pages are still built eagerly in
  [`ui.py:1084`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/ui.py#L1084)–1091.
- State updates compare the rendered-field signature before rebuilding
  pages ([`ui.py:2545`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/ui.py#L2545),
  [`view_state.py:9`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/view_state.py#L9)).
  This avoids relayout on every live poll when only non-rendered fields
  change.

The local import profile is consistent with this: importing
`atk_control.app` took about 121 ms, dominated by Adw/GI imports
(approximately 50 ms Adw and 24 ms GI); importing `atk_control.ui` separately
took about 109 ms. Because the UI is already lazy for tray-only startup, the
remaining startup work is mostly creating the window and its eight pages.
That is worth profiling only if the product wants a lower visible memory
target; the measured startup is already below one second and the page
operations are sub-millisecond.

### Tray and chooser

The tray update path is gated by icon and menu keys, so an unchanged live
state does not re-render or rebuild the menu
([`tray.py:285`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/tray.py#L285),
309, 337). That is a useful existing optimisation and should not be
disturbed.

The confirmed issue is confined to `TrayStyleChooser`
([`ui.py:515`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/ui.py#L515),
signal/controller setup at
[`ui.py:614`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/ui.py#L614)–616
and 634, created at
[`ui.py:2382`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/ui.py#L2382)).
The window clears its reference in `_tray_chooser_closed`
([`ui.py:2395`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/ui.py#L2395)),
but the object and its widget tree survive. This is the strongest
production action item in this audit.

### Worker and polling

The implemented schedule is a deliberate power/refresh trade-off, not
accidental duplication:

- Preferences default to 3 s live and 30 s full; hidden mode scales both by
  ten ([`worker.py:270`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/worker.py#L270)).
- The idle wait accounts for the next live poll, the one-second path check,
  pending refreshes and the hidden receiver heartbeat
  ([`worker.py:803`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/worker.py#L803)).
- Hidden receiver liveness pings only when the window is hidden and the
  device is a receiver ([`worker.py:792`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/worker.py#L792)).
- The foreground transition forces a full refresh
  ([`worker.py:245`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/worker.py#L245)),
  reconnect backoff is capped at 4 s visible/60 s hidden
  ([`worker.py:834`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/worker.py#L834)),
  and discovery runs on connect/refresh, not every tick
  ([`worker.py:344`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/worker.py#L344)).
- Full and live reads are separated in
  [`controller.py:507`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/controller.py#L507)
  and [`controller.py:646`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/controller.py#L646);
  receiver/target checks remain at
  [`controller.py:1220`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/controller.py#L1220)
  and 1236.

The obvious continuous background wakeup is the one-second `os.path.exists`
check. It is stable and cheap in CPU terms, but it is the first thing to
measure with a real power probe if hidden tray battery impact matters. The
existing hidden live cadence already avoids keeping a wireless mouse active
with three-second traffic. Changing either should require physical
measurement, not this synthetic benchmark alone.

### Persistence and other background work

Preferences are loaded with a small JSON read and sanitised defaults
([`config.py:132`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/config.py#L132)).
Writes are atomic and `fsync` both the file and directory
([`config.py:140`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/config.py#L140),
171), which is appropriate for user preferences; saves are not on an idle
path. Autostart migration is skipped in demo mode and runs only when the
preference file already exists ([`config.py:330`](https://github.com/NasirA1991/atk-control/blob/v0.10.0/atk_control/config.py#L330)).
No idle disk writes were observed in the main baseline.

The page-switch and hide/show figures do not show a reason to redesign the
UI update architecture. The tray icons are cached, the rendered-state
signature avoids unnecessary rebuilds, shutdown is immediate, and hidden
CPU is zero in the UI. Those paths should be left alone unless a real
profile identifies a specific cost.

## Budget evaluation

| Aspiration | 0.10.0 result | Status |
| --- | --- | --- |
| Cold startup below 1 s | Cold-proxy ready: source 0.917 s, AppImage 0.864 s, Flatpak 0.975 s on X11/XWayland. True reboot-cold and native Wayland startup were not measured. | Met on this proxy; do not overstate as a hard cold-boot guarantee |
| Idle CPU below 0.5% | Follow-up 60 s: 0.0% all builds. Baseline 60 s: source 0.068%, AppImage 2.042%, Flatpak 1.023%; 30 s follow-up: 0.0–0.273%. | Met in repeat checks; single-sample outliers need a defined repeated-sample protocol |
| Hidden tray near zero | Hidden CPU 0.0%; 5–6 threads; 37–56 MiB PSS. The real hardware worker adds a 1-second path stat and hidden live traffic, measured separately at 0.010% CPU. | Met for UI; physical power path still to be measured |
| Idle memory below 100 MiB | Visible PSS: source 110.1, AppImage 112.8, Flatpak 263.8 MiB. Tray PSS: 37.4, 39.5, 55.6 MiB. | Tray meets; visible does not (PSS primary; USS would pass source/AppImage only) |
| UI actions below 100 ms | Page medians 0.041–0.112 ms; event-loop p95 0.97 ms; chooser map p95 14.76 ms; hide/show p95 under 14 ms. | Met |
| No sustained growth | Confirmed retained chooser objects and widgets; 30-minute RSS had a 114 MiB step at ~190 s that was not reproduced in 4-minute controls. | Not met at object level; RSS anomaly unresolved |

### Proposed future standards

1. **Use PSS as the primary idle memory metric** and report visible and tray
   separately. The 0.10.0 <100 MiB aspiration is a tray target. For visible
   native/AppImage, a realistic near-term ceiling is ~125 MiB PSS; Flatpak
   should have a separate runtime-aware ceiling (for example ~300 MiB PSS
   on this runtime) until its packaging footprint is profiled.
2. **Require a clean chooser-lifecycle check on every release.** After
   closing the tray chooser, the weak reference must be dead, GTK widget
   count must return to the baseline, and timer/toplevel counts must not
   increase. This is stronger and more specific than an RSS threshold.
3. **Run at least three idle windows per build/state, with the session
   unlocked and idle/display blanking inhibited.** Record the median and
   range, not a single sample. Keep startup measurements separate from idle
   measurements.
4. **Use these provisional reference thresholds on this machine:**
   visible state-ready median ≤1.0 s; tray registration median ≤0.5 s;
   visible idle CPU median ≤0.5% and tray CPU median ≤0.1%; event-loop p95
   ≤5 ms and page/chooser action p95 ≤25 ms; no persistent FD, thread, timer
   or widget growth; zero writes in the fake HID transport.
5. **Keep the HID schedule and safety checks unchanged until physical
   measurements exist.** A hidden 1-second path check is a candidate for
   hardware power profiling, not an automatic optimisation. Never remove
   receiver verification, profile confirmation or readback protection to
   improve benchmark numbers.
6. **Do not use shared CI runners as an absolute timing gate.** A manual
   release run on reference hardware is appropriate. A lightweight optional
   CI smoke could check tool exit status, zero fake writes and the
   chooser-lifecycle invariant once the production defect is fixed; it
   should not enforce startup milliseconds.

## Recommendations

### Highest-value work for a subsequent release

1. **Fix the closed `TrayStyleChooser` retention.** This is confirmed,
   reproducible and unbounded in object count. Add the weakref/widget-count
   regression described above, then re-run the 30-minute stress test. This
   is the clearest production correctness/resource issue found.
2. **Re-run the 30-minute stability test with display-idle inhibition in a
   fresh, display-awake session.** Determine whether the 114 MiB step
   and the three hide timeouts disappear. If they reproduce, use a GTK/Mesa
   memory profiler; do not guess at an app-code optimisation from the RSS
   step alone.
3. **Measure the physical path once the vendor lock is free.** Cover startup
   with a connected mouse, hidden tray with the real receiver heartbeat,
   sleep/wake and receiver-loss recovery, and wireless battery traffic.
   Preserve the existing lock rather than bypassing it for benchmarks.
4. **Profile the Flatpak runtime footprint only if a packaging owner needs
   it.** The visible 264 MiB PSS is the largest memory result, but it is
   dominated by the self-contained runtime; it should not be treated as an
   application regression without a runtime-level baseline.
5. **Evaluate the hidden one-second path check with a power probe.** The
   measured CPU is negligible, so this is a wakeup/power question, not a
   current CPU hotspot.

### What not to optimise or change for these numbers

- Do not reduce receiver identity checks, profile confirmation, readback
  confirmation or any other write safety gate.
- Do not lower polling frequency or remove discovery safeguards based only
  on synthetic CPU measurements; hardware sleep and link-loss behaviour are
  not represented here.
- Do not drop system caches to manufacture a colder startup number.
- Do not disable accessibility settings in the product. They were disabled
  only in the measurement environment and should be noted in startup
  comparisons.
- Do not rewrite page navigation or hide/show handling for microsecond-scale
  gains; those paths are already well below the user-facing target.
- Do not chase visible RSS by removing shared UI or caching in ways that
  hurt first-use responsiveness without a measured user-perceived benefit.
- Do not use the 0.10.0 30-minute RSS step as proof of an application leak
  until the display-idle-controlled repeat is available.

## Reproduction

From the repository root, with the application’s normal system dependencies
and `python-xlib` available for first-window timing:

```bash
python3 scripts/benchmarks/atk_bench.py quick
```

For the full baseline:

```bash
version=0.10.0
python3 scripts/benchmarks/atk_bench.py comprehensive \
  --appimage /path/to/atk-control-${version}-x86_64.AppImage \
  --flatpak \
  --physical \
  --output-dir docs/audit/performance-baseline-0.10.0
```

An isolated Flatpak installation can be selected with
`--flatpak-home /path/to/isolated-home`. For an unattended UI run, wrap the
command with an idle/sleep inhibitor and keep the session unlocked; this is
recommended for future stability runs. The validated tool can also compare
structured results:

```bash
python3 scripts/benchmarks/atk_bench.py compare \
  path/to/baseline.json path/to/candidate.json
```

The full command needs a private D-Bus session and graphics display; the
tooling starts its own private bus and watcher. It does not require
`psutil` or `matplotlib`. See the
[benchmark guide](../../scripts/benchmarks/README.md) for options and
isolation details.

The measured run produced:

- [comprehensive.json](performance-baseline-0.10.0/comprehensive.json)
  (environment, per-run startup data, idle summaries, HID counts, UI probe
  output and object samples);
- [comprehensive-timeline.csv](performance-baseline-0.10.0/comprehensive-timeline.csv)
  (all idle and UI-stability process samples);
- [stability.png](performance-baseline-0.10.0/stability.png) (RSS/PSS/USS
  and retained-object plot).

### Checks run

- 482 unit/integration tests passed.
- `ruff check .`, `mypy atk_control`, documentation-link checking, version
  consistency and device-list checking passed.
- Quick and comprehensive benchmark runs completed; the comparison command
  was exercised; HID writes were zero.
- The tooling commit added no runtime application dependencies.
- No system-wide package or dependency installation was required.
- No production application code differs from v0.10.0.

### Assets

The AppImage SHA-256 was
`3d57fbb9ec89e568bca5451c62ed0727d511e4100e5e1af08a8009fa4d9f2dd0`.
The official Flatpak bundle SHA-256 was
`1dc7f1267b8881ae493562dafa7aa6fbf76287d78643d5d4ac4640a6d19d381e`.
The source tarball SHA-256 was
`663a54a0f9d72f09840cb1a64a33d196cba1b23d3b5f36cc35cb4dee50eaf6a8`.
All three are the official v0.10.0 release assets.

## Limitations and confidence

- **The physical mouse was not measured.** Another ATK Control process held
  the advisory vendor lock for the entire baseline; the tool refused to
  bypass it. Connected-mouse startup, receiver-loss recovery, sleep/wake,
  and battery traffic are therefore unverified on hardware. HID numbers are
  deterministic fake-transport costs plus static code review.
- **True cold startup, native Wayland startup and warm single-instance
  activation were not measured.** Startup timing is an X11/XWayland proxy;
  warm means an immediate relaunch. OS page caches were not dropped.
- **Idle samples are noisy.** One of the two 60-second visible idle samples
  for the packaged builds saw substantial CPU/context activity that the
  repeat did not. Median-of-many samples is a prerequisite for a reliable
  idle-CPU claim.
- **The 30-minute run was not protected from desktop idle/blanking.**
  Four-minute controls with idle inhibited were stable. The 114 MiB RSS step
  and three hide timeouts should be treated as unresolved, not as proven
  application defects.
- **Periodic object introspection itself is benchmark instrumentation.**
  The retention finding was reproduced with and without periodic sampling
  and with an independent tracking-free probe. The 30-minute RSS step was
  not reproduced in a shorter run that kept periodic sampling, so
  instrumentation is not a sufficient explanation for it.
- **Display and runtime conditions are not separated.** Startup memory for
  source/AppImage depends on Mesa shader-cache state; Flatpak memory depends
  on the GNOME runtime. Comparisons across those boundaries are not
  apples-to-apples unless they use the same runtime, cache state and display
  backend.
- **No hardware wakeup, allocation or input-to-frame profiler was available.**
  CPU wakeups are represented by the deterministic path-check and polling
  schedule plus thread context-switch observations, not by a power meter.
- **Report scope is the 0.10.0 release tree.** The benchmark branch adds no
  production changes and does not revisit unrelated protocol work.

[Back to the audit index](README.md)
