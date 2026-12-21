# 0.11.0 refinement review

> **Historical snapshot.** This review predates the later implementation of
> opt-in linked-game automatic switching and the 0.11.0 reliability pass. Its
> statement that title-specific automation is not enabled is superseded. Use
> the [0.11.0 reliability review](0.11.0-reliability-review.md) for the current
> branch state, measured limits and release-readiness findings.

**Branch:** `feature/0.11.0-refinement`  
**Base:** `origin/review/0.11.0-integration` at
`5abd3fd63035ff41c2adb09900fe5b63de1c07c5` (verified after fetching;
the local integration worktree was clean)  
**Date:** 2026-12-20  
**Owner constraints:** do not merge into `main`, tag or release 0.11.0; do not
change physical mouse settings without permission; do not launch games or
modify launcher configurations without permission.

No merge, tag or release was made. No physical mouse was opened, switched or
written by this refinement work, and no game was launched. The title-detection
work and all profile transitions below use simulated worker, service, systemd
and D-Bus fixtures. The Flatpak test used an isolated user installation, not
the production application. One research incident did affect the Faugus
launcher data; see [Operational incident](#operational-incident).

Raw evidence is in [refinement-0.11/](refinement-0.11):

- [Pre-fix regression reproduction](refinement-0.11/pre-fix-regressions.txt)
- [Baseline quick JSON](refinement-0.11/quick-baseline.json),
  [integration quick JSON](refinement-0.11/quick-integration.json),
  [refinement quick JSON](refinement-0.11/quick-refinement.json) and
  [60-second refinement quick JSON](refinement-0.11/quick-refinement-60s.json)
- [30-minute UI/chooser trace](refinement-0.11/ui-30min.json)
- [Fake-HID probe](refinement-0.11/hid.json)
- [Lifetime probe](refinement-0.11/lifetime-probe.json)
- [Flatpak verification notes](refinement-0.11/flatpak-verification.txt),
  [AppStream diagnosis and resolution](refinement-0.11/appstream-verification.txt),
  [full build log](refinement-0.11/flatpak-full-build.log) and
  [packaged UI smoke](refinement-0.11/flatpak-ui-smoke.txt)

## Result

The two integration regressions Codex addressed are real and are fixed. I
reproduced them on the pre-fix merge (`cdb21ce`) and confirmed the corrected
behaviour on this branch:

- A same-model pairing change on an existing receiver was still allowed to
  start and restore a profile (`applied` instead of `stale`).
- A read-only Ultra Long Range probe cancelled a queued automatic transition,
  and an active automatic session lost its return obligation.
- A short receiver status frame still produced a pairing identity from fixed
  frame padding.
- A receiver with only its HID serial still received a strong local identity.

The integration's worker-side identity binding, receiver-status length guard,
recovery persistence and queue separation hold under the added tests. I found
several smaller remaining defects around identity construction, asynchronous
observer generations, signal retention in the new dialogs and demo capability
checks; those are fixed below.

Individual game detection is now implemented as an **opt-in, native,
observation-only** feature. It observes Steam launches for linked titles,
shows a suggestion, and starts a normal guarded manual session only when the
user presses **Use <profile>**. It **does not** perform title-specific
automatic switching or automatic return on game exit, and it does not enable
unattended hardware changes from this evidence. That remains a release blocker
for the intended fully automatic experience.

Packaging is verified end-to-end: the full Flatpak build now completes with
AppStream metadata, and the installed AppStream bundle passes the packaged
UI smoke. The earlier AppStream failure was a stale `VIPSHOME` in the build
environment, not a libvips build without JPEG-XL; the build script and release
notes now handle it.

## Scope and method

Read first: [integration report](integration-0.11.md),
[performance baseline](performance-baseline-0.10.0.md),
[Game Profiles design review](game-profiles-review.md),
[Game Profiles performance](game-profiles-performance.md),
[Flatpak check](game-profiles-flatpak.md),
[Ultra Long Range hardware report](ultra-long-range-hardware.md),
the [design study](../design/game-profiles/README.md) and
[Game Profiles guide](../GAME_PROFILES.md).

I reviewed the integration commits `19a50cd`, `42422c0`, `1a34ca1` and
`5abd3fd`, the worker/session/recovery paths, the local profile store and
identity resolver, the GTK page and dialogs, the CLI capability path, the
tray chooser fix, the packaging manifests and the benchmark tooling.

Independent checks:

- Re-created the pre-fix merge at `cdb21ce` in a temporary worktree, inserted
  only the new regression tests (and made the old session test harness accept
  the pre-fix manager signature), and ran the selected tests. Six failed for
  the expected reasons; see the raw log above.
- Full application suite, design tests, GTK UI smoke, dialog lifetime probe,
  doc checks, version checks, Ruff and mypy.
- Runtime owner checks on the host systemd user manager for the scope study.
  A harmless temporary `sleep` scope with the Steam unit-name shape verified
  real `UnitNew`/`UnitRemoved`/Subscribe behaviour; it contained no game and
  was collected automatically.
- No actual Steam game, launcher, controller input or HID report was used to
  validate title detection or recovery. Those remain owner-approval tests.

## Independent findings on Codex's integration

### Regressions reproduced and fixed

The pre-fix temporary worktree `cdb21ce` produced these failures with the new
regression tests:

- `test_same_model_swap_blocks_start` and
  `test_same_model_swap_blocks_restore_and_preserves_record`:
  outcomes were `applied` rather than `stale`.
- `test_range_probe_preserves_automatic_return`: the restore request was
  absent because `DeviceWorker.submit("probe_ultra_long_range")` still counted
  as a manual action and the session manager cancelled its return.
- `test_probe_does_not_cancel_queued_or_inflight_switch`: a start request was
  refused after the probe.
- `test_receiver_serial_alone_cannot_identify_a_paired_mouse`: `has_strong`
  was true from the dongle's HID serial.
- `test_status_padding_cannot_become_an_identity`: a one-byte status declared
  a full RF ID from fixed padding.

On this branch those same tests pass. The worker binds session requests to the
enrolled identity, rechecks pairing after recovery persistence and before the
write, and preserves a recovery record on restore when identity is stale. The
probe is read-only in the queue: it does not cancel a request, change the
manual revision or trigger a save.

### Defects found beyond Codex's fixes

1. **Receiver HID serial was still part of the strong key.**
   `DeviceIdentity.has_strong` ignored it for receiver links, but
   `strong_material` still hashed it. A dongle serial change would change the
   long-term enrollment key for the same RF pairing. The key now contains only
   the relevant token: RF pairing for a receiver, HID unique identifier for a
   wired/unknown link.
2. **Placeholder or malformed identifiers could become strong.**
   `00 00 00`, `FF FF FF`, all-zero/`FFFF` HID serials and similar placeholders
   are now weak. RF identifiers are normalised to three canonical bytes.
3. **Receiver classification trusted the state flags instead of the controller's
   `DeviceInfo`.** A receiver could report incomplete `MouseState` flags and
   fall through to the wired HID path. `identity_from_device` now treats a
   receiver `DeviceInfo` as a receiver even if state flags are incomplete.
   The dongle serial is not retained in the identity in that case.
4. **GameMode observer async generations could clobber a newer subscription.**
   A stopped observer's pending proxy/properties callbacks could run after a
   quick stop/start. An epoch token now invalidates stale manager, subscribe
   and property callbacks, and unit-proxy readiness is generation-checked.
5. **The tray-chooser retention fix did not cover the new Game Profiles
   dialogs.** Bound signal handlers on the library and manual-editor dialogs
   retained the closed `GamesDialog`/`GameEditorDialog` through their C
   widgets. The window's field was clear, but weak references stayed alive.
   This was reproduced with a standalone weakref probe. All dialog-owned
   handlers are now tracked and disconnected on close/unmap, including the
   row check/edit callbacks and the window-lifetime mapped handler. The
   library, editor, preview and recovery dialogs now release on close. The
   lifetime probe runs 10 cycles, opens each dialog, checks weak references
   and verifies 288 GTK widgets at every cycle.
6. **DemoWorker did not enforce `can_write("profile")`.** The production worker
   did, but the demo worker used by screenshots, UI tests and `--demo` could
   report profile switching as available without the resolved permission. It
   now uses the same state permission check and validates the expected
   identity for automatic requests.
7. **The quick benchmark ignored `--startup-runs` and `--idle-seconds`.**
   This was a tooling defect, not application behaviour. The options now reach
   the quick suite; the 60-second refinement sample confirms the corrected
   idle path.

### Recovery, queueing and capability review

- Recovery write ordering remains fail-closed: a start cannot write unless the
  record persisted, and an unreadable or different-enrollment record blocks
  starts. Restore requires the current profile to match the recorded target.
- A manual revision or worker generation change interrupts a request. A
  write-attempted failure keeps the record for review; a successful restore
  clears only its own session ID. The manual-override and already-restored
  paths clear without writing.
- Probes are serialized but not treated as edits. Profile switches remain
  ordering barriers. The tests cover queued and in-flight probes, repeated
  automatic cycles and a probe during capture of a queued switch.
- Production controller, worker, session manager, GUI start/auto controls and
  CLI profile command all require the resolved profile write capability. I
  added a session-manager test for a missing switch capability and fixed the
  one capability gap in the demo worker. The production controller's write
  guard and the worker's `can_switch_profiles` remain authoritative.

## Title detection feasibility

No reviewed launcher provides a stable public per-game **start and stop** event
with a title identity. The detailed research confirmed:

| Source | Title identity | Start/exit evidence | Main limit | Decision |
| --- | --- | --- | --- | --- |
| Steam `gameprocess_log.txt` + pidfd validation | Exact numeric AppID resolved locally | New tracked-PID lines start; process exit and tracking removal end | Private, undocumented format; false starts for wrappers; lingering helpers can delay or miss an end | **Implemented as the primary observation source** |
| Steam systemd user scopes | AppID in `app-steam-app<appid>-<pid>.scope` | Scope active/running start; unload end | Coverage unproven; opt-in/wrapper dependent; helper processes keep scopes alive; Flatpak/systemd limits | **Implemented as an observation fallback** |
| GameMode portal/native | None | Shared client presence or per-PID registration | No title; overlapping clients hide exits | Existing shared GameMode switching only |
| CachyOS `game-performance` / PPD holds | None | Caller-controlled hold | No title, no UID; can outlive or end before gameplay | Rejected as a title source |
| Heroic, Lutris, Faugus, Bottles, Epic, Minigalaxy, Minecraft launchers, emulators | At most launch-intent IDs or internal IPC | No stable external title lifecycle | Internal APIs, private files or launch-control surfaces; not a title event | Research only; manual linking |
| Window focus/fullscreen/GPU load | None reliably | Heuristic | Focus changes on Alt+Tab; false positives | Rejected |

Steam runtime pressure-vessel scope support is optional
(`PRESSURE_VESSEL_SYSTEMD_SCOPE`/`--scope`), and Steam's wrapper can set
`STEAM_LAUNCH_WRAPPER_SCOPE=1`. The wrapper binary on this host contains the
`app-steam-app%s-%d.scope` format and uses the user manager directly. That is
real mechanism evidence, not evidence that every native, Proton, shortcut or
Steam Flatpak launch produces a scope. A user report establishes shortcut
coverage. The scope observer requires `Subscribe()` on the user manager; the
fake manager and the real harmless-scope smoke both exercised that.

The process log evidence is stronger for a title start but is still a private
format. Current examples show `AppID ... adding PID` and `no longer tracking`
events, with command-line suffixes on add lines. The implementation never
stores or prints those suffixes. It opens the log at end-of-file, reads only
new lines, bound-checks the AppID/PID prefix, validates the named process's
UID, PID namespace, state and start time, then watches that PID with `pidfd`.
A one-second stability window reduces wrapper/failed-launch flashes. Exit is
reported when all known PIDs are gone or no tracked process remains. Those are
observation signals, not a guarantee that a playable window was visible.

## Implemented title observation

Implemented in [game_detection.py](../../atk_control/game_detection.py),
[game_steam_log.py](../../atk_control/game_steam_log.py) and the Game Profiles
page:

- Per-enrollment, off-by-default observation setting with a recorded consent
  flag. The store rejects enabling without consent.
- A first-use in-app notice explaining that only AppID/process identifiers are
  read, no command lines or history are kept, and nothing switches
  automatically.
- Native Steam activity-log primary source with the user-scope source as an
  initial-unavailability fallback. Flatpak has no host log access and no
  systemd user-manager access; the page disables the control and explains it.
- Exact Steam AppID matching against linked records, deduplication of multiple
  scopes for one title, conflict detection when running games have different
  linked profiles, and no action for a game linked to the already active
  profile.
- A suggestion card with **Use <profile>** for an unambiguous link. That
  action calls the normal session manager's explicit manual start, which still
  records the baseline and requires **End and restore**.
- A mouse-free diagnostic, `atkctl detect-games`, with explicit source,
  duration, linked-only/`--all` and synthetic-log options. It never opens a
  controller.
- Source-loss, rotation, truncation, malformed data and invalid PIDs never
  initiate writes. A lost source clears the visible suggestion. Initial
  already-running games are baseline evidence and are excluded until they
  exit and launch again. A manual **Start gaming session** action remains
  available; title detection itself never starts one.
- No process scan, periodic timer, daemon, launcher modification, extra launch
  option, network call or new Flatpak permission.

**Not implemented:** title-specific automatic profile switching, automatic
restore on title exit, or per-title confirmation memory. The evidence and real
launch matrix do not yet justify unattended hardware changes. This is called
out as a blocker rather than hidden behind a switch.

## Game Profiles UX and architecture

- The page keeps its own sidebar entry, Beta badge, profile names, library,
  linking, settings preview, session and recovery states.
- The library now distinguishes Steam titles the native observer can look up
  from manual-only sources. Duplicate titles from different stores are
  preserved as separate entries and get an "also in" hint; they are never
  merged by name.
- Icons resolve on map, with two workers, a bounded byte-budgeted LRU cache,
  stale-request cancellation on loader close, invalidation after rescans and
  editor icon replacement. All images remain bounded untrusted local input.
- The manual editor, library and preview dialogs release their handlers and
  objects cleanly; the lifetime probe verifies 10 consecutive cycles, repeated
  scans and icon invalidation.
- The detection setting is in the same local store as identities and links,
  with source-tagged status and no additional busy placeholder. The screen
  keeps existing wording in the GameMode card to avoid implying that GameMode
  can identify a title.
- Architecture follows the existing separation: store/service identity data,
  event observers, `GameSessionManager`, worker, GTK page. This branch did not
  add a second hardware configuration system or write path. The two new
  detection modules total about 1.36k lines; that is justified by the two
  source formats, D-Bus generation handling, bounded PID/file handling and
  testable observation boundary. I removed an unused lock and redundant
  source wrapper during review, and made the new code mypy-clean.

## Performance and memory

The benchmark tooling was run against all three application revisions on this
host with source/demo variants, isolated `XDG_*` directories and a private
bus. Values below use the first clean quick sequence (three startups, 15-second
visible idle, 20-second UI). The 60-second refinement check is separate.

| Scenario (visible source) | 0.10.0 baseline | Codex integration 5abd3fd | Refinement |
| --- | ---: | ---: | ---: |
| Window map median | 390 ms | 425 ms | 420 ms |
| State-ready median | 451 ms | 490 ms | 481 ms |
| Idle CPU | 0.000% | 0.000% | 0.142% first sample; 0.000% repeat |
| Idle PSS median | 126.1 MiB | 130.0 MiB | 130.4 MiB |
| Idle RSS median | 174.7 MiB | 179.7 MiB | 180.1 MiB |
| Idle USS median | 112.6 MiB | 115.7 MiB | 116.2 MiB |
| Threads median | 28 | 28 | 28 |
| FDs median | 25 | 25 | 25 |
| Timer FDs | 0 | 0 | 0 |
| Context switches / sample | 2 | 2 | 2 |

The first refinement idle sample recorded a single 20 ms CPU tick (0.142%);
the repeat sample and a 60-sample, 59.2-second refinement run both measured
0.000% CPU. That is within the noise the baseline report described; no timer
or wakeup-source increase accompanied it. The combined feature costs about
4 MiB PSS over 0.10.0 and 0.4 MiB over the integration baseline, with the same
thread and file-descriptor counts. Startup is within about 30 ms of the
integration baseline and well under the one-second aspiration.

These runs use the default **detection off**. The incremental cost of one
active Steam log monitor or one systemd user-scope subscription has not been
benchmarked in the full UI; the manual test plan lists a detection-on idle
check as a remaining gate.

The final 60-second refinement run (window 426 ms, state 487 ms,
PSS 130.3 MiB, RSS 180.0 MiB, 25 FDs, 0 timer FDs, 6 context switches over
59.2 s, 60 samples) is in
[quick-refinement-60s.json](refinement-0.11/quick-refinement-60s.json). The
baseline and integration worktrees still had the benchmark tool that ignored
the 60-second option, so their rows above remain the 15-second same-session
comparison.

### 30-minute chooser and dialog lifetime

The 30-minute trace completed 120 tray-chooser open/close cycles and 240
hide/show cycles with no errors. GTK widget count was 281 at every sample,
`window._tray_chooser` was clear and all chooser weak references were dead.
The angle, DPI and colour timer sets were empty, and no timer file descriptor
appeared. Median chooser open/map/close was 7.44/13.15/5.61 ms and
hide/show median 5.24/10.87 ms. Python object count moved from 34,527 to
35,033 and allocated blocks from 142,212 to 145,659, while widgets, toplevels,
timer sources and chooser references stayed flat. That residual allocation
growth is not a retained chooser or GTK widget leak; the earlier 0.10.0 run
had 178 live choosers and 8,595 widgets.

The separate lifetime probe ran 10 cycles of library, editor, preview and
recovery dialogs, three repeated library scans and icon-cache loading plus
invalidation. All four dialog weak references were dead after close, widget
count was 288 on every cycle, and the icon cache loaded and invalidated
successfully. The script is [ui_lifetime_probe.py](../../scripts/ui_lifetime_probe.py).

### HID traffic

The fake-transport probe produced the same call counts as the integration
baseline: a full read is 22 transport commands and a live read is 5; visible
sampling was 3 s live/30 s full and hidden sampling 30 s/300 s; discovery ran
only on connect. Zero writes were observed in both
[hid.json](refinement-0.11/hid.json) and the integration baseline. No physical
HID device was opened.

## Flatpak and packaging

The combined module builds. The new modules are included in the Flatpak source
tree, and the AppImage/install/AUR paths copy the full `atk_control` package,
so no explicit module list was missed. The Flatpak permissions are unchanged.

An initial diagnosis attributed the AppStream failure to a host libvips build
without JPEG-XL. That was wrong: the host has the JXL module at
`/usr/lib/vips-modules-8.19/vips-jxl.so`, but the shell used for the local
build exported `VIPSHOME=/target`. libvips uses `VIPSHOME` as its dynamic
module prefix, so it searched `/target/lib/vips-modules-8.19` and did not load
the host module. AppStream then reported that libvips lacked JPEG-XL support.
With `VIPSHOME` unset, `vips -l` exposes the JXL load/save operations and
`appstreamcli compose` succeeds. The remaining VIPS warnings are only for
optional heif, ImageMagick and OpenSlide modules that are not installed.

`packaging/flatpak/build.sh` now clears an inherited `VIPSHOME` before
invoking flatpak-builder, and [RELEASING.md](../RELEASING.md) documents the
requirement. Running the script with `VIPSHOME=/target` deliberately set
completed the full build, including AppStream composition (`Success!`), debug
export and the [0.10.0 x86_64 Flatpak bundle](refinement-0.11/flatpak-verification.txt). The generated catalog is present as
`share/app-info/xmls/io.github.atkcontrol.AtkControl.xml.gz`; the source
metadata also passes `appstreamcli validate --no-net`.

The bundle was installed into the isolated HOME only, with `--nodevice=all`.
The packaged client contains and imports the new modules, reports host title
detection and library scanning as unavailable, passes the CI-style
`atkctl version` and `atk-control --version` checks, starts in demo mode, and
passes `scripts/ui_smoke.py` inside the sandbox. The packaged UI smoke exposed
one test-only defect: it always expected detection to be enabled, while the
Flatpak page correctly disables the switch. The smoke now exercises the
suggestion path on native installs and asserts the disabled
"unavailable inside Flatpak" state in the sandbox; it passes in both places.

The production Flatpak installation and its branches were not touched. The
remaining packaging caveat is genuinely environmental: a host whose AppStream
media worker still lacks JPEG-XL, or whose libvips modules are otherwise
unavailable, would need the CI validation path or a different AppStream
installation.

## Remaining hardware and real-launch verification

These are explicit gates, not claims:

1. **Physical identity and pairing.** Run controlled same-model replacement
   checks on a real receiver, verify RF pairing stability across reconnect,
   sleep and power-cycle, and inspect the real `HID_UNIQ` values on wired
   models. No physical mouse identity change or profile switch has been
   verified by this branch.
2. **Receiver status frames.** The 0x03 status frames' declared lengths and
   padding still need comparison with vendor/USB captures for each supported
   receiver. Tests cover 0, 1, 3, 4, 10, 11 and 255 declarations and fixed-frame
   trailing bytes.
3. **Real Steam launches.** Run the observation matrix for native Steam Linux,
   Proton, non-Steam shortcuts, Flatpak Steam and non-systemd hosts. Record
   start and exit edge timing, missed starts, lingering helpers, zombie
   processes, crashes, Steam restarts, overlap and logout/resume. Do not assume
   the log grammar or scope coverage. No game was launched here.
4. **Hardware profile/session tests.** Repeat the Game Profiles manual plan's
   controlled writes (manual start/end, GameMode overlap, review, restore and
   failure) with approval.
5. **Release Flatpak artifact.** Rebuild the bundle after the version and
   changelog are finalized, then run the CI-style bundle install and sandbox
   UI smoke on the release runner. The local bundle verified the full
   AppStream catalog and packaged UI at 0.10.0; native/Flatpak launcher
   combinations still need the real-launch matrix above.
6. **Long stable idle** with a connected physical mouse, hidden tray and
   receiver heartbeat; the measurements above use demo/source startup and
   fake HID.

## Consumer-friendly manual test plan

The detailed checklists are in
[GAME_PROFILES_TESTING.md](../GAME_PROFILES_TESTING.md). The shortest
consumer flow is:

1. Open **Game Profiles**. Link Amber Summit to **Competitive** and Deep Blue
   to **Everyday**. Do not launch anything for the first check.
2. With **Detect running Steam games** off, start Amber Summit normally.
   Confirm the page offers no suggestion and the mouse profile is unchanged.
3. Turn detection on and accept the local notice. Confirm the linked Steam
   row says **launch detection** and other rows say **manual only**.
4. Run `atkctl detect-games` in a terminal. Launch a linked Steam title
   normally, then exit it. Confirm one `started` and one `ended` line, no mouse
   operation and no command line in the output.
5. With the app open, launch a linked Steam title. Confirm only a suggestion
   card appears; nothing switches. Press **Use <profile>** only if you
   approve a profile write. Confirm the normal manual session and explicit
   **End and restore** work.
6. Start two games linked to different profiles. Confirm the card reports the
   conflict and offers no one-click switch.
7. Toggle detection off when done. Reconnect the mouse and confirm detection
   stops/resumes only with the setting.

## Remaining release blockers

- **Title-specific automation is not enabled.** The intended "launch CS2, get
  Competitive automatically, final exit restores" experience is not complete.
  The safe implementation is observation plus explicit confirmation. Enabling
  unattended title switching requires the real-launch matrix above and a
  separately reviewed session/return policy.
- **Real Steam and physical-mouse validation is absent.** All detection and
  identity safety claims are simulation-backed except for the harmless
  temporary systemd scope and the independent pre-fix reproduction.
- **The version remains 0.10.0.** The branch has an `Unreleased` changelog
  section and is ready for owner review; no release metadata was advanced
  without an authorized release decision.
- **The launcher research incident below needs owner awareness.**

## Verification run

- Application tests: 709 passed.
- Design research tests: 26 passed.
- GTK UI smoke: passed (including detection view, capability paths, library
  entries and session controls).
- Lifetime probe: 10 cycles, 3 scans, no object failures; icon load and
  cache invalidation passed.
- Full 30-minute chooser/hide stability run: 120 cycles, no errors, stable
  widgets and no retained chooser references.
- `ruff check atk_control scripts tests`: passed.
- `mypy atk_control`: passed (31 source files).
- Documentation validation: 45 files, 474 local links, 3 pinned versions.
- Version-source validation: all still agree on 0.10.0.
- Screenshot generators (main and Game Profiles dialogs): passed.
- Flatpak: full AppStream build and bundle succeeded; packaged imports, CLI,
  version checks, demo startup, AppStream catalog metadata, permissions and
  sandboxed UI smoke passed.

## Operational incident

During the independent launcher research, a delegated research agent ran
`faugus-launcher --help` despite the read-only instruction. The installed
Faugus 2.6.6 treated the invocation as an application launch and downloaded
missing components. It was stopped immediately. The process check after the
incident showed no Faugus or `umu-run` process.

The following paths were newly created at about 21:28 on 2026-12-20 (birth
times confirm the directories did not exist before):

- `/home/nasir/.config/faugus-launcher/config.json` (default configuration)
- `/home/nasir/.local/share/faugus-launcher/umu-run`
- `/home/nasir/.local/share/faugus-launcher/version.txt`
- `/home/nasir/.local/share/faugus-launcher/components/version.txt`
- `/home/nasir/.local/share/faugus-launcher/voices/en_US-libritts_r-medium.onnx`
  and its `.json` sidecar

`/home/nasir/.config/faugus-launcher` and
`/home/nasir/.local/share/faugus-launcher` were newly created directories.
No game was launched, no ATK Control or repository file was changed by the
launcher, and no mouse or HID operation occurred. I did not delete the files
because that would be a further unapproved launcher modification; the owner
can remove those two directories to restore the exact pre-incident state.
This must be accounted for before claiming that launcher configuration was
left untouched.

[Back to the audit index](README.md)
