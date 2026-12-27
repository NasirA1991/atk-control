# Game Profiles design review

Reviewed 2026-12-20 by the implementing branch. Worktree:
`/home/nasir/Projects/atk-game-profiles-impl`, branch
`feature/game-profiles`, created from the research base.

## Reviewed revisions

| Ref | Revision | Role |
| --- | --- | --- |
| `main` / `origin/main` | `6389c713dfc1d29bd36d789f9b451223b1a1686a` | Latest reviewed application code (0.10.0) |
| `feature/game-profiles-design` / origin | `36400b78a9b6e7fec04d9ce97a3ef09d799025a4` | Research branch; only `docs/design/game-profiles/` differs from main |
| `audit/performance-baseline-0.10.0` / origin | `7f92e73027f72fe2bed0841f1fd622bd38c4a99c` | Completed, separate performance baseline |
| `feature/ultra-long-range` | `e7883929270ad855b8dd400e75920f67b7e7127b` | Separate unmerged feature; not used as this branch's base |

The implementation branch starts at the research commit, so its application
code is byte-for-byte the reviewed main code. The design files are retained
for reference. The unmerged performance and Ultra Long Range branches were not
merged into it.

## What was reviewed and run

All 27 tracked files under `docs/design/game-profiles/` were read, including
all seven PNG mockups and the Python research tools. The project revision was
also inspected in `atk_control/` (controller, worker, capabilities, config,
state, UI, tray, CLI, diagnostics), its tests and its Flatpak manifest.

Run from the design directory:

- 24 design tests via `python3 -m unittest discover -s . -p 'test_*.py'`:
  **all passed** (policy, aliases, profile-view projection, icons, Steam log
  study and the isolated-bus lab).
- `preview.py --capture` and `preview.py --capture --a9`: both exited 0.
  The capture mode changes some committed PNG bytes, so the mockups are a
  visual reference rather than byte-reproducible build artifacts.
- The host GameMode portal reports interface version 4 and `Active=false`;
  the CachyOS PPD hold list is empty. `observe.py` printed `inactive` for both
  without changing device or desktop state.
- The host has no installed ATK Flatpak bundle, so the packaged-sandbox probe
  could not be repeated here. The research lab records that probe; the
  manifest was inspected statically.

Upstream checks included xdg-desktop-portal's GameMode portal documentation and
implementation, Feral GameMode's launch options and client reaper, Flatpak's
sandbox policy, Steam's game-process log path and reported RunningAppID issue,
the CachyOS game-performance wrapper, and launcher source trees for Steam,
Faugus, Lutris, Heroic, Epic/Legendary, Bottles, Minigalaxy, Prism/MultiMC,
Modrinth and XMCL, and emulator metadata formats.

## Verdict

The overall direction is sound: keep local names and game links local, use the
onboard bank switch rather than bulk settings replay, keep detection explicit
and manual fallback always available, and add no mandatory service or broad
sandbox permission.

The proposal is not safe to implement literally in four places: its device
identity mechanism is undefined, it treats writable settings as profile-scoped
without bank-level evidence, it has no trusted title-detection source despite
the title-automation aspiration, and most automatic library scanning assumes
host file access that a Flatpak app does not have. The prototype also contains
fixture-only values and omits several required states. The implementation
therefore changes or restricts those parts as described below.

## P0 — must change before implementation

1. **Enrollment identity is not defined and the current identity is weak.**
   The design says rules must be bound to a stable local device identity and
   that two identical mice must never inherit each other's names or links
   (`implementation.md:118-130`), but it does not define that identity. The
   current app exposes no USB serial: the tested receiver has an empty
   `HID_UNIQ` and no USB serial, and the available identity reply contains no
   unique-identifier bytes. The local HUB web bundle's own game-config binding
   similarly identifies devices by vendor/product/CID/MID, not per physical
   unit; its
   foreground monitor is a separate native component we do not have.
   **Correction:** use local enrollment records with a strong key when the
   receiver's pairing identifier or a non-empty HID unique identifier exists,
   and a separate weak model/link fingerprint. Strong unique matches may load
   automatically. Weak identities require an explicit per-connection selection
   and disarm on reconnect. Two records with the same fingerprint are
   ambiguous and must prompt rather than choose. Names, game links, snapshots
   and automation preferences are stored by enrollment ID, not by a model name
   or hidraw path. No raw pairing identifier is stored or exported.

