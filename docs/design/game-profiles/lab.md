# Detection lab and evidence

[Design](README.md) · [Compatibility matrix](detection.md) · [Implementation handoff](implementation.md)

Research on 2026-12-20. One CachyOS KDE Wayland host, systemd 262.2,
cachyos-settings 1:1.4.9-1, power-profiles-daemon 0.30, GNOME 50 ATK Control
0.10.0 Flatpak and KDE 6.11 Flatpak runtime. The released bundle was checked
against its SHA256SUMS and installed in an isolated user directory. The probes
ran via its Python entry point with devices disabled. They are not included
in the release. No mouse operations or actual game launches were required.

## Results

| Probe | Observed | Limitation |
|---|---|---|
| Host GameMode portal | Version 4, inactive. The host had no visible gamemoderun or active/activatable GameMode backend | A false property cannot distinguish a missing backend from zero games |
| ATK Flatpak and KDE runtime | Both could read inactive via the portal | No real Feral client registered |
| Host performance holds | ActiveProfileHolds available and empty | Observed capability only |
| ATK Flatpak performance holds | Unknown under normal bus policy, readable with a one-run service permission | No permanent grant made or recommended |
| CachyOS wrapper | Pinned real game-performance and powerprofilesctl with mock power service produced inactive → active → inactive | Mock system bus, harmless sleep process, inhibitor disabled, no real power change |
| Private portal fixture | Duplicate active suppressed, owner loss became unknown | No actual desktop restart |
| Two overlapping host bus claims | Native and packaged ATK observers each emitted exactly inactive → active → inactive, including owner handoff | Simulated helper lifetime, no real Steam or Proton test |
| Unrelated KDE sandbox | Requesting the test name was blocked | Do not assume another Flatpak can act as a native helper |
| systemd scope smoke | Transient user scope preserved a spaced argument and literal dollar variable with expansion disabled | No integration or real game validation |
| Steam log sample | 610 additions, 609 removals and up to 23 concurrently tracked PIDs per AppID. One PID remained unmatched at sample end | Single local snapshot, possibly live or truncated. No identifying lines retained. No automatic parser proposed |

## Reproduce without touching a mouse

From the repository root:

```bash
cd docs/design/game-profiles
python3 test_policy.py -v
python3 test_lab.py -v
python3 observe.py gamemode --once
python3 observe.py cachyos --once
dbus-run-session -- python3 observe.py gamemode --once
```

Python, PyGObject/Gio, dbus-python and dbus-run-session are lab requirements.
The policy tests use the standard library. The wrapper test skips when either
reviewed binary digest differs. Run the test harness normally, never invoke a
fixture against a desktop service. It uses a fresh session bus for each case,
points the child system bus at that private address and supplies a fake PPD
service. The real power profile is never requested. No root access.

[observe.py](observe.py) prints only state transitions. Without `--once` it
waits on the selected property. A missing bus or owner is unknown. The
terminal probes use synchronous initialization and are not GTK callbacks.
See [test_lab.py](test_lab.py) for the pinned hashes and mock services.

### Cross-package integration

With the ATK Flatpak installed, use three terminals in the design directory.
Choose the same unique lowercase test ID in each. Start observers first:

```bash
python3 lease.py watch study42 --ms 30000
```

```bash
flatpak run --nodevice=all --command=python3 io.github.atkcontrol.AtkControl \
  - watch study42 --ms 30000 < lease.py
```

Once both show inactive, run the following before either times out:

```bash
python3 lease.py hold study42 --ms 3000 &
first=$!
sleep 1
python3 lease.py hold study42 --ms 4000
wait "$first"
```

Expect owner then queued from the two helpers. Both observers should show
one active and one final inactive. No intermediate inactive during handoff.
The packaged observer was also tested with the queued helper exiting first and an
observer started during an active claim. It emitted active → inactive. The
intent policy must not initiate a write. Never infer a game title from a claim.

### Resource check

A short idle smoke sample of three **standalone Python probes** using
/proc counters at 1 and 11 seconds showed the following on this machine.
Each had nine file descriptors. The CPU accounting resolution was 100 Hz.

| Observer | PSS at both readings | CPU tick delta over 10 seconds |
|---|---:|---:|
| Selected-launch name | 16,609 KiB | 0 |
| Portal | 16,577 KiB | 0 |
| Performance holds | 16,571 KiB | 0 |

No CPU ticks measurable in this short interval does not imply zero cost.
Each probe includes a separate Python and Gio runtime. Do not deploy three
processes. Embed one subscription into the existing GLib loop. Benchmark the
incremental cost in the integrated app before release, including activity
bursts, 100 subscribe/unsubscribe cycles, leaked handlers, PSS and HID traffic.

## Tests still needed

For each target in the [distribution matrix](detection.md), record the
distribution, desktop/session type, launcher package, ATK package, chosen
trigger, version, initial state, launch/exit timestamps, overlap result and
recovery behavior. Never collect full command lines, environment variables,
game histories or raw device identifiers. Verify clean exits, crashes,
nested launchers, non-game negatives, logout, resume and accessibility.
A support claim needs a real launch **and** exit test. Simulated bus events
are not evidence of title compatibility.

## Follow-up study without launch options

The earlier lease tests prove a communication route. Requiring an extra
prefix for each title is too cumbersome. Keep the experiment out of production.

The [offline Steam analyzer](steam_study.py) reads only supplied input and
prints aggregate counts. The local snapshot yielded 39 transitions into
nonempty groups and 38 back to empty. Of 45 running-list removals, 7 still
had tracked processes under a tentative match using the direct ID or the
upper 32 bits for large shortcut IDs. These are observations, not a measured
error rate. Testing two synthetic child processes confirmed event-driven
pidfd notification on exit. No game identity or live launch was verified.

The [icon experiment](icons.py) decoded three of five fixed examples from
the native Steam cache. No artwork, personal inventory or log lines are
committed. Other launchers were inspected through upstream code and synthetic
path tests only. The five Steam lookups are bounded in this demo. Production
must move even those reads off the GTK thread.

From the design directory, run the following additional tests:

```bash
python3 test_icons.py
python3 test_steam.py
```

The updated GTK capture sequence exercises the manual form with a fictional
title, verifies its in-memory link and captures the profile summary.
