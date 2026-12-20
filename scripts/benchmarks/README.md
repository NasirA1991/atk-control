# ATK Control performance benchmarks

These tools measure startup, idle resource use, UI interaction cost, tray
lifecycle and HID polling. They are intended to establish a reproducible
reference baseline, not to gate every change on a shared CI runner.

The suite uses only Python's standard library, Linux `/proc`, the application's
existing GUI dependencies and (for first-window timing) `python-xlib` when it
is available. It does not require `psutil`, `matplotlib` or extra application
dependencies.

Game Profiles dialog, scan and icon lifetimes are checked separately with:

```bash
GDK_BACKEND=x11 python3 scripts/ui_lifetime_probe.py --cycles 5
```

It opens and closes the library, editor, preview and recovery dialogs under a
temporary `XDG_CONFIG_HOME`, checks weak references after each close, runs
repeated library scans and exercises icon-cache invalidation. It uses
`DemoWorker` only.

## Quick run

```bash
python3 scripts/benchmarks/atk_bench.py quick
```

Quick mode exercises the native source client: three visible demo starts, a
short visible idle sample, and a short UI navigation, tray-chooser and
minimise-to-tray run. It writes `benchmark-results/quick.json` and
`benchmark-results/quick-timeline.csv`.

## Comprehensive run

```bash
python3 scripts/benchmarks/atk_bench.py comprehensive \
  --appimage /path/to/atk-control-0.10.0-x86_64.AppImage \
  --flatpak \
  --output-dir docs/audit/performance-baseline-0.10.0
```

The comprehensive suite runs:

- visible and tray-only startup for source, AppImage and Flatpak;
- 60-second visible and tray idle samples on the session backend;
- close-to-exit shutdown timing;
- deterministic HID polling measurements with an in-memory transport;
- a 30-minute UI stability run (choose another duration with
  `--long-run-seconds`, or use `0` to skip it).

`--flatpak-home /path/to/an/isolated/home` can select an isolated Flatpak user
installation; omit it to use the current user's installation. This is useful
for benchmark systems that must not touch a desktop Flatpak profile.

The default output is `benchmark-results/comprehensive.json` plus
`comprehensive-timeline.csv`. The JSON records the environment, scenario
summaries and every startup run; the CSV contains the sampled process timeline.

## Compare two result files

```bash
python3 scripts/benchmarks/atk_bench.py compare \
  path/to/baseline.json path/to/candidate.json
```

Values are flattened by scenario path. Missing measurements stay missing rather
than being treated as zero; absolute numbers should only be compared between
results collected on comparable hardware, graphics stacks, display backends and
cache conditions.

## Isolation and safety

- GUI launches use a private D-Bus session, an isolated temporary
  `XDG_CONFIG_HOME`/`CACHE_HOME`/`STATE_HOME` and a temporary tray watcher.
  This prevents an existing ATK Control instance from being activated.
- GUI benchmarks use demo mode. They do not open or change a physical mouse.
- The HID probe uses an in-memory MAD R+ transport and records every attempted
  write; the baseline must show zero writes.
- A physical-device startup is opt-in with `--physical` in the comprehensive
  suite. It is skipped if another process holds the vendor ATK Control lock.
  It is read-only by design; never run it while another instance is editing
  the device.
- The benchmark never drops system caches or terminates unrelated processes.

## Interpretation

- **First-window detection** uses X11/XWayland, on an isolated private bus, so
  the first mapped ATK Control window can be measured black-box. Native-session
  Wayland idle and UI measurements are collected separately; the two display
  backends do not have identical graphics memory footprints.
- **Cold-proxy** means the first process in a variant's run sequence, with that
  variant's isolated cache initially empty. OS page caches are not dropped, so
  this is not a reboot-cold measurement.
- The first X11 start can populate Mesa's shader cache. That run can retain
  substantially more memory than subsequent starts; warm starts are reported
  separately.
- **CPU wakeups** are not exposed directly by `/proc`. The suite reports CPU
  time, context-switch deltas accumulated across threads, and deterministic
  timer/path-check counts. Thread creation/exit between samples can make the
  aggregate a small undercount.
- **Physical mouse scenarios** are unavailable while another ATK Control
  process owns the advisory vendor lock. The report records that limitation
  rather than bypassing the lock.
- **Keep the desktop unlocked and prevent idle blanking during long runs.** A
  screen lock or display-power transition can pause GTK timers and distort
  show/hide latency, memory and CPU samples. Use an idle/sleep inhibitor for
  unattended stress runs (for example
  `systemd-inhibit --what=idle:sleep --mode=block ...`).
- **Average more than one idle sample.** A single 60-second window can contain
  one-off runtime activity; repeat idle checks before treating an outlier as a
  stable baseline.
- A shared GitHub-hosted runner introduces CPU, graphics and cache noise that
  is too high for absolute performance budgets. The intended use is a repeated
  run on reference hardware; a manual CI smoke run could still catch gross
  regressions if one is added later.

The technical report is
[docs/audit/performance-baseline-0.10.0.md](../../docs/audit/performance-baseline-0.10.0.md).
