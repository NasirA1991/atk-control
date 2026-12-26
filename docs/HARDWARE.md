# Is my mouse supported?

**[Search the device list](devices.csv)** · [Installation](INSTALLATION.md) · [Request support](DEVICE_REPORTS.md)

On GitHub, type part of your model name in the filter above the table. Try `MAD R`, `R1` or `X1`. The list includes every variant in the app's model tables. You can also filter by sensor or support level.

| Support | What you can do |
| --- | --- |
| **Verified** | Change available settings. An owner tested this variant on the links documented below. Individual features can still have gaps. |
| **Experimental** | Change available settings. Hardware testing is incomplete, so record your starting values first. |
| **Read-only** | Inspect the information the device provides. Settings are locked. |

## Identify your variant

Check **Device → Hardware** for the sensor and the **CID / MID** pair. These are two numbers the mouse reports. A receiver can work with several mice, so its USB ID alone cannot identify yours.

For example, **R1 SE+** covers the verified HyperCore 26K version and two experimental PAW3395SE versions. **R1 S NK** also has several identities: only `2,9` (PAW3311) is verified, while the others are read-only. If you see more than one match, compare **Configuration protocol** and **CID/MID** in a [local report](DEVICE_REPORTS.md). There is no need to upload it.

The [vendor inventory](audit/catalog.md) includes 231 named identities and 23 generic entries. The app has 60 local profiles. The other 171 named entries are **Read-only (HUB identity)**. Compx HUB filters use FF04, while ATK Control requires the FF02 report-8 interface for V1. Matching a name cannot establish connectivity. See [how access is decided](CAPABILITIES.md).

## Verified

| Mouse | Tested connection | Details |
| --- | --- | --- |
| ATK MAD R+ | MAD 8K dongle and USB cable | ID 2,54. Rotation is writable over USB on firmware 3.00; the 8K-dongle test left that row unprogrammed. |
| ATK A9 Ultimate | USB cable and 8K receiver | ID 1,3. The tested cable reported 4,000 Hz. |
| ATK A9 Ultra Max 2.0 Tri-Mode | 8K NANO receiver | ID 1,37. No DPI lighting or 0 ms debounce. Cable operation remains unverified. |
| ATK A9 Plus 3.0 | USB cable and 1K receiver | ID 2,34. No rotation, lighting or performance mode. |
| VXE R1 Pro | 1K and 4K receivers | ID 2,8 on `0xFF02`. Other R1 Pro variants are experimental. |
| VXE R1 NK (NearLink) | USB cable and 1K receiver | ID 2,67. X and Y DPI must match in 0.10. Lighting and stage colours are available. The other R1 NK below differs. |
| VXE R1 S NK | USB cable and 1K receiver | ID 2,9 on `0xFF05`. PAW3311. No lighting, stage colours, rotation, performance mode, split-axis DPI or 0 ms debounce. Button reset and observed physical movement remain untested. |
| VXE R1 SE+ (HyperCore 26K) | USB cable and 1K receiver | ID 2,22. X and Y DPI must match in 0.10. The lowest available debounce is 1 ms. |

## Experimental

The [full list](devices.csv) includes the MAD R family, other R1 variants, X1 Pro Max and additional A9 models. Watch for these differences.

| Variant | What to expect |
| --- | --- |
| Dragonfly A9 Pro Max 2.0 | USB and 8K receiver. The sensor varies by ID. Stage count is fixed and rotation is unavailable. |
| R1 NK, ID 2,8 on `0xFF05` | USB and 1K receiver. No lighting, rotation or performance mode. |
| R1 SE+, IDs 2,31 and 2,32 | 1K receiver. Polling and DPI were tested on 2,31. The 2,32 entry is based on a report; owner-sequence feedback reported one intermittent sensor-mode save error, so it remains experimental pending a targeted retest. |
| F1 V3 Ultimate+ | 8K receiver. PAW3955 DPI support awaits owner verification of changes. |
| A9 NB Ultra | 8K receiver. No performance mode. |

## Read-only