2. **Flatpak cannot perform host-wide launcher or emulator inventory.**
   The current manifest grants no home filesystem access
   (`packaging/flatpak/io.github.atkcontrol.AtkControl.yml:7-17`). Host
   Steam/desktop-entry/icon paths and Steam logs are inaccessible. A
   portal-selected file does not expose its sibling launcher files.
   **Correction:** native ATK Control may scan a bounded, fixed set of known
   per-provider roots on explicit user request. The Flatpak build relies on
   manual entries and user-selected files, with a clear in-page explanation.
   No new filesystem, host-bus or secret-store permission is added.

3. **Credential-bearing stores are not game inventory.** Modrinth's
   `app.db` contains account access/refresh tokens alongside instance data;
   XMCL's `user.json` contains tokens while its instance metadata lives
   elsewhere. Steam's `gameprocess_log.txt` is private and can contain
   command-line text. **Correction:** never open those databases or account
   files for discovery. Do not persist or log raw launch commands, logs,
   command lines, account data or full library exports. The selected title,
   provider, a stable provider ID and local install discriminator are enough.

4. **Profile storage scope is not established field by field.**
   The design's candidate table (`README.md:52-66`) and the current protocol
   show all supported settings in the active configuration bank, but the
   existing owner evidence only changed fields on profile 1 and cycled banks
   with identical values (`docs/audit/confirmed-edits-review-0.10.md:319-339`).
   HUB's profile-switch UI treats the configuration as one bank; it does not
   publish a field-level per-profile/shared map. **Correction:** show profile
   previews as last-observed snapshots with their age and a visible
   "storage scope unverified" caveat. Do not label a field "per profile" until
   independent values are tested in two banks on that exact hardware. Shared
   device/link facts (identity, firmware, battery, pairing) are explicitly
   outside the settings preview.

## P1 — significant corrections

1. **GameMode `Active` is not a game or title signal.** Its upstream contract
   is a boolean for whether any registered GameMode client is active
   (<https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GameMode.html>).
   It has no title, PID or owner. Launchers can hold it for their own lifetime
   (Feral documents `gamemoderun %command%`; launchers can opt in themselves),
   and non-game clients can register. Interface version 4 added the property;
   older portal versions can expose the interface without `Active`.
   **Correction:** no title-specific automatic switching. If automatic mode is
   enabled, it uses one shared "gaming" profile for a GameMode session, is
   default off, requires the user to accept the broad meaning of the signal,
   requires interface version >=4 and the property, restricts itself to one
   selected profile, and never exposes linked game titles as the reason for
   the switch. Per-game links remain manual. This branch implements the shared
   GameMode path only as an explicit opt-in; it does not claim to identify the
   running title.

2. **The intent model is not complete.** `session_policy.py` has only
   `observe`, `tick` and `interrupt`. It has no explicit manual start or end,
   no suppression-until-inactive after End, no failed/denied operation state,
   no ownership token, no changed-device result and no source-loss recovery
   state. `test_policy.py` tests transient signals rather than explicit manual
   cancellation. **Correction:** the production state machine is separate and
   covers the implementation plan's transitions: idle/ready, debounced start,
   starting, active, ending, interrupted/review, and manual suppression. The
   worker returns typed completion results; a no-op writes nothing and takes
   no ownership.

3. **A false GameMode value or source loss is not proof of a clean game
   exit.** A missing backend, a portal or backend restart, D-Bus loss, suspend
   and ambiguous device identity can all produce a false or missing value.
   PPD holds are even weaker: system-wide, caller-supplied fields, no UID, and
   cancellable independently of the game. **Correction:** loss/uncertainty
   (portal owner loss, connection close, device reconnect, source version loss)
   disarms the session and surfaces a review action; it never triggers a
   restoration write. No PPD observer is shipped. Suspend is handled only to
   the extent that it produces a loss/unknown event; do not claim guaranteed
   suspend handling.

