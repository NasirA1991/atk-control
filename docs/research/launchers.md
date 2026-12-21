# Launcher and emulator inventory, launch and exit research

Research branch `research/launcher-fixtures` · 21 December 2026

This note looks at how Linux game launchers and common emulators record
installed games, launch them, and announce that a game has ended. It extends
the [game library design](../design/game-profiles/library.md) and
[session-detection design](../design/game-profiles/detection.md) with file
formats, lifecycle behaviour and native/Flatpak locations. Synthetic fixtures
for the formats are in [tests/fixtures/launchers](../../tests/fixtures/launchers/).

No launcher, game, emulator or Flatpak application was started for this note.
No personal game library, account data, Flatpak installation or other user data
was inspected. The evidence is public source and public packaging metadata,
pinned below, plus one read-only scan of synthetic desktop entries through the
current tree's scanner. Internal formats can change without notice; these are
not stable public APIs.

## Bottom line

1. **Inventory is local but inconsistent.** Heroic, Lutris, Faugus, Bottles,
   Minigalaxy and Prism can expose local install records. For emulators,
   RetroArch playlists and RPCS3's `games.yml` are the clear human-readable
   exceptions; most others scan a directory or keep a binary cache. Epic has no
   official Linux client or Flatpak; its Linux routes are third-party.
2. **An installed-game record is not a launch proof or an exit proof.** The
   database or cache can be stale, a playlist can point at a missing ROM, and a
   title can launch through a second launcher or wrapper.
3. **No supported external game-start or game-exit API was found.** Start and
   stop notifications are process-local: Electron IPC, GObject/Qt signals or
   Python signal managers. A few launchers also write private state files.
   Those files are useful research evidence, not imported contracts.
4. **Launch commands are not blocking by design.** Export shortcuts generally
   ask an already-running launcher to start the game, and that request can exit
   immediately. Legendary's `launch` uses `Popen` without waiting. Runner
   process lifetime is an implementation detail and can end before or after
   the actual game.
5. **The desktop-entry reader needs ID-aware game/launcher separation.** The
   current tree filters most launcher application IDs and the emulator
   categories. One real ID is missing from its guard:
   Minigalaxy's application entry is currently returned as a game. This is
   recorded here and in the fixtures; it is not changed in this research branch.
6. **Flatpak changes data roots and file visibility.** Launcher XDG roots move
   below `~/.var/app/<app-id>/`; host games may still be reachable because of
   explicit filesystem grants. Bottles and Prism have no general host-home
   grant, while Lutris and Faugus have broad home access. There is no single
   safe filesystem assumption.

## Summary tables

### Inventory, identity and icons

| Source | Best local installed-game evidence | Useful identity | Local icon evidence |
|---|---|---|---|
| Heroic (Epic) | `legendaryConfig/legendary/installed.json`; installed entries only | `runner=legendary` + `appName`; scope to Heroic installation | `icons/<appName>.jpg` or shortcut icon; do not fetch `art_square` |
| Heroic (GOG) | `gog_store/installed.json`; join title with `store_cache/gog_library.json` | `runner=gog` + numeric `appName`; scope to installation | GOG in-install `goggame-<appName>.ico` or `support/icon.png`; then `icons/<appName>.png` |
| Lutris | `pga.db` row with `installed=1` and a usable `configpath`, plus the game YAML | Local numeric game ID; store service fields are secondary | `lutris_<slug>` in the data icon directory, or a user icon |
| Faugus | `games.json`; store-client and store-linked entries need review | `gameid`; store-specific fields `epic_app`, `gog_app`, `bnet_app` | `game.icon`/generated shortcut icon, then `icons/<gameid>.png` (legacy `.ico` possible) |
| Bottles | Usually a user-selected entry in `library.yml`; `bottle.yml` programs are candidates | Bottle + program ID; auto-discovered program IDs are not stable | Library icon or bottle `icons/<program>.png`, otherwise the generic Bottles icon |
| Epic Games Launcher (in Wine) | Installed `.item` manifests under the selected prefix | Namespace + catalog item + `AppName`; prefix is the installation scope | The `.item` manifest has no artwork; use a verified local shortcut/icon |
| Legendary | `installed.json` (standalone default `~/.config/legendary`) | `app_name`, with install scope | No artwork; prefer the caller's local icon/shortcut |
| Minigalaxy | Install directories containing `gameinfo` or non-empty `goggame-*.info` | GOG numeric ID, install directory | `support/icon.png`, then cache `icons/<id>.png`; cover `thumbnail.jpg`/cache `thumbnails/<id>.jpg` as fallback |
| Prism Launcher | Instance directories with `instance.cfg` | Persisted instance UUID, then instance directory ID | `iconKey` + configured icon directory; a generated shortcut's `instanceRoot/icon.png` |
| RetroArch | `*.lpl` playlists under the configured playlists directory | Playlist context + normalized ROM path (the current tree hashes these) | Configured thumbnail trees, matched by playlist label |
| RPCS3 | `games.yml` map of title ID to game directory | Title ID, with emulator config root as scope | Game's `PS3_GAME/ICON0.PNG`/SFO metadata; no per-entry icon in `games.yml` |

### Launch and exit exposure

| Source | Launch route | Game-start/exit exposure found |
|---|---|---|
| Heroic | `heroic://launch?appName=...&runner=...` via an exported shortcut; Electron protocol/CLI invocation | Internal renderer/backend `gameStatusUpdate`; runner child `close` is used internally. No public lifecycle interface; a second invocation can hand off and exit. |
| Lutris | `lutris:rungameid/<id>`; CLI `--list-games --json` and `--output-script` | In-process `GAME_STARTED`/`GAME_STOPPED`; private wrapper return-code file; single-value `cache/now-playing.txt`. No public lifecycle interface. |
| Faugus | `faugus-launcher --game <gameid>` (Flatpak wrapper equivalent) | Runner updates `state/faugus-launcher/running-games.json` (`gameid` → runner PID) and notifies its own tray. Private, best-effort state; no public interface. |
| Bottles | `bottles-cli run -p <name> -b <bottle> -- ...` or a portal desktop entry | In-process signals and a private `process_metrics.sqlite` session table; no public interface. |
| Epic official | Windows launcher in a user-selected Wine prefix; no official Linux/Flatpak client | Not available as a public Linux lifecycle service. |
| Legendary | `legendary launch <app_name>` | `Popen` without waiting; no lifecycle event or persistent session interface. |
| Minigalaxy | GUI only (no launch CLI); generated per-game shortcut optional | Startup check after three seconds and a `ps` path heuristic; no ongoing exit notification. |
| Prism Launcher | `prismlauncher --launch <instance-id-or-uuid>`; generated shortcuts use UUID | Local peer protocol accepts activate/import/launch; no exit event. Minecraft runs as a separate Java process. |
| RetroArch | Content launch/load plus exported shortcuts; no per-playlist desktop entries by default | Emulator process can remain after content is unloaded; no per-game exit API. |
| RPCS3 | CLI boot target, including `--no-gui`/`--headless` modes | No public content-session event; `games.yml` is inventory, not lifecycle. |
| Dolphin | GUI, `-e/--exec` file, `--batch` for UI-less runs | No per-content start/exit interface. |
| PCSX2 / DuckStation | GUI/direct content launch; separate process per emulator UI | Binary game-list caches; no external exit event. |
| PPSSPP / xemu | GUI/direct content launch | Recent/config data, not a complete durable library; no external exit event. |

