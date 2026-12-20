# Game profiles without launch options

Design study · ATK Control 0.10.0 · December 2026

**Name a profile once, configure it in the usual mouse pages, then link as many
games as you like.** Leave launcher settings alone. Manual control is available
in the window and tray even when no detector works.

[Launcher and icon guide](library.md) · [Session detection](detection.md) · [DeepSeek brief](handoff.md) · [Implementation plan](implementation.md) · [Experiments](lab.md)

## The workflow

Give **Game Profiles** its own sidebar entry between Device and Preferences.
Use a single **Beta** badge while launch detection and restoration are being
validated. Keep the page available for managing links when a mouse is offline.
Disable switching and explain why at the point of use.

1. In Device, name a supported onboard slot, for example **Competitive**. If
   editing requires a switch, ask first. Make the active name and slot visible
   throughout Buttons, DPI, Performance and Lighting. Those pages remain the
   only settings editor. Local names never imply support for writing a mouse label.
2. In **Game Profiles**, pick that profile. Review what will change.
   Where possible show the last verified snapshot and its age. Never switch
   through banks just to populate summaries.
3. Open **Linked games**, select several titles and save. Keep automatic
   switching off until a real launch and exit can be matched safely. Neither
   saving a link nor testing detection changes hardware.
4. Launch games normally. For an unproven match, offer **Use Competitive**
   once. Manual mode includes an explicit **End gaming** action. If automatic
   control is enabled and confirmed, return to the actual starting profile
   after the final game exits. Manual edits always win.

![Game profiles with desktop and gaming summaries](desktop.png)

### Name profiles even without game detection

![Device page with local names and a mock tray menu](device.png)

Open **Device → Onboard profiles**, change any name and select **Save names**.
Clear a field to restore its default. Renaming **Competitive** to **Arena**
keeps the same games linked to slot 2. No switch or mouse write is needed.
The preview shows the tray menu inline for comparison. Production should
use the existing tray submenu and retain the Device page’s switch controls.

### What belongs to a profile?

The summary shows two values for quick comparison. The target is the entire
onboard configuration supported by this mouse, firmware and connection.

![Profile review showing example sensor, button and lighting values](settings.png)

| Category | Candidate settings to verify per slot |
|---|---|
| DPI | Stage values, X/Y where supported, active stage, count and colours |
| Performance | Report rate, sensor mode, lift-off distance, debounce |
| Tracking | Motion Sync, ripple control, straight-line correction, rotation |
| Controls | Supported button assignments, preserving a working left click |
| Power and lighting | Sleep timeout and supported lighting settings |

The [write map](../../../atk_control/capabilities.py) identifies configurable
features. [Protocol evidence](../../PROTOCOL.md) does not establish independent
storage of every field on every bank. Show **Per profile**, **Shared across
profiles** or **Unverified**. For unknown scope, retain existing manual controls
but never promise switching that field. Hide unavailable features. Exclude
pairing, resets, device identity, firmware, battery, tray preferences and app
autostart. There is no bulk settings replay in the proposed first version.

### Same page, different mouse

The [preview](profile_view.py) passes simulated devices through the existing
capability resolver. Compare the MAD R + above with an A9 Plus 3.0 on a 1K
receiver below. The A9 example drops sensor and lighting rows and shows
1,000 Hz. The example values illustrate layout only. They do not establish
which settings have independent storage.

![A9 Plus 3.0 with fewer settings and a 1K receiver](a9.png)

## Find games quickly

![Searchable game list with launcher subtitles, icon fallbacks and manual addition](methods.png)

Search by game or launcher. Show linked titles first and keep each launcher
visible, especially when two stores have the same title. Changing a link
shows which game will move before saving. Use real local artwork when
available and stable coloured initials otherwise. Never use an icon as identity.

![Manual game entry with optional file picker](manual.png)

**Add game manually** works with just a name. Optionally choose a shortcut,
executable or ROM for context. Never execute a selected file. A missing or
ambiguous source keeps the mapping manual. In production include change icon,
rename, unlink and remove actions. Remove only ATK metadata, never game files.

## Session behavior

![Simulated gameplay with the previous profile retained](playing.png)

Offer a default gaming profile for existing global signals such as GameMode.
Only apply a title exception when the detector identifies the exact linked
game. Unknown or competing titles must not silently pick a profile. Alt+Tab
does not end a session. On lost device identity or uncertain restore, display
**Check your mouse**. Do not retry settings writes automatically.

## Try the GTK preview

From this branch's repository root:

```bash
python3 docs/design/game-profiles/preview.py --local-icons
python3 docs/design/game-profiles/preview.py --a9
```

Try the game count button, search, change links, add a manual title, review
settings and start/end a simulated session. The only optional local artwork
lookup is for five fixed Steam AppIDs. Without that flag the prototype uses
initials. Published captures (`--capture`) always use initials. Sample titles,
values and launcher assignments are illustrative. File selection only suggests
a name. Changes are in memory and disappear on exit. Only Device and Game Profiles are interactive. Names and tray
labels are simulated for one mouse at a time. No HID, actual launch monitoring or launcher edits occur.

This is an implementation proposal with separate research probes, not a shipped
feature. Cross-platform compatibility still needs real launches and hardware tests.