4. **GameMode true at startup and delayed backend initialisation.** The
   prototype ignores an initial true, but a delayed backend becoming true can
   look like a new rising edge. **Correction:** require a known inactive
   baseline and a short settling period after subscribing/restarting before
   accepting a start edge. A true already present at startup is shown as
   "GameMode already active" and does not switch; the user may start a manual
   session, which takes a fresh starting profile.

5. **"No launch options" has a product consequence.** Automatic GameMode
   switching only works for games already using GameMode; most Steam titles
   need a launch option unless the game itself registers. The user-facing
   wording must state this. Manual profile selection, game links and the
   explicit Start/End session remain the universal path. No wrapper, launcher
   edit, systemd scope or autostart helper is added.

6. **P0/P1 launcher mistakes and limits.**
   - Windows Epic `.item` paths belong to Epic's Windows EGL; native Legendary
     uses `<config>/installed.json`. Do not use the wrong reader.
   - Dolphin covers are `<ROM basename>.cover.png` beside the ROM, not
     `title.cover.png`; GameTDB IDs require disc/frontend data this project
     should not extract.
   - PCSX2 icon lookup order and formats are broader than `png/jpg`.
   - RetroArch thumbnail names come from playlist/game names with a documented
     character replacement, not just a normalized label; the format list is
     broader than the research helper.
   - Faugus `icons-nolauncher` names use a formatted title, not the game ID.
   - Minigalaxy's fresh canonical icon is in the cache path; the support icon
     may be a copied snapshot.
   - Prism/MultiMC/PolyMC icon keys can be built-in and icons may be svg/ico;
     instance roots can be overridden. Modrinth XMCL do not have the same
     exported-shortcut path.
   - The research lab tested generic helpers and bounded Steam JPEG decoding,
     not real launcher backends, Flatpak integration or running detection.
   **Correction:** support upstream-verified inputs only. v1 discovers native
   exported desktop shortcuts, native Steam appmanifest inventory with
   StateFlags bit 4, and (if enabled) local RetroArch playlists. Other
   launchers are manual unless their own exported shortcut exists. Native
   Steam tool/runtime entries are filtered conservatively and can be hidden;
   no database/account file or network API is read.

7. **Long-lived or external manual overrides.** A profile switch from a
   physical button, another app, or an ATK CLI process can change the bank
   outside the session state machine. A restore based only on "current profile
   is target" cannot distinguish the auto target from the user selecting the
   same target again. **Correction:** app-originated manual operations cancel
   and invalidate automatic ownership before the edit. Worker state/profile
   drift, reconnect, generation changes and source loss disable restoration.
   The worker request carries an id, action, target, baseline and expected
   target; it rechecks identity, profile and clean queue immediately before
   dispatch. External same-target changes remain indistinguishable and are
   documented rather than promised.

## P2 — minor corrections and checks that passed

- The CachyOS wrapper does **not** run the game directly when no performance
  provider binary exists; it exits. Its fallback depends on binary presence,
  not a working service. The research text should not call it fail-open. We do
  not ship a PPD trigger.
- The Steam game-process log is private, format-fragile and native-only; the
  research's 7/45 disagreement observation is reason enough not to use it for
  writes. It stays research/possible manual suggestion, never production
  automatic switching in this branch.
- The five researched local-stream/launcher paths must be treated as untrusted
  data. Never execute `Exec`, `TryExec`, actions or URLs, and never log raw
  command lines. File names and titles are plain text, not markup.
- `test_aliases.py` has no direct `unittest.main()` entry point, so the
  documented direct test command list did not include it; discovery runs its
  three tests. It passed.
- The prototype's target list excludes profile 1 (`preview.py:74-76`,
  `self.names` is slots 2-4) and its summaries use fictional values from
  `profile_view.py`. Production must allow all available slots and must never
  use fixture values for a real device. Last-observed snapshots and unread
  placeholders replace the fictional values.
- The prototype has no enrollment UI, automatic-mode control, edit/remove game
  actions, offline identity selection or error recovery. These are implemented
  as new production surfaces, not copied from the mockup.
- The research README's "launch games normally" should be qualified: only
  games already using GameMode can drive the shared automatic signal.