## Selection rules supported by the evidence

**Game identity.** Keep provider, provider ID and installation scope. Use
titles only for display, never as identity. Do not merge a Heroic install, a
direct Legendary install and a Lutris entry solely because their display names
match. A desktop shortcut may be an alias for an entry already in a launcher
database; resolve its explicit handle before offering a duplicate.

**Artwork.** Use local files associated with the exact game entry, in this
order: a user override; a validated local icon referenced by that game's
generated shortcut; a per-game icon/cache file named by the launcher record
(Heroic `icons`, Faugus `icon`, Bottles library/bottle icon, Minigalaxy
`support/icon.png` or cache, Prism `iconKey`); a theme key explicitly named by
that game's data (for example Lutris's `lutris_<slug>`) resolved from known
local theme roots; then initials. A launcher brand icon or Bottles's generic
program icon is not per-game fallback artwork unless the user chose it for a
single-game shortcut. Do not fetch remote artwork during a local scan; Heroic's
`art_square` URL, Bottles's SteamGridDB lookup and Epic's `VaultThumbnailUrl`
are not local files.

**Wine and prefix paths.** Read the path the selected launcher uses:
Heroic's per-game `GamesConfig` `winePrefix`; Lutris's game YAML `game.prefix`;
Faugus's `prefix`; the Bottles bottle path plus Windows program path;
Minigalaxy's `<install>/prefix`; Epic's user-selected prefix combined with the
manifest `InstallLocation`; Legendary's config. A prefix can contain many
games, so it is installation metadata, not identity. Resolve `~` and normalize
drive paths only as far as the format requires, and do not scan prefix trees.

## Launcher details

### Heroic

Heroic is an Electron application whose config folder is
`app.getPath('appData')/heroic` ([paths](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/constants/paths.ts)).
That makes the native root `~/.config/heroic` and the Flatpak root
`~/.var/app/com.heroicgameslauncher.hgl/config/heroic`.

