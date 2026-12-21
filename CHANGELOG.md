# Changelog

## Unreleased

### Hardware

- **V2 identity replies** — Accept the documented three-byte `operation, CID, MID`
  form as well as the six-byte form with a full little-endian MID. The 0.10.0
  decoder accepted only six bytes, which made otherwise working V2 hardware
  appear unidentified and battery-only. This remains supported, but a later
  [#31](https://github.com/NasirA1991/atk-control/issues/31) 0.10.1 retest
  showed that its remaining failure was target-zero reply framing.
- **NearLink target-zero replies** — For the `373b:1216` receiver family,
  accept a 63-byte target-zero reply to a mouse-targeted command when the
  command echoes, status is zero and the declared payload fits. The 0.10.1
  check required the `3b 00` header pair and `3c` trailer from one capture;
  the new #31 report does not disclose those bytes. Feature discovery remains
  target-strict. Identity, model and receiver checks still gate writes, and
  battery reads use the same command path. The A9 Plus 3.0 uses the same
  wireless receiver, so its receiver path is expected to benefit; its wired
  path still needs a separate report. The battery/charging reply in the latest
  #31 report was not captured; the next build still needs an owner retest.
- **Wake recovery** — When a V2 mouse wakes while battery telemetry is already
  readable, retry identification with a bounded interval instead of waiting
  for a battery transition or the next slow full refresh.

### Ultra Long Range Mode

- Added Ultra Long Range Mode (`FarDistance`) for eligible Compx V1 onboard
  profiles. It is separate from lift-off distance and appears in Performance
  when the mouse returns a valid value. Recognised profiles stay read-only;
  the five explicit V1 exclusions and all Bitmouse V2 profiles remain
  disabled. Reads and writes were checked on MAD R+; power-cycle persistence
  is still untested.

### Game Profiles (Beta)

- Added a dedicated Game Profiles page with local profile names, a game
  library, game links, last-observed settings previews and guarded manual
  sessions.
- Added opt-in automatic switching on the shared GameMode portal. It is off by
  default, the GameMode trigger never claims title detection, and it prefers
  review over restore when the source is lost.
- Added a private recovery record for an interrupted or failed session. A
  recorded baseline is reviewed explicitly on the next launch and is never
  replayed automatically.
- Kept Flatpak permissions unchanged. Host library discovery is disabled in
  the sandbox; manual game entries remain available.
- Search for installed games, add an executable or ROM manually and choose
  an onboard profile beside each game. Scans run on demand.
- On native installs, choose manual sessions, suggestions or automatic
  switching. Automatic linked-game switching requires a validated Steam
  activity-log process or an exact native executable path. Wine, ROM and
  Steam scope matches can suggest a profile. If the Steam log is unavailable
  when detection starts, the scope fallback shows suggestions only until the
  app restarts. Use `atkctl detect-games` for Steam diagnostics.
- On native installs, GameMode, CachyOS `game-performance` and compatible
  falcond reports can suggest the selected profile while the page is open.
  Shared activity never identifies a title or switches automatically.
- Improved Game Profiles stability. Filtered rows and closed dialogs release
  their signal handlers and objects. Repeated scans and icon-cache
  invalidation were measured.
- Steam detection now seeds an ignored baseline from a bounded tail of the
  activity log, checks pidfd support before claiming observation, and treats a
  failed or invalidated Steam scope as lost evidence rather than a clean exit.
- Library discovery covers modern Lutris data roots and `pga_path`, configured
  Prism instance roots, Bottles custom and Steam-managed paths, extra local
  artwork fallbacks, Faugus category lists, legacy Steam library folders and
  RPCS3 `games.yml` entries with local `PARAM.SFO` titles.
- Rescans mark disappeared scanned games as **Not found in last scan** instead
  of deleting them. Profile links and manual entries stay intact; a
  launcher-derived file path refreshes until the user chooses or clears one.
- File matching resolves symlinked executables and covers more emulator
  formats. AppImage and shebang-script selections are labelled **Manual
  switching only** rather than being advertised as detectable.
- Session ownership now follows mouse sleep, disconnect/reconnect and profile
  read failures into review with a usable recovery action instead of leaving
  a stale active session. Link transitions are applied in order so a quick
  reconnect cannot hide an interruption.
- Repairing a conflicting assignment keeps the current detection match.
  Missing game files and renamed AppImages are labelled accurately, and
  current selections expose accessible names in navigation, rate, lighting,
  DPI and profile controls.
- Opening ATK Control is faster because Game Profiles loads only when the page
  is opened, reducing idle memory for users who do not use it.
- Hardened enrolled-mouse identity: a receiver's USB serial or HID identifier
  cannot stand in for the paired mouse, RF identifiers are normalized, and
  placeholder or incomplete identifiers remain weak. GameMode source
  callbacks are ignored after an observer stop/start.

### Packaging

- The Flatpak build now clears an inherited `VIPSHOME` so AppStream's host
  libvips modules are found. The full AppStream build, bundle and packaged UI
  smoke have been re-verified for this candidate.

### Interface and settings

- The empty connection screen offers **Fix permissions** after the automatic
  prompt is dismissed. Manual commands use the bundled rule path on installed
  builds and a save-file flow for Flatpak and AppImage.
- Preferences separates startup, battery alerts and refresh intervals.
  Flatpak's autostart limitation is visible beside the control, and live/full
  refresh labels explain the relationship between the two intervals. Existing
  preference keys remain compatible.

### Known limitations

- The shared `373b:1216` receiver fixes still need an owner retest. The #31
  report did not capture a battery reply, other V2 receivers were not
  broadened, and the separate test build remains the right place for that
  confirmation.
- Real Steam Linux, Proton, non-Steam shortcut, Flatpak Steam and non-systemd
  launch matrices have not been exercised in this candidate. Steam scope
  fallback is suggestions-only, and Steam launches need a restart after the
  activity log first appears to retry automatic switching.
- Steam non-Steam shortcuts are not imported. Malformed launcher metadata is
  skipped without a per-entry warning, and custom launcher layouts or
  unsupported metadata formats can be missed.
- Wine paths inside a `C:` drive are suggestion-only. AppImages, shebang
  scripts, wrappers and some emulator launch forms cannot be matched to a
  process automatically. A path that disappears is labelled **File not found**.
- Local names, links and snapshots belong to one connection identity. A wired
  connection or a different receiver is a separate local mouse record.
- Game Profile preview values are observations, not a field-level storage map;
  per-field scope remains unverified on the current firmware.
- Flatpak keeps manual sessions and GameMode switching, but host library
  scanning, Steam launch observation and linked-game switching are
  unavailable. Active GameMode switching and real HID writes inside the
  sandbox still need packaged validation.

## 0.10.1 — 2026-12-21

- **VXE R1 N / NK and ATK A9 Plus 3.0** — ATK Control now accepts the documented reply format of the shared `373b:1216` NearLink receiver. This addresses a likely cause of battery-only mode in 0.10.0. Confirmation on the affected devices is pending ([#31](https://github.com/NasirA1991/atk-control/issues/31), [#32](https://github.com/NasirA1991/atk-control/issues/32)).
- **ATK X1 SE NK** — The `0xFF02` variant with ID 2,77 now shows settings when the mouse returns valid data. Controls remain read-only while we verify the readings ([#33](https://github.com/NasirA1991/atk-control/issues/33)).
- **Connection recovery** — Retry identification when a mouse wakes during connection. If identification still fails, the app explains what to try and includes more detail in the support report.

If your mouse still shows battery-only support, please [save a standard report](docs/DEVICE_REPORTS.md) and share it on the relevant issue. No settings changes are needed.

## 0.10.0 — 2026-12-20

ATK Control 0.10.0 expands hardware recognition and makes the limits of that
support easier to understand. It also strengthens device and profile safety,
improves recovery after interrupted edits, redesigns the tray icon chooser and
refreshes the installation, packaging and documentation paths.

![Fifteen ATK Control tray icon styles](docs/screenshots/tray-styles.png)

### Highlights

- Recognizes **231 named ATK/VXE identities**: 7 verified, 23 experimental and
  26 read-only local profiles, plus 175 additional ATK HUB identities shown as
  read-only labels.
- Added a unified capability resolver so the GUI, CLI and tray agree about
  which controls a mouse and firmware actually support.
- Strengthened receiver, profile and write confirmation, including recovery
  from stale or interrupted edits and clearer messages when persistence cannot
  be confirmed.
- Redesigned the tray icon chooser with **15 styles**, monochrome options,
  cyan charging indication and accessible keyboard navigation.
- Improved installation, release validation and the searchable hardware
  compatibility documentation.

### Hardware support

- Expanded read-only ATK HUB recognition without promoting any new writable
  profile. The 175 additional HUB names are labels and inspection metadata,
  not fully supported mice.
- The seven verified variants are ATK MAD R+, A9 Ultimate, A9 Ultra Max 2.0
  Tri-Mode, A9 Plus 3.0, VXE R1 Pro, VXE R1 NK and VXE R1 SE+ HyperCore 26K.
- Corrected the MAD R+ label for CID/MID 2,133 and the VXE R2 SE NK label and
  PAW3315 sensor for 2,19.
- Added model- and firmware-aware limits for sensor sampling modes, rotation,
  split-axis DPI, lighting, bottom-button availability and debounce.
- Kept the VXE R1 SE+ 2,32 profile experimental after the issue #29 follow-up;
  the report still needs a targeted sensor-mode retest and clearer
  control-by-control persistence evidence.

### Mouse configuration

- Added consistent capability checks across the interface, CLI and tray, with
  unsupported and unverified controls clearly marked as unavailable or
  read-only.
- Added receiver identity and profile checks around writes and profile saves.
- Preserved readback verification, stale-edit cancellation and guarded
  reset/save behavior for mouse settings and onboard profiles.
- Improved confirmation after sensor-mode changes: a single missing or
  delayed profile/sensor readback is retried without repeating the setting
  write, and the target is checked again before the retry.
- Distinguished a rejected setting, an applied but unsaved setting, a setting
  whose persistence could not be confirmed, and a stale device or profile in
  error messages.
- Retained the conservative rule that unknown devices and unverified features
  cannot receive writes.

### Interface and system tray

- Added a dedicated tray icon chooser with one 32 px preview per style and a
  compact Preferences selector.
- Retained all seven original tray style IDs and added eight new styles for a
  total of 15. The pre-release Quad Cell style is not part of 0.10.0.
- Added light and dark monochrome tray modes with matching preview
  backgrounds, optional status colours and the cyan charging cue.
- Made experimental, read-only and firmware-limited states easier to find on
  the Device and configuration pages.

### Reliability and performance

- Reduced unnecessary hidden-mode polling and duplicate device reads.
- Added recovery and cancellation paths for edits interrupted by a profile
  change, receiver swap or transient communication failure.
- Improved startup handling for damaged and read-only preference files,
  malformed autostart entries and paths containing special characters.
- Preserved existing behaviour and settings while tightening failure handling;
  no telemetry is collected.

### Installation and packaging

- Fixed system-scope tarball installation so it invokes the installer through
  `sudo` instead of failing as an unprivileged user.
- Per-user and Flatpak removal now leaves a shared host udev rule in place and
  explains how to remove it explicitly.
- AppImage builds use private staging and verify the pinned runtime and tool
  checksums.
- Added Flatpak validation coverage and verified the packaged client in
  addition to the AppImage and Arch packages.
- Improved AUR version preflight, release-bump verification and the handling
  of installed launcher paths with spaces, dollar signs and percent signs.
- Preserved legacy autostart entries through a conservative migration and
  left custom entries untouched.

### Documentation

- Refreshed the README, installation, hardware, protocol, testing and
  troubleshooting guides for the 0.10.0 interface.
- Added the searchable [device list](docs/devices.csv),
  the [feature-parity matrix](docs/FEATURE_PARITY.md)
  and the [engineering audit archive](docs/audit/README.md).
- Regenerated the screenshot gallery from the versioned 0.10.0 client, with
  no temporary development version label.

### Compatibility notes

- Existing 0.9.22 preferences, tray style IDs, CLI commands and installation
  methods are preserved.
- Independent X and Y DPI must use the same value on SE, PAW3311 and PAW3315
  sensors in 0.10. This affects the verified VXE R1 NK 2,67 and VXE R1 SE+
  HyperCore 26K 2,22 profiles.
- Some experimental profiles have fewer lighting or bottom-button controls
  where vendor metadata explicitly disables them. The F1 V3 Ultimate+ 1,62
  conflict remains documented; the app keeps the conservative behaviour.
- Flatpak cannot add a host autostart entry; create one manually if needed.
- Macros, firmware flashing, receiver pairing, import/export and factory reset
  remain in ATK HUB.

### Upgrading

Update through your existing installation method, then restart ATK Control and
reconnect the receiver or mouse once. Your 0.9.22 preferences and custom
autostart entries are preserved. Per-user and Flatpak installations should
keep the shared udev rule; see the [installation guide](docs/INSTALLATION.md#update-or-remove)
for its removal instructions.

**Documentation:** [Installation guide](docs/INSTALLATION.md) ·
[README](README.md) ·
[Supported devices](docs/devices.csv) ·
[Feature guide](docs/FEATURE_PARITY.md) ·
[Screenshots](docs/SCREENSHOTS.md)

Thanks to [@dahjin](https://github.com/dahjin) for the VXE R1 SE+ 2,32 report
and follow-up testing in [issue #29](https://github.com/NasirA1991/atk-control/issues/29),
and to everyone who sent device reports and feedback for this release.

## 0.9.22 — 2026-12-20

- Added verified support for the ATK A9 Ultra Max 2.0 Tri-Mode.
- Marked the ATK A9 Plus 3.0 verified and added experimental support for another VXE R1 SE+ revision.
- Fixed tray DPI targeting, stage-removal checks, hidden-mode reconnect backoff and autostart detection.
- Hid unsupported lighting controls and hardened udev permission installation and the per-user desktop launcher.
- Thanks to [@s4ammy](https://github.com/s4ammy) for the ATK A9 Ultra Max 2.0 support and the per-user launcher fix.

## 0.9.21 — 2026-12-16

- Enabled DPI controls for the ATK A9 Plus 3.0 and removed its unsupported 0 ms debounce option.

## 0.9.20 — 2026-12-16

- Marked the VXE R1 SE+ (HyperCore 26K) revision as verified and removed its unsupported 0 ms debounce option.

## 0.9.19 — 2026-12-15

- Marked the VXE R1 NearLink variant as verified after owner testing.

## 0.9.18 — 2026-12-15

- Improved the no-mouse screen with a sharper mouse icon.

## 0.9.17 — 2026-12-15

- Added experimental support for another VXE R1 NearLink revision.
- Refreshed screenshots, including the Preferences and no-mouse screens.

## 0.9.16 — 2026-12-15

- Added a **Preferences** page with tray icon previews, start-at-login, start-minimized, low-battery settings and refresh intervals.
- Preferences stays available without a mouse; a clear no-mouse page replaces the empty overview, and the selected page survives a reconnect.
- Low-battery warnings now use a configurable 5–50% threshold (default 15%).
- Read-only and unsupported mice now disable every configuration control, including overview switches, DPI/performance controls, profile buttons and tray actions.
- Fixed a Preferences switch rollback loop that could repeat indefinitely.
- Receiver and cable connections for the same mouse now share a control lock; different vendor families stay independent.
- Permission loss, receiver-only support, unsupported models and support reports now show clearer messages and are no longer swallowed by optional reads.
- The tray registers before a mouse connects and falls back to a window when no tray host is available.
- Saving a udev rule now uses a file dialog; the configuration directory is restricted to the current user.
- The AppImage now includes the `atkctl` CLI entry point.
- Added accessible labels to configuration controls and tray menus.

## 0.9.15 — 2026-12-15

- Stacked now uses five 20% cells and the same charge colours as the other tray styles.

## 0.9.14 — 2026-12-15

- Added Number and Stacked tray icon styles.

## 0.9.13 — 2026-12-15

- Battery and Ring now use the same cyan charging colour as the existing tray styles.

## 0.9.12 — 2026-12-15

- Removed the opaque center from the Ring tray icon; it now follows the panel background.

## 0.9.11 — 2026-12-15

- Added Battery and Ring tray icon styles.

## 0.9.10 — 2026-12-15

- Fixed tray style radio buttons staying checked after switching icons on KDE.

## 0.9.9 — 2026-12-15

- Fixed tray icons accumulating after mouse sleep/wake.

## 0.9.8 — 2026-12-11

- Added **ATK F1 V3 Ultimate+** DPI support (experimental).
- Fixed a false “mouse did not switch DPI stage” error on `0xFF05` mice.

## 0.9.7 — 2026-12-09

- Added **ATK A9 NB Ultra** support (experimental).
- Added **VXE R1 SE+ HyperCore 26K** support (experimental).

## 0.9.6 — 2026-12-06

- **Stage add/remove no longer rewrites polling.** `add-stage` and
  `remove-stage` write only the stage-count and active-stage pairs instead of
  the whole system row, so a polling change made in between is not reverted.
- **Left-click lockout guard.** Remapping the last button that has Left click
  is refused unless confirmed: the GUI shows a confirmation dialog and
  `atkctl button` needs `--force`.
- **DPI spin buttons stay on the sensor grid.** Above 10,000 DPI (ultra
  sensors) and 30,000 DPI (step-50 sensors) an arrow press now moves to the
  next selectable value. Before, the spin could show a value such as 12,010
  while 12,000 was written.
- **`--debug` keeps stdout clean.** The raw HID dump now goes to the debug log
  on stderr, so `atkctl --debug --json …` stays parseable.
- Removed a CI log archive that had been committed under `.cache/` and was
  included in release tarballs.
- Added **experimental support for the ATK A9 Plus 3.0** (CID/MID `2,34`,
  firmware `1.0.20`, over the `373b:1216` 1K receiver). The owner's report
  (issue #17) shows a `0xFF05` settings block: polling 1000 Hz, lift-off level
  6, debounce 8 ms, Motion Sync on, ripple off, sleep 30 s and class-0 button
  records. Polling, lift-off, debounce, Motion Sync, ripple, sleep and button
  remapping are writable. The sensor is unidentified, so DPI and stage colours
  stay read-only; the model has no lighting, rotation or performance mode.
- Added **experimental support for the ATK F1 V3 Ultimate+** (CID/MID `1,62`,
  firmware `1.21`, over the `373b:1278` 8K dongle). The owner's report (issue
  #19) shows a complete `0xFF02` settings surface with 8 kHz polling, five DPI
  stages, rotation, lighting, performance mode and the standard button records.
  All of those are writable except DPI and stage colours: the report omitted
  the raw registers and the sensor is unidentified, so the DPI codec is still
  unverified.
- Recognized the **VXE Dragonfly R2** (CID/MID `2,19` over `0xFF05`) as a
  read-only catalog entry from the issue report. The attached report is
  missing, so settings stay blocked until the owner provides the raw blocks.
- **The one-line installer installs published releases again.** `get.sh` no
  longer refuses a release older than the checkout's `VERSION`. When a release
  predates `install.sh --udev-only`, the installer writes the host udev rule
  directly instead of aborting, so Flatpak and tarball installs work while
  `main` is ahead of the latest tag (issue #16).
- **Install docs no longer pin an unpublished download.** README and the
  installation guides use the `atk-control-X.Y.Z` placeholder, and
  `scripts/check_docs.py` checks that placeholder instead of requiring the
  checkout's version in a filename.
- **README rewrite.** The project page now leads with a screenshot, supported
  hardware and install, with protocol detail moved into the guides.
- Promoted the **ATK A9 Ultimate** to verified after its owner confirmed
  settings writes, read-back and reconnect persistence on both the cable and
  the 8K dongle. Lift-off code `6` remains unmapped and the model records that
  caveat.
- Clarified that **Verified** means owner-confirmed on the exact model with
  recorded evidence and caveats; it no longer implies every advertised control
  was scripted.
- **Installer permission fixes.** `install.sh --udev-only` installs only the
  host rule in `/etc/udev/rules.d`, and the installer now checks Python/GTK
  dependencies with distro-specific commands before copying anything.
  `uninstall.sh` removes both the prefix rule and the host rule.
- **In-app permission recovery.** Discovery reports a blocked hidraw node as a
  permission state rather than “no device”; the app explains the problem and
  offers a one-prompt `pkexec` fix on native installs, or copyable commands and
  a save-rule button inside Flatpak. A Rescan action retries without restarting.
- **Package ownership guard.** System installs and uninstalls refuse to
  overwrite or delete files owned by pacman, dpkg or rpm unless `--force` is
  passed. This keeps the script from fighting a package-managed installation.
- **Docs.** README installation is ordered AUR → install script → Flatpak →
  AppImage → source, with host udev and uninstall guidance.

## 0.9.5 — 2026-11-14

The support process now lives in the model table instead of in prose.

- **One support level per model.** `Model.support` is `recognised` (read-only),
  `experimental` (writable, not tested control by control) or `verified`
  (tested, with evidence). It replaces the `experimental` boolean, which meant
  "read-only" in code while the README used "Experimental" for writable models —
  the same word for two opposite things. The app banner, `atkctl status`, support
  reports, the README table and the promotion rules all read this one field.
- **Verified entries carry their evidence.** `Model.evidence` records the issue,
  firmware, links and date, and a test fails if a verified entry has none. The
  two verified models now carry what was actually tested.
- **Writes are gated per feature.** DPI writes are refused while the model's
  sensor is unidentified: the sensor selects the DPI encoding, so the same wrong
  codec encoded and decoded the value and read-back could not catch it. That is
  the 0.9.1 A9 Ultimate bug (DPI five times too low); polling, buttons and the
  rest stay available, which is what an unidentified sensor should block.
- **Model-table invariants are tests**: every entry declares a known level, every
  sensor name exists in `SENSORS`, and no identity is duplicated inside a table.
- The README hardware section is split into Verified, Experimental and
  Recognised, and the family entries that are writable on inherited evidence
  (MAD R MAJOR and relatives, X1 Pro Max, R1 Ultra and others) are listed as
  experimental instead of "recognized / not individually tested", which read as
  weaker than their actual access.

## 0.9.4 — 2026-11-14

Fixes from an external code review of 0.9.1, verified against the tree before
each change. Every item below has a regression test.

- **State and safety**
  - `commit_settings()` reads the active profile from the mouse instead of
    trusting the cached state. A profile changed with the mouse's own button, or
    by another tool, was silently reverted by the save.
  - A failed identity read on a later refresh no longer drops the known model.
    It used to count as a normal poll miss and downgrade a PAW3950Ultra mouse to
    an unknown step-50 one, misreading every DPI value five-fold.
  - The v1 controller refuses writes itself when the model is read-only. Only the
    worker and the CLI checked before, so a direct caller could write to an
    experimental model.
  - `atkctl dpi --stage 0` is rejected. It used to be falsy and silently edit the
    active stage; `--stage` is 1-based.
- **One source of capabilities.** The worker now publishes the controller's own
  capabilities with the state, and the window and tray consume them instead of
  rebuilding from the model tables. A cabled A9 Pro Max 2.0 offered 125-1000 Hz
  in the GUI while `atkctl` offered up to 8000 Hz, and the tray resolved every
  mouse through the v1 table, so an R1 NK appeared as "VXE R1 Pro".
- **Timing**
  - a receiver that never answers command `0x03` is skipped after three misses
    instead of costing 1.8 s on every live poll;
  - a sleeping mouse costs one exchange per identity attempt instead of three: a
    failed connect is 1.8 s rather than 5.4 s.
- **Transport**
  - `0xFF05` memory replies are matched against the requested address, so a late
    reply can no longer be read as the next chunk and shift the DPI table that
    the following write sends back;
  - `--debug` now reaches the controller and the transport instead of being
    dropped in the CLI;
  - `0xFF05` support reports include the memory blocks (DPI table, sensor mode,
    LED, buttons). They were empty, so a `--raw` report from an unknown v2 mouse
    carried no device bytes at all.
- `373b:1216` (the NearLink NANO receiver) is in the receiver ceiling table now,
  instead of being detected only by its product name.
- `0xFF05` setters apply the same local checks as v1: polling must be in the
  link's rate list, stage colours and button remapping must be supported, and
  lift-off must be one of the model's choices.
- The v2 notice no longer claims the firmware is unvalidated; it says what is
  true (read-back verified, not yet verified control-by-control).

## 0.9.3 — 2026-11-13

- Wrote down what the two status words actually mean, because the README and
  `CONTRIBUTING.md` disagreed. **Verified** now means the contribution
  checklist: each advertised setting tested on that exact model, read back,
  restored, power-cycle checked, and the evidence recorded in
  `docs/PROTOCOL.md`. **Experimental** is now an explicit tier below it: an
  owner's report plus the family's proven transport, writes enabled and verified
  by read-back, but not tested control by control. The ladder and the checks are
  in [docs/TESTING.md](docs/TESTING.md) and
  [CONTRIBUTING.md](CONTRIBUTING.md).
- Accordingly the **ATK Dragonfly A9 Pro Max 2.0 returns to experimental**. Its
  owner confirmed that settings work and persist across a power cycle on both
  links, which is enough to keep it writable but not enough for the verified
  claim added in 0.9.1; that claim was ahead of the evidence. Nothing changes in
  the app. Once the control-by-control checks are recorded in `docs/PROTOCOL.md`
  it moves back to verified.
- Experimental models are tracked with a `needs-verification` label on their
  issue, which may be closed as soon as support ships.

## 0.9.2 — 2026-11-13

- Added **experimental support for the VXE R1 SE+** (CID/MID `2,31`, firmware
  `3.15`, over the `373b:1085` 1K receiver). It was already recognized from the
  read-only catalog; the owner's report shows a complete `0xFF02` register set —
  four user DPI stages inside the sensor table, the six standard button records,
  a readable rotation row and lighting — so polling, DPI stages and colours,
  lift-off, debounce, sleep timer, Motion Sync, straight-line, ripple, rotation,
  lighting, profiles and button remapping are now writable. The sensor stays
  PAW3395SE with the 100-18,000 DPI table, which matches the retail
  specification. No write has been tested on hardware yet.
- The read-only catalog drops to 25 entries, since `2,31` moved into the
  supported model table.

## 0.9.1 — 2026-11-13

- Promoted the **ATK Dragonfly A9 Pro Max 2.0** from experimental to verified.
  The hardware owner tested both links (`373b:1264` cable, `373b:11dc` 8K
  dongle) and confirmed that settings are written correctly and survive a power
  cycle. Its identity table, sensor, polling ceiling and capability flags were
  already correct in 0.9.0. (Reversed in 0.9.3: the confirmation did not cover
  each control, which is what the verified claim requires.)
- **Lift-off on `0xFF05` mice is a vendor level, not millimetres.** The value is
  `config[5] + 1`, so a firmware that uses levels outside the known 1/2/3 map
  used to display `Lift-off: unknown`, which looked like a read failure. It now
  prints `Lift-off: level 6 (unmapped)`, the Device page note says the same, and
  the report keeps the raw number. Mapping the extra levels needs the vendor's
  option list for that model.
- The **receiver firmware** is now read for `0xFF05` receivers (command `0x88`)
  and shown in `atkctl status`, the Device page and support reports. The A9 Pro
  Max 2.0 reports mouse `1.0.14` and dongle `1.0.19`; previously only the mouse
  version was visible.
- Corrected the **ATK A9 Ultimate sensor** to `PAW3950Ultra`. ATK HUB's own model
  table lists CID/MID `1,3` as an Ultimate-tier mouse with that sensor, and the
  unit's stage records decode as 400/800/1600/3200 under the ultra encoding
  instead of 2000/4000/8000/16000 under step-50. The DPI values it displayed
  were therefore five times too high, and a DPI set from the app landed five
  times too low on the mouse. The DPI list was also capped at 30,000 instead of
  42,000.
- Cross-checked the `0xFF05` command map and the CID/MID table against the
  reference reverse engineering: all command numbers, the memory map and the
  identity entries for `2,1`, `2,8`, `2,14` and `2,27` agree.

## 0.9.0 — 2026-11-12

- Added **experimental support for the ATK A9 Ultimate** (CID/MID `1,3`,
  `373b:11b6` cable and `373b:11d9` 8K dongle). It speaks the `0xFF02`
  protocol, so polling, DPI stages and colours, lift-off, debounce, sleep,
  Motion Sync, straight-line, ripple, rotation, lighting, profiles and button
  remapping are enabled. The sensor is not identified yet, so the DPI list stops
  at 30,000, and the lift-off code the unit reports (`6`) is not in the known
  1 mm / 2 mm map, so the UI keeps warning about it until it is confirmed. The
  `373b:11d9` dongle is now named in the Device page.
- Added **experimental support for the VXE R1 NK (NearLink)** over `0xFF05`
  (CID/MID `2,8`, `373b:1216` NANO receiver / `373b:124c` cable). Polling, DPI,
  lift-off, debounce, sleep, Motion Sync, straight-line, ripple, profiles and
  button remapping are enabled; the model has no rotation, lighting, stage
  colours or performance-mode hardware, so those pages stay hidden. The
  receiver also answers for an R1 S NK (`2,9`), so the model still comes from
  CID/MID only.
- Wired links are no longer capped at 1 kHz when the mouse reports a faster
  rate. The A9 Ultimate reports 4000 Hz on its cable, so `atkctl caps` and the
  Device page now show a 4 kHz ceiling instead of contradicting the mouse.
- `0xFF05` battery replies now expose the pack voltage (percent, then millivolts
  little endian), which restores the voltage line the 0.6.1 battery-only path
  reported and the 0.7.0 rewrite dropped.
- `0xFF05` replies with status `0x73` are treated as unsolicited device events
  instead of being matched against the command in flight.
- The R1 NK firmware reports eight DPI slots regardless of how many are
  configured and stores a slot's factory-default button as class `0`; unused
  0 DPI slots are trimmed so they cannot be selected, and class `0` is decoded
  as the slot default for models that declare it.
- Support reports now name the configuration protocol (`0xFF02` or `0xFF05`).
- Neither new model has been validated on physical hardware by the project yet.
  Both were implemented from the reporters' device reports and, for the R1 NK,
  from a command-by-command mapping of the vendor channel.

## 0.8.0 — 2026-11-11

- Added an **experimental device catalog** derived from the public ATK HUB
  device list. Twenty-six ATK F1/X1/Z1/U2/A9 and VXE R1 SE/R1S+/V3/X3
  identities are now recognized by CID/MID, together with the CORE26K sensor
  (50–26,000 DPI). These models are deliberately **read-only**: identity,
  battery and readable settings are shown, but every write is rejected until
  the transport and commands are verified on that hardware.
- The UI explains why a catalog model is read-only, disables settings pages,
  and points at the report workflow. `atkctl status` labels the state and
  `atkctl` rejects writes with a clear error. This is recognition, not a claim
  of full support.
- Kept the catalog separate from verified models so a shared receiver or a
  CID/MID collision cannot silently enable unsafe writes. Promotion to full
  support still requires a device report and hardware testing.

## 0.7.0 — 2026-11-11

- Added experimental **full settings** support for the ATK Dragonfly A9 Pro Max
  2.0 family (`373b:11dc` dongle, `373b:1264` cable) and other known
  `0xFF05` devices. Supported controls: DPI stages and colours, polling rate,
  lift-off distance, button remapping/reset, lighting, profiles, Motion Sync,
  ripple, angle snap, debounce and sleep. Sensor rotation and DPI-stage
  add/remove are not exposed by the protocol.
- The implementation is a clean-room reimplementation of the public
  `Kamrulhasan12345/atk-hub-linux` protocol observations and the
  `noosxe/atk-tool` v2 work. It does not copy code from either project; the
  reference repository has no declared license.
- Unknown `0xFF05` identities remain read-only. Settings are written directly
  to the active profile; the v1 profile-bounce commit is not needed.
- This has **not been validated on physical A9 hardware**. The 125-test suite
  covers the frame checksum, command payloads, DPI/button/lighting setters and
  unknown-device fallback; v1 MAD R+ and VXE R1 Pro behaviour is regression
  tested separately. Bluetooth has no configuration channel.

## 0.6.1 — 2026-11-11

- Added experimental **battery-only** support for the ATK Dragonfly A9 Pro Max
  2.0 (`373b:11dc` dongle, `373b:1264` cable) and other `0xFF05` devices with
  a 64-byte report 8 collection. Charge level and voltage are read with the
  newer battery query; DPI, buttons, lighting and profiles remain disabled.
  This was implemented from the reporter's discovery report and the public v2
  reverse engineering in `noosxe/atk-tool` PR #15; it has not been tested on
  physical A9 hardware yet.
- `atkctl scan --all` labels these devices `supported (battery-only)`, and
  `atkctl support` writes a discovery report so the descriptor is captured.

## 0.6.0 — 2026-11-11

- Added a discovery report for unrecognised ATK/VXE devices. `atkctl support`
  and the Device page now work when no supported mouse can be opened, listing
  each vendor HID interface, report descriptor, usage pages and report IDs.
  `atkctl scan --all` shows the same candidates. This is diagnostic only; no
  unsupported protocol is opened for writing.
- Added `atkctl battery` and `atkctl watch` for scripts and status bars. Both
  are read-only; `watch` can print JSON lines and stop after a fixed sample count.
- Polling changes now write only the polling field instead of rewriting the
  whole system row, removing a read-modify-write race with stage changes.
- Preserved button-slot indexes when an individual button record fails its
  checksum, so remapping a later button cannot overwrite a different physical
  button. Unreadable slots are disabled in the UI and can be repaired by
  restoring defaults.
- Rejected implausible battery percentages and charging flags instead of
  displaying impossible values.
- Refreshed the device picker when the hidraw device list changes even if the
  rendered mouse state is unchanged.
- Re-registered the tray item when the StatusNotifier watcher restarts, and
  fell back to the main window when no watcher is available.
- Delivered failed tray actions as desktop notifications and tray-tooltip
  feedback when the window is hidden.
- Labeled the read-only Competitive MAX 13K sensor mode in the UI and CLI.
- Guarded the distribution lookup in support reports.
- Cached the tray icon and stopped emitting redundant StatusNotifier signals.
- Deferred loading the GTK window module until the window is opened.
- Added `atkctl --version`, removed dead lift-off constants, and dropped the
  stale CI branch filter.
- Documented the residual scope of the vendor-wide udev rule.

## 0.5.3 — 2026-11-08

- Added structured logging with `--debug` / `ATK_CONTROL_DEBUG=1`.
- Fixed stage-colour canonicalisation for callers passing a colour without `#`.
- Removed the unreachable long-range setting and its dead protocol/UI paths.
- Added profile-commit recovery and retry backoff after a failed poll.
- Added regression tests for colour canonicalisation, tray DPI events, retry
  backoff, lock-directory safety, CLI and transport.
- Added ruff/mypy CI checks, coverage reporting, version-source validation,
  scoped workflow permissions and pinned action commits.

## 0.5.2

- Fixed foreground polling while the window is visible.
- Fixed stage-colour redraws, tray DPI values/IDs, charging styling and
  light-theme drawing.
- Added per-stage colour debounce timers.
- Made local package versions derive from `config.VERSION`.
- Cleaned up uninstall autostart and installed the license file.

## 0.5.1

- Fixed the Flatpak tray bus-name generation.

## 0.5.0

- Removed the tray item while no mouse is connected.