- The host observations (Steam cache counts, log event counts, 3/5 JPEG
  decodes) are local and not independently reproducible from the repository.
  No such counts are used as product evidence here.

### Upstream evidence that support the corrections

- xdg-desktop-portal GameMode portal: property and versioning
  (<https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GameMode.html>,
  <https://github.com/flatpak/xdg-desktop-portal/blob/main/desktop-portal/gamemode.c>).
- Feral GameMode launch and reaper behavior
  (<https://github.com/FeralInteractive/gamemode>,
  <https://github.com/FeralInteractive/gamemode/blob/master/daemon/gamemode-context.c>).
- Flatpak sandbox filesystem and portal policy
  (<https://docs.flatpak.org/en/latest/sandbox-permissions.html>).
- PowerProfiles D-Bus API (system bus and caller-supplied holds)
  (<https://upower.pages.freedesktop.org/power-profiles-daemon/gdbus-org.freedesktop.UPower.PowerProfiles.html>).
- Steam appmanifest/library and process-log references
  (<https://developer.valvesoftware.com/wiki/Steam_Application_IDs> and the
  RunningAppID regression discussed in the research).
- Launcher sources inspected: Steam, Faugus, Lutris, Heroic, Legendary,
  Bottles, Minigalaxy, Prism/MultiMC, Modrinth, XMCL, RetroArch, PCSX2 and
  Dolphin. Their specific path corrections are listed above.
- A locally downloaded ATK HUB Compx/Bitmouse/js web bundle (not part of this
  repository) shows HUB's own game-config manager using the foreground app
  monitor, a 300 ms debounce, a `default` binding and numeric profile indexes.
  Its device binding uses model/CID/MID, not a physical-unit serial. That
  reference is useful for switch caching, but it is not a title source for ATK
  Control and its native monitoring component is not part of this project.

## Implementation decisions from this review

- Names and game links are local per enrollment and slot. Renaming is a local
  metadata write only.
- Use an explicit strong/weak enrollment model. Strong: receiver RF pairing
  identity or non-empty HID unique identifier. Weak: model/link fingerprint
  that requires user confirmation each connection. Identical units must not
  silently share names or links.
- Keep four profile slots because the current app's contract exposes four
  (1-4), and the HUB's current-configuration command uses a numeric profile
  index. There is no discovered per-model count in this codebase; invalid
  indexes remain guarded and the limitation is documented.
- Store last-observed profile snapshots with age and an unverified-scope warning.
  They are display-only and are never replayed.
- Add a native/Flatpak split for library discovery. Never add host filesystem
  permissions. Never read credential stores. Manual library operations work
  everywhere, including with no mouse.
- Implement a complete worker-delivered automation result, a richer intent
  state machine and a private recovery record. Default all automation off.
- Provide explicit manual Start/End session operations in the window and tray.
  The manual path needs no D-Bus subscription.
- Ship an opt-in GameMode shared-profile mode only if the owner accepts its
  broad semantics. It is not title detection. If direct source-loss, portal
  version, identity or profile validation fails, switch nothing and show a
  review state.
- Keep per-game title automation out of this branch. The Steam log, lid/pidfd
  research, GameMode and PPD are not sufficient title evidence.
- Use a dedicated local store rather than expanding `config.py` with a deep
  nested configuration object. This preserves existing preference behavior and
  makes private schema validation explicit.

## Verification still requiring owner approval

No physical mouse settings, profile switches or hardware writes were used for
this review or its design tests. The following remain owner-approval gates:

1. A controlled MAD R+ profile 1 -> 2 -> 1 switch with full readback, to verify
   the current hardware's four-bank behavior and confirm no unexpected
   settings/identity change. No bank contents should be edited.
2. Any field-level per-bank storage test. This requires independent values in
   two banks and a safe restoration plan; it cannot be replaced by static
   inspection or the fictional prototype values.
3. Any GameMode end-to-end launch/exit test with real games, including Steam
   native/Flatpak, Proton, overlapping games, source loss and suspend.
4. A packaged Flatpak observer test on a host with the new bundle installed;
   the current machine has no ATK Flatpak installation.
