# Launcher discovery, manual entries and game icons

[Game profiles](README.md) · [Detection](detection.md) · [Research tools](lab.md)

## Keep three questions separate

1. **Is a game installed?** Use explicit launcher inventory or a user selection.
2. **Which image represents it?** Resolve local artwork using that exact entry.
3. **Is this game running?** Require independent, current session evidence.

Finding a cache entry answers neither the first nor the third question.
Profiles refer to opaque local game IDs. Store provider, provider-specific ID,
an installation discriminator when necessary, display name and optional icon
reference. One game has one target per enrolled mouse. Several games can share
the target. Maintain separate links for the same title in different stores,
prefixes, ROM systems or Minecraft instances. Suggest duplicates for review,
never merge by title. An aggregator shortcut may alias the underlying game.
Avoid storing command lines, account tokens, raw logs or full library exports.

## Coverage priorities

The [Flathub popular collection](https://flathub.org/api/v2/collection/popular?page=1&per_page=100)
sampled during review included Steam, Prism Launcher, Bottles, Heroic, Faugus,
Lutris, RetroArch, PCSX2 and xemu in the first 100 entries. Additional pages
included [Modrinth](https://flathub.org/apps/com.modrinth.ModrinthApp),
[PolyMC](https://flathub.org/apps/org.polymc.PolyMC),
[XMCL](https://flathub.org/apps/app.xmcl.voxelum),
[XIVLauncher](https://flathub.org/apps/dev.goats.xivlauncher) and
[Bolt](https://flathub.org/apps/com.adamcake.Bolt). This is a changing sample
of Flatpak listings, not Linux-wide market share.

Start with a shared desktop shortcut reader, Steam metadata and manual entries.
Add a few small file readers only where shortcuts leave a demonstrated gap.
Everything below is a lookup plan. The [study code](icons.py) demonstrates
selected path candidates, desktop metadata and bounded Steam JPEG decoding.
It is not an installed launcher scanner.

### PC games

| Source | Stable lookup candidate | Offline icon strategy |
|---|---|---|
| Desktop shortcuts and native Linux games | Desktop file ID scoped to installation, or manual record | Read localized Name and [Icon](https://specifications.freedesktop.org/desktop-entry-spec/latest/recognized-keys.html). Use the GTK theme for icon names. Treat absolute paths as untrusted. Never execute Exec, TryExec, actions or URLs. |
| Steam, native and Proton | AppID from installed appmanifest files under known Steam libraries. Filter tools and DLC, offer user confirmation where uncertain. Non-Steam shortcuts need their own IDs. | Try the matching steam_icon_ID theme icon, then client appcache/librarycache/ID. This host had 980 flat 32×32 JPEGs with 40-hex stems. Accept one unambiguous matching image. No dependency on the Windows EXE, Proton version or game install drive. [Faugus also reads this cache](https://github.com/Faugus/faugus-launcher/blob/f61b8a815b6c524ace51b42871bb576875fcf7ac/faugus/steam_setup.py#L295). |
| [Faugus](https://github.com/Faugus/faugus-launcher/blob/f61b8a815b6c524ace51b42871bb576875fcf7ac/faugus/path_manager.py#L168-L185) | Game ID in the launcher's data folder faugus-launcher/games.json | Prefer generated shortcut, then icons/ID.png. Legacy ICO and icons-nolauncher can fall back. |
| [Lutris](https://github.com/lutris/lutris/blob/master/lutris/util/xdgshortcuts.py) | Installation and local game ID, slug as icon hint | Theme key lutris_SLUG. [Launcher settings](https://github.com/lutris/lutris/blob/master/lutris/settings.py) use the data root's icons/hicolor/128x128/apps directory. Never assume a slug uniquely identifies an install. |
| [Heroic](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/main/src/backend/shortcuts/utils.ts) | Store/runner plus appName, including Epic, GOG and Amazon | [App icon folder](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher/blob/main/src/backend/constants/paths.ts) and appName.png or .jpg. GOG may have support/icon.png. Do not repeat Heroic's network fetch. |
| Epic Games Launcher in Wine or [Legendary](https://github.com/legendary-gl/legendary/blob/master/legendary/lfs/egl.py) | User-selected prefix plus AppName from installed .item manifests in ProgramData/Epic/EpicGamesLauncher/Data/Manifests. Distinguish native Legendary installs. | Prefer exported shortcut or verified local artwork. A manifest is not an image. Never crawl prefixes, use the store logo for every game or guess by display name. |
| [Bottles](https://github.com/bottlesdevs/Bottles/blob/fa1f6e0223f724ba0e41204edcb5757a3a59dbe4/bottles/backend/utils/manager.py#L379) | Bottle plus exported program, not just the bottle | Prefer the per-program shortcut through the desktop or portal. Its icon can be extracted, custom or generic. Use initials when generic. |
| [Minigalaxy](https://github.com/sharkwouter/minigalaxy/blob/8145cca4389b4ebf1cccafc1d86eda47282c6818/minigalaxy/game.py#L48-L76) | GOG ID and install | Prefer support/icon.png, then [cache](https://github.com/sharkwouter/minigalaxy/blob/8145cca4389b4ebf1cccafc1d86eda47282c6818/minigalaxy/paths.py) minigalaxy/icons/ID.png, installed thumbnail.jpg or thumbnails/ID.jpg. |
| [itch.io](https://github.com/itchio/butler/blob/master/docs/launcher-integration.md), [Cartridges](https://github.com/kra-mo/cartridges), [umu](https://github.com/Open-Wine-Components/umu-launcher), PortProton, GameHub | Prefer existing exported game shortcuts or underlying store ID | Do not introduce an account, butler daemon or aggregator database dependency. A runtime executable identifies no particular game. |
| Battle.net, EA app, Ubisoft Connect, GOG Galaxy, Rockstar under Wine | Program shortcut or manual title per prefix | No blanket Wine drive scan, executable resource extraction or launcher process matching. |
| Prism, MultiMC, PolyMC, Modrinth, XMCL | Distinct instance per root, never java or javaw | Prism has [iconKey](https://github.com/PrismLauncher/PrismLauncher/blob/develop/launcher/BaseInstance.cpp) and a configurable [icon directory](https://github.com/PrismLauncher/PrismLauncher/blob/develop/launcher/icons/IconList.cpp). Other clients can have different layouts. Prefer exported shortcuts or owner-selected images until validated. |
| XIVLauncher, Bolt and other dedicated launchers | Manual game or desktop entry | An app icon may be suitable for a one-game shortcut. A launcher lifetime alone is insufficient for automatic switching. |

### Emulators

Use a system and a user-chosen game identity. A single emulator can switch
titles in-process. Offer **All games in this emulator** only when the user
chooses that scope. Do not read ROM contents or hash entire libraries.

| Frontend | Local artwork candidate |
|---|---|
| [RetroArch](https://docs.libretro.com/guides/roms-playlists-thumbnails/) | Match the selected playlist and normalized label under its configured thumbnails root. Try Named_Boxarts, Named_Titles, then Named_Snaps. Respect region and filename conventions. |
| [Dolphin](https://github.com/dolphin-emu/dolphin/blob/master/Source/Core/UICommon/GameFile.cpp) | Existing GameTDB ID PNG in the configured cover cache or exact title.cover.png. Ignore ambiguous shared cover.png. |
| [PCSX2](https://github.com/PCSX2/pcsx2/blob/master/pcsx2/GameList.cpp) | Exact verified serial with CRC, serial or game-specific cover filename under configured Covers. Do not compute CRCs by scanning discs. |
| ES-DE, RetroDECK, EmuDeck, RPCS3, DuckStation, PPSSPP, xemu and others | Respect exported shortcuts and verified frontend-specific media references where available. Otherwise let the user choose a ROM and optional image manually. These are fallback routes, not validated dedicated parsers. |

## Implementation contract

- In **Link games**, show linked titles first. Search display name and source.
  Keep **Add game manually** visible even when there are no results. Accept
  a name alone, optional file via the native chooser, optional custom PNG/JPEG,
  and the current profile. The user can start it from the window or tray.
  When detection fails offer **Use this profile now** or **Try detection again**.
  Never store a free-form shell command or modify launcher options.
- Make discovery opt-in and on demand. Query only known readable metadata
  roots, never all of home. Under Flatpak use approved portal-selected files
  or narrow user-chosen sources. Host and sandbox XDG roots differ. Persist
  document references where supported. Revoked access must preserve the link.
- Resolve artwork in this order: user override, per-game desktop icon,
  verified launcher thumbnail, stable initials. Use a small source subtitle
  to disambiguate copies. Keep every icon at 32 logical pixels with scale-aware
  loading, fit covers inside a square and keep the accessible full name.
- Initially render initials. Resolve visible rows asynchronously via existing
  GTK/Gio facilities, two workers maximum, cancel stale requests and bound
  the memory cache by bytes. Key by provider, stable ID, revision and scale.
  No work during tray idle. Invalidate when the source changes or disappears.
- Treat all files as untrusted. Restrict approved roots and every component,
  reject traversal, special files, unapproved symlinks and remote URIs. Limit
  encoded and decoded sizes and use a constrained thumbnail decoder. The lab
  reader handles a narrow JPEG case only. Do not enable arbitrary image parsing,
  download artwork, inspect credentials or include user libraries in diagnostics.
- Manual linking records user intent. Only a validated session signal can
  automate activation. The same fallback covers new stores without an ATK update.
