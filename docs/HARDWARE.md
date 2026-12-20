# Supported hardware

**[Search the supported-device list](devices.csv)** · [Features](#features) · [Limitations](#limitations)

On GitHub, type part of the model name in the search box above the table. Try `MAD R`, `R1` or `X1`. You can also search by sensor or support level.

### Which version do I have?

If a name appears more than once, open **Device → Hardware** and compare the sensor and **CID / MID** with the list. These two numbers identify a variant within a protocol. For example, the R1 Pro has both verified and experimental variants.

If the numbers also match multiple entries, save a support report and check **Configuration protocol** in the local file. You can do this without sharing the report. A shared receiver alone cannot identify the paired mouse.

**Verified** means an owner tested the variant. **Experimental** allows changes with limited testing. **Read-only** blocks changes.

The list covers 231 named identities. **Read-only (HUB identity)** means the app can match a reported identity and display catalog information on a supported connection. These 175 variants have no approved settings profile. The remaining 23 generic “Mouse” entries in the [vendor inventory](audit/catalog.md) have no reliable model name. Compx HUB names come from FF04 filters, while this app's V1 connection is the FF02 report-8 collection; a name is not proof that the FF02 interface is present. [How feature access works](CAPABILITIES.md)

## Verified

| Device | Link |
| --- | --- |
| **ATK MAD R+** | 8K dongle |
| **VXE R1 Pro (2,8)** | 1K, 4K |
| **ATK A9 Ultimate** | USB `373b:11b6`, 8K dongle `373b:11d9` |
| **ATK A9 Ultra Max 2.0 Tri-Mode** | 8K NANO receiver `373b:11fe` |
| **VXE R1 NK (NearLink, 2,67)** | 1K receiver `373b:10c9`, cable `373b:10c7` |
| **VXE R1 SE+ (HyperCore 26K, 2,22)** | 1K receiver `373b:133f`, cable `373b:12dc` |
| **ATK A9 Plus 3.0** | USB `373b:1337`, 1K receiver `373b:1216` |

## Experimental

| Device | Link | Notes |
| --- | --- | --- |
| **ATK Dragonfly A9 Pro Max 2.0** | USB `373b:1264`, 8K dongle `373b:11dc` | Owner-tested; no rotation or stage count; no Bluetooth configuration |
| **VXE R1 NK (NearLink, 2,8)** | 1K receiver `373b:1216`, cable `373b:124c` | Wired/1K only; no lighting or performance mode |
| **VXE R1 SE+ (2,31, 2,32)** | 1K receiver | 2,31 polling and DPI confirmed; 2,32 report only; other controls untested |
| **ATK F1 V3 Ultimate+** | 8K dongle | PAW3955; DPI writable; 8 kHz link |
| **ATK A9 NB Ultra** | 8K dongle | PAW3950Ultra; DPI 400–3200; no performance mode |
| VXE R1 Pro (2,7 and 2,125) | varies | Other variants of the R1 Pro remain experimental |
| MAD R, MAD R MAJOR, MAD R MAJOR+, VXE R1, R1 Pro Max, ATK X1 Pro Max, ATK A9 Plus NearLink, VXE R1 Ultra | varies | Same firmware family as a verified model; variant untested |

## Read-only

| Hardware | Notes |
| --- | --- |
| **VXE Dragonfly R2** | Identity only; settings blocked until a raw report arrives |
| [Additional ATK/VXE variants](devices.csv) | Model and sensor from the ATK HUB catalogue (selected F1, X1, Z1, U2, A9, VXE R1 SE/R1S+, V3 and X3); writes blocked until a report and a test |
| Other ATK/VXE mice | Identity only; discovery report available |

Receiver ceilings: 1K = 1000 Hz, VXE 4K = 4000 Hz, MAD 8K = 8000 Hz. Polling is capped at the link ceiling; run `atkctl caps` or open the Device page for values.

Missing a model or found a broken setting? Send a [device support report](DEVICE_REPORTS.md).

## Features

- **DPI and polling.** X/Y DPI stages where the HUB sensor rule permits independent axes (SE, 3311 and 3315 sensors stay linked), the active stage, and a report rate within the receiver and sensor limits.
- **Sensor controls.** Lift-off distance, debounce, sleep timer, Motion Sync, ripple control, straight-line correction and rotation where supported.
- **Sensor modes.** Basic, Competitive and Competitive MAX where the firmware allows them; Competitive MAX 13K can be read but not selected.
- **Buttons.** Remap the five main buttons plus the optional bottom button, or restore defaults.
- **Lighting and profiles.** DPI indicator with off, steady and breathing modes and four onboard profile banks where supported; Bitmouse devices write to the active profile directly.
- **Tray and CLI.** Seven tray icon styles, live battery, charging, quick DPI/profile changes and receiver switching; `atkctl` covers every supported setting without GTK.
- **Preferences.** Tray icon gallery, start at login, start minimized, low-battery notifications and threshold, and battery/full refresh intervals.
- **Native and safe.** GTK4/libadwaita, with the main window kept out of the way until it is needed; writes are verified by read-back and unknown models stay read-only.

## Limitations

- Support is model-specific; a family name does not mean every variant has been verified on hardware. Polling is capped by the receiver and model; see the tables above.
- Experimental models are writable but not verified control-by-control. The `0xFF05` path has no rotation control and no way to add or remove stages; Bluetooth exposes no configuration interface.
- Lift-off codes are vendor levels, not millimetres: codes 1-3 map to 1 mm / 2 mm / 0.7 mm, and any other code is shown as `Lift-off: level N (unmapped)` rather than a guessed distance.
- The ATK A9 Ultimate (`0xFF02`) and ATK A9 Plus 3.0 (`0xFF05`) both report code `6`, which is outside that map.
- Firmware flashing is not implemented. Use [ATK HUB](https://hub.atk.pro) for firmware updates.
- Macro recording, keyboard-shortcut assignment, config import/export, receiver pairing and factory reset are not implemented. Existing assignments are preserved and shown as unsupported.


## Experimental readings

Open **Device** to see available experimental readings. Wheel guard is the delay used to prevent unintended scrolling. Some Compx mice also expose DPI toggle and left or right fast trigger. Off is a valid reading. A missing row means the app could not establish a value.

For locally profiled Bitmouse devices, `atkctl caps --probe` can query advertised features. It does not change settings. Normal startup skips this request. See the [feature rules and hardware checks](CAPABILITIES.md#read-only-research) and [vendor inventory](audit/catalog.md).
