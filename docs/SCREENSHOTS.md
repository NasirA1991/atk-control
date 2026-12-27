# Screenshots

These development screenshots use the GTK client with demo data and show the
checked-out version in the footer. The tray chooser shows one 32 px preview per
style at a 76% sample; the renderer tests cover the other battery states. The
feature readback example uses synthetic F1 V3 Ultimate+ values to show the
experimental rows. The main gallery can be refreshed with
`python3 scripts/generate_screenshots.py`; the Game Profiles dialogs with
`python3 scripts/generate_game_profile_dialogs.py`. Both use an isolated
configuration and DemoWorker.

| Overview | Experimental readings |
| --- | --- |
| ![Overview](screenshots/overview.png) | ![F1 V3 Ultimate+](screenshots/feature-readback.png) |
| **Device** | **Buttons** |
| <img src="screenshots/device.png" width="430" alt="Device page showing capabilities, profiles and report actions"> | <img src="screenshots/buttons.png" width="430" alt="Buttons page with button assignments"> |
| **Performance** | **DPI** |
| <img src="screenshots/performance.png" width="430" alt="Performance page with polling, wireless range and sensor options"> | <img src="screenshots/dpi.png" width="430" alt="DPI page with stages and resolution"> |
| **Preferences** | **Waiting for a mouse** |
| <img src="screenshots/preferences.png" width="430" alt="Preferences page with tray icon and appearance, startup, battery alerts, refresh controls and links"> | <img src="screenshots/no-mouse.png" width="430" alt="Connect your ATK/VXE mouse screen with retry, save support report and request support buttons"> |
| **Lighting** | **Tray styles** |
| <img src="screenshots/lighting.png" width="430" alt="Lighting page with DPI indicator controls"> | <img src="screenshots/tray-styles.png" width="430" alt="Fifteen tray styles including hex, bars, number, signature and capsule gauges"> |

<sub>Demo data; labels and controls vary by model and firmware. The tray item stays available while waiting for a mouse.</sub>

## Game Profiles (Beta)

[Open the Game Profiles walkthrough](GAME_PROFILES.md) for setup instructions, examples and limitations.

The local profile names, game library, linked target, launch options
and simulated Steam launch suggestion use demo data. No physical mouse is
opened by the screenshot generators. The detection card is a synthetic
observation view; it never writes the mouse.

| Game Profiles | Temporary profile |
| --- | --- |
| <img src="screenshots/game-profiles.png" width="430" alt="Game Profiles page with the When a linked game starts control, linked games and a simulated running Steam title"> | <img src="screenshots/game-temporary.png" width="430" alt="Gaming slot selector and Start gaming session"> |
| **Current session** | **Game library** |
| <img src="screenshots/game-active.png" width="430" alt="Current session with Keep Slot and End and restore"> | <img src="screenshots/game-library.png" width="430" alt="Game list with inline profile selectors for Steam, Heroic, RetroArch, Lutris and manual entries"> |
| **Default gaming profile** | **Filter by slot** |
| <img src="screenshots/game-options.png" width="430" alt="Profile options with defaults and per-game exceptions"> | <img src="screenshots/game-filter.png" width="430" alt="Games linked to Competitive"> |
| **Profile settings preview** | **Manual game entry** |
| <img src="screenshots/game-preview.png" width="430" alt="Profile preview showing last-seen settings and an optional name"> | <img src="screenshots/game-add.png" width="430" alt="Manual game entry dialog with name, game file and optional icon fields"> |
| **Previous session review** | **Recovery confirmation** |
| <img src="screenshots/game-recovery.png" width="430" alt="Previous gaming session card with Review previous session action"> | <img src="screenshots/game-recovery-review.png" width="430" alt="Recovery dialog showing the starting and session profiles, current profile and restore choice"> |
| **Shared activity hint** | |
| <img src="screenshots/game-hint.png" width="430" alt="Demo showing an optional Competitive profile suggestion from shared gaming activity"> | |

**Ultra Long Range Mode**

<img src="screenshots/ultra-long-range.png" width="640" alt="Performance page showing the Wireless card and Ultra Long Range Mode switch enabled">

The read-only hardware check and owner-approved write/readback test are in the
[implementation and hardware verification report](audit/ultra-long-range-hardware.md).

**Tray chooser**

<img src="screenshots/tray-chooser.png" width="520" alt="Tray icon chooser with a 32-pixel preview and checkmark for each of fifteen styles">