The **ATK X1 SE NK** on `0xFF02` (ID 2,77) can now show settings when the system and DPI rows pass validation. The [owner report](https://github.com/NasirA1991/atk-control/issues/33) confirms firmware 1.26, battery and identity on `373b:10c9`. Settings still need owner confirmation. Other X1 SE variants use different identities.

The VXE R2 SE NK (also reported as Dragonfly R2) and other recognised variants can provide limited information. An unknown device may provide only battery data or a list of interfaces. [Send a device report](DEVICE_REPORTS.md) to help identify it.

## Features

| Page | What to look for |
| --- | --- |
| **Overview** | Battery, charging, active DPI, polling rate and profile |
| **DPI** | A stage is a saved sensitivity. Set X and Y together or separately, select the active stage and adjust stage colours where available. |
| **Performance** | Polling rate, Ultra Long Range Mode, debounce, sleep timer, Motion Sync, ripple control, straight-line correction, rotation and lift-off distance |
| **Buttons** | Standard clicks, back and forward, DPI actions and disabled buttons. Some mice have a sixth button underneath. |
| **Lighting** | Turn the DPI indicator off or choose steady or breathing effects. |
| **Device** | Select the active cable or receiver, inspect firmware, switch among up to four profiles or save a support report. |
| **Game Profiles** | Name the four profiles locally, add or scan games, assign a profile beside each game and preview last-observed settings. Optional temporary-profile and GameMode sessions use the writable profile control. On native installs, linked launches can also suggest or switch profiles when detection is enabled. See [Game Profiles](GAME_PROFILES.md). |
| **Preferences** | Choose a tray style, colour or monochrome appearance, startup behaviour, refresh intervals and low-battery alerts. |

The receiver sets an upper bound on polling. A 1K receiver tops out at 1,000 Hz, a 4K at 4,000 Hz and an 8K at 8,000 Hz. The mouse may impose a lower limit. Use [`atkctl caps`](CLI.md#read-only-commands) to check this connection.

## Mouse tools

Open **Device → Mouse tools** with your mouse connected. These tools never
change the mouse. See the [screenshots](SCREENSHOTS.md#mouse-tools).

### Save and compare

1. Open **Settings snapshot** and select **Save snapshot**. Wait for any
   pending edits to finish before opening the view.
2. Reopen it on the same profile to see **Saved** and **Current** side by side.
   Select **Show changes only** to hide matching rows. A dash means the
   reading was unavailable. The comparison stays fixed while open.
3. **Export saved copy** saves a readable text file. **Replace snapshot**
   requires confirmation. The file is a reference for manual changes.
   There is no automatic restore or undo.

The app keeps one copy per local mouse and profile under
`settings-snapshots/` in the configuration directory. Without a confirmed
mouse identity, identical models on the same connection type and USB product
can share a slot. The dialog warns when this happens. Game Profiles previews
never update these copies. Some settings may apply across profiles.

### Verify your mouse

Check which readings came through on the current connection. A check mark
means a reading was available. It does not promote the model to verified
support or test persistence. Save a [support report](DEVICE_REPORTS.md),
switch connections, then open the check again to collect a separate report.
Review each file before sharing it.

### Diagnostics

Choose a test and select **Start test**. Motion tests start after a three-second
countdown and run for five seconds. Stop the test or close the dialog to end
it early. Click and scroll tests end after 30 seconds.

- **Polling rate** measures the average rate of Linux motion frames during
  continuous movement. Pauses and event batching can lower the result.
  The configured USB rate and the delivered motion rate can differ.
- **Buttons and double clicks** counts presses over the test area and pairs
  on the same button within 250 ms. Intentional fast clicks also count.
- **Scroll wheel** counts desktop steps over the test area. Both pointer
  tests accept input from other pointing devices over that area.
- **DPI accuracy** estimates horizontal DPI from a single measured 10 cm
  stroke to the right. Start and end with the same point on the mouse.
- **Sensor angle** estimates vertical drift during a straight rightward
  stroke. Use equal X and Y DPI and repeat before adjusting rotation.
  The result includes any correction already active on the mouse.

Motion tests require read access to one matching Linux mouse input device.
The app does not change input permissions. If access is blocked or the match
is ambiguous, button and scroll tests still work.

### Change notifications

Under **Preferences → Notifications**, enable **DPI changes** or **Profile
changes** independently. Both default to off. Alerts follow the existing
refresh schedule, so brief changes between readings may be missed.
The profile alert can show a linked game's name in desktop notifications.

## Experimental readings

Open **Device** to see available experimental readings. Wheel guard is the delay used to prevent unintended scrolling. Some Compx mice also expose DPI toggle and left or right fast trigger. Off is a valid reading. A missing row means the app could not establish a value.

For locally profiled Bitmouse V2 devices, `atkctl caps --probe` can query advertised features. For eligible Compx V1 devices it reads Ultra Long Range Mode. Neither probe changes settings, and normal startup skips them. The Performance page reads the range value when you open it. See the [feature rules and hardware checks](CAPABILITIES.md#ultra-long-range-mode-fardistance) and [vendor inventory](audit/catalog.md).

## Limitations

- SE, 3311 and 3315 sensors keep X and Y linked. Bitmouse (FF05) has fixed stage count and no rotation control.
- Use USB or the paired receiver for configuration. Bluetooth configuration is unavailable.
- Sensor modes include Basic, Competitive and Competitive MAX where supported. Competitive MAX 13K is display-only.
- On Bitmouse V2, a lift-off reading such as **level 6 (unmapped)** has no confirmed distance. The app locks this setting to preserve the original value.
- Changing a custom button assignment or restoring defaults can erase a shortcut or macro. ATK Control cannot recreate it.
- Use [ATK HUB](https://hub.atk.pro/) for firmware updates and macros. ATK Control does not restore settings files, pair receivers or perform factory resets.
- Game Profiles names and links never enter the mouse. The page cannot prove per-field profile storage across banks, so it warns that some preview settings may be shared.
- **Automatic switching.** GameMode's shared signal is opt-in and can be set by any GameMode-enabled app; it does not identify a title. On native installs, linked Steam launches and exact native executable matches can switch profiles when detection is enabled. Wine, ROM, Steam-scope and shared-activity matches only suggest a profile. A source loss moves the session to review rather than restoring from stale evidence.
- A Flatpak cannot scan host launcher files or host icon directories; add games manually or use a native install.

[Model evidence and USB IDs](PROTOCOL.md#hardware-evidence) · [How support levels are assigned](TESTING.md#promotion-criteria) · [Back to all guides](README.md)
