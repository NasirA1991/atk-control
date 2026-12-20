# Game profiles for ATK Control

Design proposal · December 2026 · Based on 0.10.0 (`6389c71`)

**Give the user one gaming preset for their mouse.** Let them start it from
the tray or opt into following Feral GameMode. Restore what was active before
the session. Add named exceptions only when a user needs a different setting
for a particular game or application.

[Compare launchers and sandboxes](detection.md) · [Implementation and safety](implementation.md) · [Run the GTK preview](#try-the-preview)

## A first session

1. Leave the mouse on its everyday setting, for example Profile 1 at 1,000 Hz.
   Prepare Profile 2 on the mouse with the desired game settings. If the goal
   is only more reports per second, check its DPI, buttons and other values
   before switching. ATK Control cannot assume two profiles match.
2. In **Preferences → Game profiles**, select Profile 2. Try a simulation
   without changing the mouse. Select **Start gaming** from the tray for
   manual use. Optionally enable **Follow GameMode** after checking detection.
3. A participating game starts. ATK Control confirms the switch, shows
   **Playing · Profile 2** and leaves it alone while the user checks Discord.
4. After the last participating game closes, ATK Control checks that the
   same mouse still has the profile it selected, then returns to Profile 1.
   A manual profile change wins. A failed restore gets a visible warning.

No library import, game database or permanent service. The app must stay
running. A game that never requests GameMode needs launcher configuration
or a manual start. **Active GameMode can also come from non-game software.**

## How much automation?

| Choice | What the user sets up | Trade-off | Decision |
|---|---|---|---|
| Manual tray session | One target per mouse | Works even without GameMode, requires start and stop | Always available on eligible devices |
| Shared GameMode preset | Same target, one opt-in switch | No title matching. Some games need a launch option. GameMode has system-wide effects | First automatic option |
| Named application rule | One launcher prefix for each exception | Precise where the launcher can run it. More setup and failure cases | Later, only on request |
| Scan processes or track focus | Match executables, titles or launcher processes | Ambiguous under Proton, breaks across sandboxes, reacts to Alt+Tab | Omit |

The user should not have to configure 50 individual games to use one setting.
Conversely, a person who wants different DPI in a shooter and a strategy game
should be able to opt into two explicit rules without changing the default.
[See the proposed rule editor and launch examples](detection.md#individual-games-and-other-applications).

## The UI

Keep one **Game profiles** row in Preferences with an Off, Manual, Following
GameMode or Playing summary. Open a subpage with a Back button. Keep hardware
tuning on Performance. No new permanent sidebar entry, game artwork, parallel
profile editor or extra tray icon.

The following are captures of the [interactive GTK prototype](preview.py)
using synthetic data. They demonstrate two alternative actions, not a sequence
that changes both at once. The first shows an opted-in user. Real defaults
are off. The prototype renders only the subpage inside the existing window.

### On the desktop

![Desktop preview with a shared onboard gaming profile](desktop.png)

The top panel shows what is active and what will be restored. The expandable
setup guide keeps launcher details out of the ordinary path. When auto mode
is off, show the manual tray instructions. When the portal is unavailable,
keep manual control and explain the limitation. An inactive portal alone
does not establish that GameMode is installed.

### During a game

![Rate-only design showing 4,000 Hz and restoration to 1,000 Hz](playing.png)

Rate-only is a second-stage option. Show it only after verifying the hardware
path. The example uses 4,000 Hz on a capable link. Offer only rates from the
active receiver and mouse. Never automatically choose the maximum.

| Display state | Primary action |
|---|---|
| Off | Set up game profiles |
| Manual | Start gaming / End gaming |
| Following GameMode | Test detection, showing live inactive / active / unavailable |
| Playing | End early and pause until this session ends |
| Mouse changed or restore uncertain | Review current settings |
| No supported action | Explain why, without a working toggle |

Use text as well as colour. Keep keyboard focus visible, announce transitions
to assistive technology and show errors outside the tray too. A **Start test**
runs a simulation. A separate **Test detection** observes the real portal
without any writes. Never disguise a hardware operation as a preview.

## Battery and responsiveness

Use the everyday rate as the baseline. A person who prefers 500 Hz on the
desktop and 2,000 Hz in games should only have to configure those once.
The intended saving is time spent below an otherwise constant high rate.
Higher rates can increase power use and processing load. Neither battery
gains nor lower in-game latency were measured here. An inactive game left
running can keep the higher rate, so offer **End early**. Avoid changing
sensor mode, lighting or long-range mode behind the user's back.

## Try the preview

From this branch's repository root on a GTK desktop with the usual app dependencies:

```bash
python3 docs/design/game-profiles/preview.py
```

Change the target, try Start test and End test, and expand the launcher guide.
The sample has four profiles and a simulated 8K link. Only this page is
interactive. It runs with the gallery's temporary preferences and DemoWorker.
It does not listen to launchers, save rules or send HID commands.
To regenerate the PNGs on a desktop, add `--capture`.

Run the separate read-only GameMode check with this command.

```bash
python3 docs/design/game-profiles/observe.py
```

It prints state changes until Ctrl+C. Use `--once` for a snapshot. It does
not register the application with GameMode or launch any games.