**Installed games.** The relevant Epic file is
`legendaryConfig/legendary/installed.json`, keyed by `app_name`
([constants](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/storeManagers/legendary/constants.ts)).
Legendary's `InstalledGame` includes `title`, `install_path`, `executable`,
`platform`, `version`, `launch_parameters`, `is_dlc`, and installation metadata
([model](https://github.com/legendary-gl/legendary/blob/170964e75affc0c04be467ec2b12879376738ef5/legendary/models/game.py)).
An installed DLC is not a standalone title; Heroic's own shortcut code skips
DLCs.

GOG uses `gog_store/installed.json`, an object with an `installed` array and
camel-case `appName` fields
([store](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/storeManagers/gog/electronStores.ts)).
The installed record is the authority for installation. `store_cache/gog_library.json`
supplies titles for those records; library entries with `is_installed: false`
are owned, not installed. Sideloaded titles use `sideload_apps/library.json`
and a local `app_name`
([path](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/storeManagers/sideload/constants.ts)).
Heroic's runner set in this snapshot is wider than Epic/GOG; it includes
sideload, Nile/Amazon, Zoom, itch.io, Steam and Humble Bundle
([runner type](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/common/types.ts)).

**Identity.** Use `(runner, app_name)` and scope by Heroic installation.
For GOG, `app_name` is the numeric product ID; for Epic it is the store app
name. A game can be installed in both Heroic and another launcher; do not merge
the two installations on title.

**Wine.** Per-game overrides are in `GamesConfig/<app_name>.json`; Heroic's
default prefix root is `~/Games/Heroic/Prefixes`. The default and shared prefix
names are in the path constants above. A prefix is a path, not a game identity.

**Icons.** `getIcon` first prefers the default icon folder
`icons/<app_name>.jpg`. For GOG it prefers an in-install
`goggame-<appName>.ico`, then `support/icon.png`, and only falls back to a
downloaded `icons/<appName>.png`
([source](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/shortcuts/utils.ts)).
The `art_square` URL is not local artwork. Avoid repeating the fetch.

**Launch.** Exported shortcuts use
`Exec=xdg-open heroic://launch?appName=<appName>&runner=<runner>`, and
Heroic's shortcut writer skips DLCs
([source](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/shortcuts/shortcuts/shortcuts.ts)).
The protocol request is handled by a running Electron instance; a second
launch can hand off and terminate. Internally, `callRunner` resolves its
promise on the child's `close` event and emits status to the renderer
([source](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/launcher.ts)).
That is an internal IPC/event mechanism. It is not an API, and for Epic the
child is Legendary, whose CLI launches the game with `Popen` and does not wait
([CLI](https://github.com/legendary-gl/legendary/blob/170964e75affc0c04be467ec2b12879376738ef5/legendary/cli.py)).
Heroic's GOG runner code comments that its `launch` command
[exits with the game's own status](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed/src/backend/storeManagers/gog/library.ts),
which is still a runner implementation detail rather than a contract.

**Flatpak.** App ID `com.heroicgameslauncher.hgl`. The [manifest](https://github.com/flathub/com.heroicgameslauncher.hgl/blob/2111857f6f1396eb3a9349a2747eb9b5c9449e9a/com.heroicgameslauncher.hgl.yml)
grants specific host paths (`~/Games/Heroic`, Steam/Lutris data, removable
media) and `--persist=.`, not a blanket home grant. It can read/write exported
shortcuts in the home applications directory. Devoted data lives below the
Flatpak config root; the host paths remain host paths.

### Lutris

Lutris uses the XDG config/data directories. `CONFIG_DIR` is
`~/.config/lutris` only if that directory exists; otherwise it falls back to
the data directory. The default database is `<data>/lutris/pga.db`, but a
`pga_path` setting in `lutris.conf` can override it
([settings](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/settings.py)).
The `games` table schema, including `installed`, `runner`, `executable`,
`directory`, `configpath`, `service` and `service_id`, is in
[schema.py](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/database/schema.py).

**Installed games.** Lutris's own `Game` object considers a row installed only
when the database flag is set **and** it has a config ID
([game.py](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/game.py)).
The per-game config is `<CONFIG_DIR>/games/<configpath>.yml`; for example it
holds `game.prefix`, `game.exe` and runner settings
([config](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/config.py)).
`configpath` is generated as `<slug>-<unix-time>`. A missing/corrupt YAML is
therefore a real launch failure even if a row still says `installed=1`.
`--list-games --installed` is a launcher CLI query, not a passive file reader:
handling it initializes Lutris, runs migrations and launches the GTK app's
checks
([application](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/gui/application.py)).
A read-only scanner should prefer the DB plus config files, with user
consent and schema/workarounds checked against the current release.

**Identity.** The numeric local game row ID is stable within a Lutris
installation. Slugs are names and are not unique; `service`/`service_id` can
describe an underlying store. Use the row ID plus the installation scope.

**Icons.** Game shortcuts use `Icon=lutris_<slug>`. The generated file is placed
in the data icon directory (`icons/hicolor/128x128/apps`). The slug is an icon
lookup hint, not a unique game ID.

**Launch and exit.** Exported shortcuts contain
`Exec=env LUTRIS_SKIP_INIT=1 <lutris> lutris:rungameid/<id>`
([source](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/util/xdgshortcuts.py)).
The Flatpak manifest uses `flatpak run net.lutris.Lutris` in the shortcut.
Start/stop notifications (`GAME_STARTED`, `GAME_STOPPED`) are in-process
notification sources. During a run Lutris writes the game name to
`<cache>/lutris/now-playing.txt` and deletes it on the stop path
([source](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/game.py)).
That file has no ID, is overwritten by another game and can survive a crash.
The wrapper's return-code file is keyed by a per-launch UUID and passed in a
private environment variable, and the subreaper wrapper exists to understand
the game process tree
([source](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/monitored_command.py)).
Neither is a supported external interface. Lutris does provide
`--output-script` to generate a standalone launch script
([source](https://github.com/lutris/lutris/blob/017ac727a8c1b3e3522a1927855659f414206205/lutris/util/standalone_scripts.py)),
but that is for a user-requested direct launch, not observation of launches
started in the GUI.

**Flatpak.** App ID `net.lutris.Lutris`; the [manifest](https://github.com/flathub/net.lutris.Lutris/blob/7ee6a2f7769161b5cf2f87cb4365b6cc96f30f5e/net.lutris.Lutris.yml)
grants `--filesystem=home`, network and all devices. Menu shortcuts are written
to the host `~/.local/share/applications` path even when Lutris itself is
Flatpak. Data/config XDG roots are below
`~/.var/app/net.lutris.Lutris/{data,config}/lutris`.

### Faugus

Faugus's app ID is **`io.github.Faugus.faugus-launcher`**, with a capital `F`
([path manager](https://github.com/Faugus/faugus-launcher/blob/a2e74d249825311329a1f0a802ab9a1de7f35ebf/faugus/path_manager.py)).
Any exact `.var/app/<id>` lookup must use that case.

**Installed games.** The UI list is `games.json` below `XDG_DATA_HOME/faugus-launcher`.
Its fields include `gameid`, `title`, `path`, `prefix`, `runner`, `icon`,
`epic_app`, `gog_app` and `bnet_app`
([field list](https://github.com/Faugus/faugus-launcher/blob/a2e74d249825311329a1f0a802ab9a1de7f35ebf/faugus/utils.py)).
New local IDs are generated from the title with `format_title` and de-duplicated
by `unique_gameid`; editing the display title does not regenerate the ID
([source](https://github.com/Faugus/faugus-launcher/blob/a2e74d249825311329a1f0a802ab9a1de7f35ebf/faugus/launcher.py)).
This is a user-selected library rather than a scan of every installed game.
Faugus also reads its own bundled Legendary, gogdl and Battle.net installations
under `config/faugus-launcher/{legendary,gog,battlenet}`; store-linked game
fields refer to those IDs. Store clients such as `ea-app` are handled as game
entries by special-case code
([source](https://github.com/Faugus/faugus-launcher/blob/a2e74d249825311329a1f0a802ab9a1de7f35ebf/faugus/runner.py)),
so "everything in games.json is a game" is false.

**Identity, icons and prefixes.** `gameid` is the local identity. Store IDs
are useful links but are not unique across installations. `prefix` is the
Wine prefix path. Generated shortcuts use `game.icon` or
`icons/<gameid>.png`, with the Faugus artwork as a fallback.

**Launch.** Generated shortcuts run
`faugus-launcher --game <gameid>`, or inside Flatpak
`flatpak run --command=/app/bin/faugus-launcher io.github.Faugus.faugus-launcher --game <gameid>`
([builder](https://github.com/Faugus/faugus-launcher/blob/a2e74d249825311329a1f0a802ab9a1de7f35ebf/faugus/utils.py)).
The runner record `faugus-launcher --game` process is the one that marks the
game running. `running-games.json` under `XDG_STATE_HOME/faugus-launcher` maps
`gameid` to the runner PID; the runner removes itself on its normal exit
([runner](https://github.com/Faugus/faugus-launcher/blob/a2e74d249825311329a1f0a802ab9a1de7f35ebf/faugus/runner.py)).
This is the most directly usable private runtime clue among the surveyed
launchers, but it remains an internal file: PIDs can be stale/reused, the
process is the runner rather than necessarily the game, and no protocol
guarantees the file's schema. The launcher may be configured to close after
starting a game while the runner and game continue. It is not a session API.

**Flatpak.** The [manifest](https://github.com/flathub/io.github.Faugus.faugus-launcher/blob/f857829cb791824669814e00ba8b27de8c8188fe/io.github.Faugus.faugus-launcher.yml)
grants `--filesystem=home`, removable media and devices. Data and state use
the sandbox XDG paths; app-menu shortcuts are written to the host applications
directory through `HOST_XDG_DATA_HOME`. The icon paths stored in shortcuts may
therefore point inside the host-visible `~/.var/app/.../data` tree.

### Bottles

Bottles uses `XDG_DATA_HOME/bottles` as its base, with `bottles/<Name>` for
bottles, `library.yml` for the user library and `process_metrics.sqlite` for
session metrics
([paths](https://github.com/bottlesdevs/Bottles/blob/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4/bottles/backend/globals.py)).

**Installed programs and games.** `bottle.yml` contains the prefix path and
`External_Programs`. `get_programs` also scans Start Menu/Desktop `.lnk` files
and, depending on settings, store integrations. It filters several installer,
uninstaller, setup, report and crash patterns from `.lnk` discovery, but
arbitrary manually added programs remain. Auto-discovered programs receive a
random UUID on each scan; only stored program IDs are potentially stable
([program scan](https://github.com/bottlesdevs/Bottles/blob/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4/bottles/backend/utils/manager.py)).
`library.yml` is the user's explicit subset. Its entries are keyed by a random
UUID and normally hold `id`, `name`, `bottle` and optional icon/thumbnail
fields; the UUID is not the stable program ID
([library](https://github.com/bottlesdevs/Bottles/blob/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4/bottles/backend/managers/library.py)).
For a game, use the bottle plus stored program ID, and treat the library entry
as the user-selected name/icon overlay. Bottles has no built-in game/general
program distinction; a program list is not a game inventory.

**Icons.** A library entry's icon is preferred when it is a valid file, otherwise
Bottles may use a bottle `icons/<program>.png` or a generic
`com.usebottles.bottles-program` theme icon. Generic artwork must not be shown
as game art.

**Launch and exit.** Generated shortcuts run
`bottles-cli run -p <program> -b <bottle> -- <file>` (and use
`flatpak run --command=bottles-cli ...` for host-created entries)
([source](https://github.com/bottlesdevs/Bottles/blob/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4/bottles/backend/utils/manager.py)).
Start/stop signals are in-process. The SQLite session table stores `status`
(`running`, `success`, `crash`, `forced`, `unknown`), timestamps and per-program
playtime. Running sessions are recovered as `forced` at startup after a crash
([playtime](https://github.com/bottlesdevs/Bottles/blob/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4/bottles/backend/managers/playtime.py)).
This database can corroborate a manual investigation, but its timestamps are
not an external promise and its view of "running" can lag or survive a crash.
The Wine execution path also has bridge/direct modes with different waiting
behaviour
([executor](https://github.com/bottlesdevs/Bottles/blob/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4/bottles/backend/wine/executor.py)).

**Shortcuts and Flatpak.** Bottles uses the dynamic-launcher portal when
available, then falls back to hand-written desktop files in its user
applications directory (which may be inaccessible inside the Flatpak sandbox).
Portal-created game shortcuts need not exist as files on the host, so a
filesystem-only scanner can miss them. The Flatpak ID is
`com.usebottles.bottles`; the [manifest](https://github.com/flathub/com.usebottles.bottles/blob/7d04e03cfad0431d466fd21346e35558b7ad4dec/com.usebottles.bottles.yml)
has no general host-home access, only its sandbox and the `umu` data/games
paths. Host paths selected through the file chooser need portal/access handling.

### Epic Games Store, Legendary and Wine prefixes

No official Epic Games Store Linux client or official Flatpak was found in
this research. The Linux routes found are third-party: Heroic, Lutris or
standalone Legendary. Official Epic installs can live in a Wine prefix; the
installed manifests are the
`*.item` files under
`drive_c/ProgramData/Epic/EpicGamesLauncher/Data/Manifests`. Legendary's EGL
model documents the fields: `AppName`, `DisplayName`, `InstallLocation`,
`LaunchExecutable`, `CatalogNamespace`, `CatalogItemId`, `MainGameAppName`,
`AppCategories`, `bIsApplication`, `bIsExecutable`, `bIsIncompleteInstall` and
others ([model](https://github.com/legendary-gl/legendary/blob/170964e75affc0c04be467ec2b12879376738ef5/legendary/models/egl.py)).
The manifest itself has no icon. The prefix is chosen by the launcher/user; it
is not recorded in the `.item` file in a way that tells a host tool which
prefix owns it. Do not crawl prefixes.

Legendary's own default config is `~/.config/legendary`; its `installed.json`
uses the `InstalledGame` fields above. `legendary launch <app_name>` launches
with `Popen` and returns ([CLI](https://github.com/legendary-gl/legendary/blob/170964e75affc0c04be467ec2b12879376738ef5/legendary/cli.py)).
There is no exit event. Distinct manifest fields can also describe DLC,
applications and incomplete installs; filters should be applied from the
record, not from display names.

### Minigalaxy

Minigalaxy has no per-game install database; it scans directories under
`config.install_dir` (default `~/GOG Games`). A directory is a game when it
contains `gameinfo` or a `goggame-<digits>.info` JSON file with a non-empty
`playTasks` list. The source reads the first five lines of `gameinfo`
(unused fields are version/version-dev/language) and the fifth line as numeric
GOG ID; the Windows path uses `info["name"]`, `info["gameId"]` and
`playTasks[0]["path"]`
([scan](https://github.com/sharkwouter/minigalaxy/blob/8145cca4389b4ebf1cccafc1d86eda47282c6818/minigalaxy/ui/library.py)).
`gameinfo` without a game ID becomes ID 0; don't invent one. Empty `playTasks`
is skipped. Icon candidates are `support/icon.png` in the install directory,
then cache `icons/<id>.png`; thumbnails are `thumbnail.jpg` or
`thumbnails/<id>.jpg`
([game](https://github.com/sharkwouter/minigalaxy/blob/8145cca4389b4ebf1cccafc1d86eda47282c6818/minigalaxy/game.py)).

**Launch and exit.** Minigalaxy has only `--version` and `--reset` CLI options;
there is no list/launch CLI
([main](https://github.com/sharkwouter/minigalaxy/blob/8145cca4389b4ebf1cccafc1d86eda47282c6818/minigalaxy/minigalaxy.py)).
A launch starts a `Popen` with stdout/stderr pipes, waits up to three seconds
to detect immediate failure, then optionally searches `ps -ef` for the install
directory name to decide whether a launcher stub spawned the final process
([launcher](https://github.com/sharkwouter/minigalaxy/blob/8145cca4389b4ebf1cccafc1d86eda47282c6818/minigalaxy/launcher.py)).
The pipe-draining thread waits, but there is no exit notification or stable
session API. The path heuristic is not suitable as a general detector.

The optional generated game shortcut contains `Name`, `Exec`, `Path`, an
absolute `Icon` path and `Categories=Game`; it has no GOG ID
([installer](https://github.com/sharkwouter/minigalaxy/blob/8145cca4389b4ebf1cccafc1d86eda47282c6818/minigalaxy/installer/core.py)).
`create_applications_file` is off by default and the file uses
`~/.local/share/applications`.

**Flatpak.** App ID `io.github.sharkwouter.Minigalaxy`. Config and cache live at
`~/.var/app/io.github.sharkwouter.Minigalaxy/config/minigalaxy` and
`.../cache/minigalaxy`; the [manifest](https://github.com/flathub/io.github.sharkwouter.Minigalaxy/blob/5d00fac4d8efc0d6e5a64b93cddc867edcfa83be/io.github.sharkwouter.Minigalaxy.yaml)
grants only the `~/GOG Games` directory (plus `--persist=.`), so the default
game directory is host-visible while application settings are not in host
`~/.config/minigalaxy`.

### Prism Launcher

Prism uses a writable data root derived from
`QStandardPaths::AppDataLocation`'s parent, so the native default is
`~/.local/share/PrismLauncher`, overridable with `-d` or
`PRISMLAUNCHER_DATA_DIR`; it then changes into that directory
([Application](https://github.com/PrismLauncher/PrismLauncher/blob/4ecd732a012a914871bb7ef59c49fdb2f705ddb4/launcher/Application.cpp)).
Instances live in its `InstanceDir` (default `instances`), with additional
roots from `AdditionalInstanceDirs`; duplicate directory IDs across roots are
skipped
([InstanceList](https://github.com/PrismLauncher/PrismLauncher/blob/4ecd732a012a914871bb7ef59c49fdb2f705ddb4/launcher/InstanceList.cpp)).

**Installed instances and identity.** A directory is considered if it has an
`instance.cfg`, and it loads only if `InstanceType` is empty or `OneSix`.
`instance.cfg` stores `name`, `iconKey` and a persisted `uuid`; BaseInstance
generates the UUID if absent and `getInstanceById` accepts either the directory
ID or the UUID
([BaseInstance](https://github.com/PrismLauncher/PrismLauncher/blob/4ecd732a012a914871bb7ef59c49fdb2f705ddb4/launcher/BaseInstance.cpp)).
The UUID survives display-name and instance-directory renames. Use UUID with
data-root scope; the directory name is a fallback. Java/javaw processes are
not instance identity.

**Icons.** `iconKey` is resolved against the configured icon list; the default
icon folder is `icons` below data root, with file-based icons named by their
key ([IconList](https://github.com/PrismLauncher/PrismLauncher/blob/4ecd732a012a914871bb7ef59c49fdb2f705ddb4/launcher/icons/IconList.cpp)).
On Linux a generated application shortcut passes the instance UUID to
`--launch` and points at an icon file written to `instanceRoot/icon.png`
([ShortcutUtils](https://github.com/PrismLauncher/PrismLauncher/blob/4ecd732a012a914871bb7ef59c49fdb2f705ddb4/launcher/minecraft/ShortcutUtils.cpp),
[shortcut writer](https://github.com/PrismLauncher/PrismLauncher/blob/4ecd732a012a914871bb7ef59c49fdb2f705ddb4/launcher/FileSystem.cpp)).

**Launch and exit.** `prismlauncher --launch <id-or-uuid>` is sent to an
already-running local peer as an `activate`, `launch` or `import` message
([source](https://github.com/PrismLauncher/PrismLauncher/blob/4ecd732a012a914871bb7ef59c49fdb2f705ddb4/launcher/Application.cpp)).
The messages do not include exit events. Minecraft runs as a separate Java
process; a Prism shortcut launch can exit after handing off.

**Flatpak.** App ID `org.prismlauncher.PrismLauncher`.
XDG data becomes `~/.var/app/org.prismlauncher.PrismLauncher/data/PrismLauncher`.
The [manifest](https://github.com/flathub/org.prismlauncher.PrismLauncher/blob/dc9aa5beccc701cd63ca186c901f3905f267f87f/org.prismlauncher.PrismLauncher.yml)
has no home filesystem grant (only read-only download and `~/.ftba` access), so
native and Flatpak instance sets are separate unless access is explicitly
granted or the instance data is imported inside the sandbox.

## Emulator details

Emulators are not per-game installers. A "game" is usually content in a
user-selected directory or playlist, and an emulator process can outlive an
individual title. The following are the strongest local records found.

- **RetroArch.** `.lpl` playlists are JSON with an `items` array, each entry
  having `path`, `label`, optional core fields and metadata. The current tree
  reads playlists below `~/.config/retroarch/playlists` and the Flatpak config
  root, accepts a list or a map with `items`/`entries`, and skips remote URLs
  ([scanner](../../atk_control/game_library.py)). A playlist may contain a
  removed ROM, so resolve the ROM path and user intent before showing it as
  playable. The current tree hashes playlist path + ROM path into its opaque
  ID; use those values rather than the label as identity. RetroArch is a
  long-running frontend; it has no per-content exit signal exposed to external
  processes. The Flatpak ID is `org.libretro.RetroArch`; the [manifest](https://github.com/flathub/org.libretro.RetroArch/blob/2dda51c3e699c5f0851c236923f4803798edb20c/org.libretro.RetroArch.json)
  has host filesystem and device access. Native config is
  `~/.config/retroarch`, Flatpak config is
  `~/.var/app/org.libretro.RetroArch/config/retroarch`.
- **RPCS3.** `games.yml` is a YAML map of title ID to game path, written under
  RPCS3's configuration directory
  ([games_config](https://github.com/RPCS3/rpcs3/blob/291ceaf049480e54ccd23936c05811ef90934062/rpcs3/Emu/games_config.cpp)).
  It does not store titles, artwork or exit state; titles come from the game's
  PARAM.SFO. Native default is `~/.config/rpcs3`, Flatpak
  `~/.var/app/net.rpcs3.RPCS3/config/rpcs3`. The emulator has GUI and
  `--headless`/`--no-gui` modes, including a CLI boot target
  ([main](https://github.com/RPCS3/rpcs3/blob/291ceaf049480e54ccd23936c05811ef90934062/rpcs3/rpcs3.cpp)),
  but no public per-content lifecycle event. RPCS3's Flatpak grants home
  read-only.
- **PCSX2 and DuckStation.** Both keep a binary game-list cache with a
  signature/version and a played-time file, and scan configured directories
  ([PCSX2](https://github.com/PCSX2/pcsx2/blob/1e12b027cf4e6656acd598cdb5705b99f1daa140/pcsx2/GameList.cpp),
  [DuckStation](https://github.com/stenzek/duckstation/blob/15ba54abfc4047de59b94e3835f6b9728305505f/src/core/game_list.cpp)).
  The caches are not stable interchange formats. PCSX2's cover lookup tries
  serial+CRC, serial, title and English title filenames; those are artwork
  hints, not a session identity. Their game lists are rescans, not a clean
  installed-games contract, and neither exposes an exit event.
- **Dolphin.** It scans configured paths and has a user-folder cache. The CLI
  supports loading a file with `-e/--exec`, including `--batch` without the UI
  ([README](https://github.com/dolphin-emu/dolphin/blob/ff4754bc25541bc47513dd09823c6aee5bc133ac/Readme.md)).
  There is no durable per-title library record suitable for an external
  importer. Its Flatpak ID is `org.DolphinEmu.dolphin-emu`, with host read-only
  access.
- **PPSSPP.** Its recent-files list is a convenience list, not a complete
  installed library. It has GUI/direct content launch and no per-content exit
  service. Flatpak ID `org.ppsspp.PPSSPP`.
- **xemu.** It uses a configured games directory and direct disc-image launch;
  no per-game library database or exit API was found. Flatpak ID `app.xemu.xemu`.
- The aggregate frontends (ES-DE, RetroDECK, EmuDeck and similar) add another
  inventory layer with their own formats and shortcuts. Treat them as
  frontends whose exported shortcuts and chosen system/game identity need
  separate validation; they do not make an emulator process identify a title.
  No frontend was executed for this note.

The Flatpak manifests for the common emulators differ substantially in host
access:

| Emulator | Flatpak ID | Host filesystem grant |
|---|---|---|
| RetroArch | `org.libretro.RetroArch` | `host` (plus device/udev access) |
| Dolphin | `org.DolphinEmu.dolphin-emu` | `host:ro` |
| PCSX2 | `net.pcsx2.PCSX2` | `host:ro` |
| RPCS3 | `net.rpcs3.RPCS3` | `home:ro` plus `/media` and `/run/media` |
| DuckStation | `org.duckstation.DuckStation` | none (use portal/file selection) |
| PPSSPP | `org.ppsspp.PPSSPP` | `host:ro` |
| xemu | `app.xemu.xemu` | `host:ro` |

Their native and Flatpak XDG directories have the same relative layout, with
the Flatpak copy below `~/.var/app/<id>/`. The verified concrete examples are
RetroArch's `playlists` directory and RPCS3's `games.yml`; for the others,
read the emulator's own settings so a selected ROM directory or configured
data root is not missed. A filesystem grant is not an inventory: DuckStation
with no host grant and RetroArch with a host grant can both have an empty
game list.

## Where the game ends: why the private files are not enough

- **Heroic, Lutris, Bottles, Prism and Minigalaxy** keep start/stop as
  in-process state. Their logs, window titles and process trees are not public
  contracts.
- **Faugus's `running-games.json`** is the clearest ID-to-process file, but the
  value is the runner PID, not a guarantee that the game itself is alive. A
  runner can crash, PID values can be reused, the file can be stale, and a
  Flatpak host/ATK-Flatpak view may not share a PID namespace. It would be a
  candidate for a user-consented experiment, not an automatic switch source.
- **Lutris's `now-playing.txt` and wrapper return file** show why "a file was
  present" is too weak: one is a single overwritten title without an ID, and
  the other is keyed by a private per-launch UUID. Crash paths and concurrent
  games can leave both misleading.
- **Bottles's session database** recovers open sessions as `forced` on the next
  start. A reader between the crash and recovery sees stale `running` rows.
- **Emulators** can stay open after content is closed. A process name, a game
  window title, or an emulator process lifetime cannot identify which title is
  being played, or whether one is being played at all.
- **A launcher process exiting is not game exit.** Single-instance applications
  forward a launch and exit; desktop shortcuts dispatch to the primary
  instance; Flatpak portals may launch through another service; a game can
  spawn its own launcher or anti-cheat helper.

Consequently, the existing detection design's manual-first rule still applies.
Any future automatic use of one of these sources needs explicit opt-in,
end-to-end tests of start and stop, cancellation/recovery for stale state, and
a fallback when the source is unavailable. Do not expand the source list merely
because a file is readable.

## Launcher application entries versus game shortcuts

The surveyed launcher and emulator packages ship desktop entries with
`Categories=Game` (emulators add `Emulator`) and no `NoDisplay`, so a generic
"Game category" reader can confuse the application with a game. Representative
entries:

| Application entry | Categories |
|---|---|
| `com.heroicgameslauncher.hgl.desktop` | `Game;` |
| `net.lutris.Lutris.desktop` | `Game;PackageManager;` |
| `io.github.Faugus.faugus-launcher.desktop` | `Game;` |
| `com.usebottles.bottles.desktop` | `Utility;Game;Graphics;3DGraphics;Emulator;GNOME;GTK;` |
| `io.github.sharkwouter.Minigalaxy.desktop` | `Game;` |
| `org.prismlauncher.PrismLauncher.desktop` | `Game;ActionGame;AdventureGame;Simulation;` |
| `com.libretro.RetroArch.desktop` (native upstream entry) | `Game;Emulator;` |
| `org.libretro.RetroArch.desktop` | `Game;Emulator;` |

The current scanner excludes most of these entries through its
`_LAUNCHER_DESKTOP_IDS` set or the `Emulator` category. The set lists
`io.github.minigalaxy`, not the actual
`io.github.sharkwouter.Minigalaxy`, so the Minigalaxy application entry passes
through
([current code](../../atk_control/game_library.py)). A read-only run of
`scan_desktop_directories()` over the fixture application-entry subset returned
only that Minigalaxy entry; the emulator entries were excluded by their
`Emulator` category. Over all fixture desktop entries, the four game shortcuts
were returned too, as expected. Adding the real Minigalaxy ID (and fixture
coverage for launcher IDs) is a follow-up code/test change, not part of this
research branch.

Game-exported shortcuts are a better cross-launcher surface, but they are
handles, not a complete inventory: a Heroic shortcut embeds
`appName`/`runner`, a Lutris shortcut embeds the numeric game ID, a Faugus
shortcut embeds `gameid`, and a Prism shortcut embeds the instance UUID. Bottles
shortcuts are usually portal entries and need not be files; Minigalaxy game
shortcuts contain an install path but no GOG ID. A shortcut's `Exec` is a
launch request; do not execute it while scanning, and do not treat its process
lifetime as a game session.

## Flatpak path and visibility notes

Flatpak points sandboxed XDG variables at writable locations below
`~/.var/app/$APPID/` while exposing the host values as `HOST_XDG_*`
([flatpak-run](https://docs.flatpak.org/en/latest/flatpak-command-reference.html)).
A host-side ATK Control can read the sandbox's config/data files because they
are ordinary host files, but an ATK Control Flatpak cannot read them without
its own filesystem access. The current tree returns an unavailable library scan
inside Flatpak for this reason. Do not infer that a host-side scan is also
available to the Flatpak build.

The launcher data roots are:

| Launcher | Native XDG roots | Flatpak root | Host access granted by manifest |
|---|---|---|---|
| Heroic | config `~/.config/heroic` (store dirs and `GamesConfig` below it) | `~/.var/app/com.heroicgameslauncher.hgl/config/heroic` | Specific Steam/Lutris/game directories, `~/Games/Heroic`, media and devices; not all home |
| Lutris | data `~/.local/share/lutris`; config `~/.config/lutris` if present, else data | `~/.var/app/net.lutris.Lutris/{data,config}/lutris` | `home`, `~/Games`, media, devices |
| Faugus | data `~/.local/share/faugus-launcher`, config `~/.config/faugus-launcher`, state `~/.local/state/faugus-launcher` | `~/.var/app/io.github.Faugus.faugus-launcher/{data,config}/faugus-launcher` and `.../.local/state/faugus-launcher` | `home`, media, devices |
| Bottles | data `~/.local/share/bottles` (bottles, `library.yml`, session DB) | `~/.var/app/com.usebottles.bottles/data/bottles` | Only own data plus `umu` paths; games/prefixes inside sandbox unless portaled |
| Minigalaxy | config `~/.config/minigalaxy`, cache `~/.cache/minigalaxy`; games in `~/GOG Games` | config `~/.var/app/io.github.sharkwouter.Minigalaxy/config/minigalaxy`, cache `.../cache/minigalaxy`; games still host `~/GOG Games` | `~/GOG Games`; `--persist=.` |
| Prism | data `~/.local/share/PrismLauncher` (includes config, instances, icons) | `~/.var/app/org.prismlauncher.PrismLauncher/data/PrismLauncher` | No home grant; selected read-only paths only |
| Epic official | None on Linux; Wine prefixes are user-selected | None on Linux | Not applicable |

The current host scanner's desktop reader also checks Flatpak export
directories, but a launcher's own data does not become host-visible merely
because its app is sandboxed. For every launcher, look for exported game
shortcuts in the home applications directory and in Flatpak's exports; treat a
portal-created shortcut (Bottles) differently from a plain file.

## Open questions and recommended next steps

1. Fix and test the Minigalaxy desktop-ID guard in a code-change branch. Add a
   fixture case with the real application ID and the emulator-category cases.
2. Decide whether any launcher metadata will be imported in this release. Keep
   the current manual linking path available; if a reader is added, bound it to
   the known files above, the current user's own XDG roots, a read-only open,
   and explicit user action. Do not add network/library-fetch paths, browse Wine
   prefixes, or execute `.desktop` `Exec` values.
3. Before relying on a per-game presence flag, test launch failure, moved
   directories, removed game files, corrupt configs, DLC and store clients.
4. Verify the exact roots and file formats on clean native and Flatpak installs
   of each launcher. In particular:
   - Heroic's per-game `GamesConfig` version and exact default prefix location.
   - Lutris's `CONFIG_DIR` fallback and `pga_path` override under Flatpak.
   - Faugus's `HOST_HOME` use in a Flatpak launch and runner-state updates when
     the launcher was closed after handoff.
   - Bottles's dynamic-launcher portal behavior and program-ID stability for
     non-external programs.
   - MiniGalaxy's install directory when customized and the shortcut file's
     host visibility under Flatpak.
   - Prism's `AdditionalInstanceDirs` and custom icon directory handling.
5. If Faugus's `running-games.json` is evaluated later, specify liveness,
   ownership, freshness and runner-vs-game checks before it can propose a
   switch. Treat it as an experiment, never as a default trigger.
6. End-to-end launch/exit tests on real titles require an explicit, privileged
   test plan. They were not part of this work.

## Reproducible checks and fixtures

The fixture corpus is under [`tests/fixtures/launchers`](../../tests/fixtures/launchers/).
It contains synthetic data only, with a fictional `/home/synthetic` user and no
real game, account or device data. `cases.json` records the expected match and
false-positive sets for each format; all fixture files are small extracts, not
complete launcher configurations.

```sh
# Validate the fixture manifest and its references (no launcher is run)
python3 tests/fixtures/launchers/check.py
```

The current-tree desktop-entry observation can be repeated without touching
user data by copying the fixture application entries into a temporary
directory and calling the checked-in `scan_desktop_directories()` reader. The
exact command is recorded in the fixture README. It requires only Python and
the project environment, does not execute any `Exec` value, and does not read
a real home.

The public source snapshots used for this note are listed below. The fixture
README describes the layout, cases, roots and reproducible checks.

### Source snapshots

| Project | Revision | Relevant files |
|---|---|---|
| Heroic | [4bdc9e8b70965ec25d7d82751ae40c76d5d155ed](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/tree/4bdc9e8b70965ec25d7d82751ae40c76d5d155ed) | `src/backend/constants/paths.ts`, `src/backend/storeManagers/{legendary,gog,sideload}/`, `src/backend/shortcuts/`, `src/backend/launcher.ts`, `src/backend/game_config.ts` |
| Lutris | [017ac727a8c1b3e3522a1927855659f414206205](https://github.com/lutris/lutris/tree/017ac727a8c1b3e3522a1927855659f414206205) | `lutris/settings.py`, `lutris/database/schema.py`, `lutris/config.py`, `lutris/game.py`, `lutris/util/xdgshortcuts.py`, `lutris/gui/application.py` |
| Faugus | [a2e74d249825311329a1f0a802ab9a1de7f35ebf](https://github.com/Faugus/faugus-launcher/tree/a2e74d249825311329a1f0a802ab9a1de7f35ebf) | `faugus/path_manager.py`, `faugus/utils.py`, `faugus/launcher.py`, `faugus/runner.py` |
| Bottles | [fa1f6e0223f724ba0e41204edcb5757a3a59dbe4](https://github.com/bottlesdevs/Bottles/tree/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4) | `bottles/backend/globals.py`, `bottles/backend/utils/manager.py`, `bottles/backend/managers/{library,playtime}.py`, `bottles/backend/wine/executor.py` |
| Minigalaxy | [8145cca4389b4ebf1cccafc1d86eda47282c6818](https://github.com/sharkwouter/minigalaxy/tree/8145cca4389b4ebf1cccafc1d86eda47282c6818) | `minigalaxy/{paths,game,launcher}.py`, `minigalaxy/ui/library.py`, `minigalaxy/installer/core.py` |
| Prism Launcher | [4ecd732a012a914871bb7ef59c49fdb2f705ddb4](https://github.com/PrismLauncher/PrismLauncher/tree/4ecd732a012a914871bb7ef59c49fdb2f705ddb4) | `launcher/Application.cpp`, `launcher/BaseInstance.cpp`, `launcher/InstanceList.cpp`, `launcher/minecraft/ShortcutUtils.cpp`, `launcher/FileSystem.cpp`, `launcher/icons/IconList.cpp` |
| Legendary | [170964e75affc0c04be467ec2b12879376738ef5](https://github.com/legendary-gl/legendary/tree/170964e75affc0c04be467ec2b12879376738ef5) | `legendary/models/{game,egl}.py`, `legendary/cli.py` |
| RetroArch | [c5f1756bc97cf06f609107440091a35c3bff10e6](https://github.com/libretro/RetroArch/tree/c5f1756bc97cf06f609107440091a35c3bff10e6) | Desktop entry; playlist read path verified in the current tree's scanner |
| Dolphin | [ff4754bc25541bc47513dd09823c6aee5bc133ac](https://github.com/dolphin-emu/dolphin/tree/ff4754bc25541bc47513dd09823c6aee5bc133ac) | `Readme.md` command line/user folder documentation |
| PCSX2 | [1e12b027cf4e6656acd598cdb5705b99f1daa140](https://github.com/PCSX2/pcsx2/tree/1e12b027cf4e6656acd598cdb5705b99f1daa140) | `pcsx2/GameList.cpp` |
| RPCS3 | [291ceaf049480e54ccd23936c05811ef90934062](https://github.com/RPCS3/rpcs3/tree/291ceaf049480e54ccd23936c05811ef90934062) | `rpcs3/Emu/games_config.cpp`, `rpcs3/rpcs3.cpp`, `Utilities/File.cpp` |
| DuckStation | [15ba54abfc4047de59b94e3835f6b9728305505f](https://github.com/stenzek/duckstation/tree/15ba54abfc4047de59b94e3835f6b9728305505f) | `src/core/game_list.cpp` |
| PPSSPP | [f98ce2a4b31335f301f8eef00516f6167f96ff59](https://github.com/hrydgard/ppsspp/tree/f98ce2a4b31335f301f8eef00516f6167f96ff59) | `Core/Util/RecentFiles.cpp` |
| xemu | [fdffc507c77e8bb41431798aef0e628ce23bfa1f](https://github.com/xemu-project/xemu/tree/fdffc507c77e8bb41431798aef0e628ce23bfa1f) | `ui/xemu.desktop`, configured games-directory behavior |

### Flatpak manifests

| App ID | Manifest revision |
|---|---|
| `com.heroicgameslauncher.hgl` | [`2111857f`](https://github.com/flathub/com.heroicgameslauncher.hgl/blob/2111857f6f1396eb3a9349a2747eb9b5c9449e9a/com.heroicgameslauncher.hgl.yml) |
| `net.lutris.Lutris` | [`7ee6a2f7`](https://github.com/flathub/net.lutris.Lutris/blob/7ee6a2f7769161b5cf2f87cb4365b6cc96f30f5e/net.lutris.Lutris.yml) |
| `io.github.Faugus.faugus-launcher` | [`f857829c`](https://github.com/flathub/io.github.Faugus.faugus-launcher/blob/f857829cb791824669814e00ba8b27de8c8188fe/io.github.Faugus.faugus-launcher.yml) |
| `com.usebottles.bottles` | [`7d04e03c`](https://github.com/flathub/com.usebottles.bottles/blob/7d04e03cfad0431d466fd21346e35558b7ad4dec/com.usebottles.bottles.yml) |
| `io.github.sharkwouter.Minigalaxy` | [`5d00fac4`](https://github.com/flathub/io.github.sharkwouter.Minigalaxy/blob/5d00fac4d8efc0d6e5a64b93cddc867edcfa83be/io.github.sharkwouter.Minigalaxy.yaml) |
| `org.prismlauncher.PrismLauncher` | [`dc9aa5be`](https://github.com/flathub/org.prismlauncher.PrismLauncher/blob/dc9aa5beccc701cd63ca186c901f3905f267f87f/org.prismlauncher.PrismLauncher.yml) |
| `org.libretro.RetroArch` | [`2dda51c3`](https://github.com/flathub/org.libretro.RetroArch/blob/2dda51c3e699c5f0851c236923f4803798edb20c/org.libretro.RetroArch.json) |
| `org.DolphinEmu.dolphin-emu` | [`2937bf02`](https://github.com/flathub/org.DolphinEmu.dolphin-emu/blob/2937bf02ab05bc73e3de8046945d9eefdf53c54c/org.DolphinEmu.dolphin-emu.yml) |
| `net.pcsx2.PCSX2` | [`179e3cb2`](https://github.com/flathub/net.pcsx2.PCSX2/blob/179e3cb2cc96f2434c0450ad3b0017bda6872a57/net.pcsx2.PCSX2.yml) |
| `net.rpcs3.RPCS3` | [`bff30358`](https://github.com/flathub/net.rpcs3.RPCS3/blob/bff3035847086721c337365f486af4b15509a8a1/net.rpcs3.RPCS3.yaml) |
| `org.duckstation.DuckStation` | [`699d259e`](https://github.com/flathub/org.duckstation.DuckStation/blob/699d259eb8d4d6a15bb3cbd6db1895119613b2ae/org.duckstation.DuckStation.yml) |
| `org.ppsspp.PPSSPP` | [`6d5ea250`](https://github.com/flathub/org.ppsspp.PPSSPP/blob/6d5ea250b2411289fba78d269978a7c28d3f3f44/org.ppsspp.PPSSPP.yml) |
| `app.xemu.xemu` | [`b88359d0`](https://github.com/flathub/app.xemu.xemu/blob/b88359d0e41b146eb3e3a3047c619769b9e38dfe/app.xemu.xemu.yml) |
