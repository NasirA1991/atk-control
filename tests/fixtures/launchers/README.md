# Synthetic launcher fixtures

This directory is a small, synthetic corpus for the launcher and emulator
research in [docs/research/launchers.md](../../../docs/research/launchers.md).
It contains no real game library, account, device, executable, ROM or other
user data. Game titles and IDs are synthetic; public launcher and application
names are used only to make the launcher-versus-game false positives realistic.
Every in-fixture absolute path uses the fictional home `/home/synthetic`.

- `home/` is the fixture home. It mirrors a native XDG layout and corresponds
  to `/home/synthetic` in the metadata. `cases.json` maps the equivalent
  Flatpak roots; fixture data is not duplicated under `.var/app`.
- `cases.json` is the machine-readable oracle. It lists input files, expected
  installed-game matches and expected non-game/false-positive entries.
- Icons are valid solid-colour placeholder images. Game executables, ROMs and
  `PARAM.SFO` files are empty placeholder files. Nothing here is executable
  code and no launcher should be run against it.
- The files are small extracts of internal formats, not complete launcher
  configurations. Formats can change without notice; see the research note.

The repository's `.gitignore` ignores `.cache/`. The four synthetic
`.cache/minigalaxy` and `.cache/lutris` fixture files are intentionally
force-added; use `git add -f` if they ever need to be staged again.

## What the cases cover

| Case | Format | Matches | False positives |
|---|---|---:|---:|
| `heroic-epic-installed` | Legendary `installed.json` + Heroic `GamesConfig` | 1 | 2 |
| `heroic-gog-installed` | Heroic `gog_store/installed.json` + library cache | 1 | 1 |
| `lutris-installed-rows` | Lutris SQLite `pga.db` + game YAML | 1 | 3 |
| `faugus-library` | `games.json` | 1 | 1 |
| `bottles-library` | `library.yml` + `bottle.yml` | 1 | 1 |
| `minigalaxy-installed-directories` | install-directory scan + gameinfo/goggame info | 2 | 2 |
| `prism-instances` | `instance.cfg` + `mmc-pack.json` | 1 | 1 |
| `epic-egl-installed` | Epic `.item` manifests in a Wine prefix | 1 | 3 |
| `legendary-installed` | Standalone Legendary `installed.json` | 1 | 1 |
| `retroarch-playlists` | `.lpl` playlist | 2 | 2 |
| `rpcs3-games-yml` | `games.yml` | 2 | 2 |
| `desktop-launcher-application-entries` | desktop entries | 0 | 14 |
| `desktop-exported-game-shortcuts` | desktop entries | 4 | 0 |

There are also two `runtime_hints` (Faugus `running-games.json` and Lutris
`now-playing.txt`). They are deliberately separate from expected matches:
both are private, non-authoritative state and must not trigger a switch on
their own.

Expected match fields use provider/provider ID plus a scope. `install_path`,
`wine_prefix`, `executable`, icons and the evidence files are included where
the format provides them. A false-positive entry records a reason and the
file that demonstrates it. The icon handling follows the precedence documented
in the research note; for example, Heroic's GOG support icon beats its cache
icon.

The RetroArch case records hashed IDs derived from the virtual
`/home/synthetic` paths. Recompute those hashes if a harness stages the
fixture home somewhere else.

## Native and Flatpak roots

`home/` contains the native layout. The top-level `roots` object in
`cases.json` records the equivalent paths for the Flatpak application,
including the Sandbox XDG locations and host-visible locations. In particular:

| Data | Native | Flatpak |
|---|---|---|
| Heroic config | `~/.config/heroic` | `~/.var/app/com.heroicgameslauncher.hgl/config/heroic` |
| Lutris data/config | `~/.local/share/lutris`, `~/.config/lutris` | `~/.var/app/net.lutris.Lutris/data/lutris`, `.../config/lutris` |
| Faugus data/state | `~/.local/share/faugus-launcher`, `~/.local/state/faugus-launcher` | `~/.var/app/io.github.Faugus.faugus-launcher/data/faugus-launcher`, `.../.local/state/faugus-launcher` |
| Bottles data | `~/.local/share/bottles` | `~/.var/app/com.usebottles.bottles/data/bottles` |
| Minigalaxy config/cache | `~/.config/minigalaxy`, `~/.cache/minigalaxy` | `~/.var/app/io.github.sharkwouter.Minigalaxy/config/minigalaxy`, `.../cache/minigalaxy` |
| Prism data | `~/.local/share/PrismLauncher` | `~/.var/app/org.prismlauncher.PrismLauncher/data/PrismLauncher` |
| RPCS3 config | `~/.config/rpcs3` | `~/.var/app/net.rpcs3.RPCS3/config/rpcs3` |

The Minigalaxy game directory `~/GOG Games` and the user-selected Epic Wine
prefix are host paths in both environments. See the research note for the
manifest filesystem grants and their limits.

## Checks

Validate the fixture contract:

```sh
python3 tests/fixtures/launchers/check.py
```

The current tree's desktop reader has a known launcher-ID gap. To reproduce it
without reading the real XDG directories, copy only the launcher application
entries from the fixture home into a temporary directory and call the checked-in
reader directly:

```python
import json, shutil, tempfile
from pathlib import Path
from atk_control.game_library import scan_desktop_directories

fixture = Path("tests/fixtures/launchers")
cases = json.loads((fixture / "cases.json").read_text(encoding="utf-8"))
case = next(
    item
    for item in cases["cases"]
    if item["id"] == "desktop-launcher-application-entries"
)
with tempfile.TemporaryDirectory() as temporary:
    target = Path(temporary)
    for entry in case["expected_false_positives"]:
        source = fixture / "home" / entry["evidence"][0]
        shutil.copy2(source, target / source.name)
    games, warnings = scan_desktop_directories([target])
    print([(game.title, game.provider_id) for game in games])
    print(warnings)
```

At the time of this research the application-entry run prints only the
Minigalaxy application entry, with no warnings. That is the expected current
failure: Heroic, Lutris, Faugus, Bottles, Prism, native RetroArch and the
Flatpak emulator application IDs are filtered, but the launcher-ID guard
contains `io.github.minigalaxy` instead of
`io.github.sharkwouter.Minigalaxy`. Running the same reader over all fixture
desktop entries additionally returns the four game shortcuts; the current
generic reader labels them with provider `desktop` and does not extract their
Heroic, Lutris, Faugus or Prism identifiers.

The fixture `check.py` does not execute any `Exec` value, launch a game or
inspect outside this directory.
