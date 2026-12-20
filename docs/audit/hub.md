# ATK HUB Web feature review

Reviewed 2026-12-20 against ATK Control 0.9.22 and [ATK HUB Web](https://hub.atk.pro/) 3.2.37. [Look up a model, USB ID or feature flag](catalog.md). For confirmed hardware results use the [hardware guide](../HARDWARE.md).

> This audit describes the reviewed 0.9.22 baseline. See the [0.10.0 implementation and independent hardware checks](../CAPABILITIES.md) for expanded recognition, firmware gates and optional Bitmouse discovery.
> The [0.10.0 technical review](technical-review-0.10.md) records the latest HUB 3.2.37 recheck, the split-axis correction and the remaining release risks.

## Coverage

| Driver family | HUB identities | Local identities | Missing |
|---|---:|---:|---:|
| Compx | 167 | 49 | 118 |
| Bitmouse | 87 | 7 | 80 |
| Total | 254 | 56 | 198 |

An identity is the driver family plus CID and MID. The totals include variants and shared product names. Local coverage includes recognised devices with writes blocked. The catalog compares two static filter tables. It includes only rows with a CID/MID, so receiver, recovery and boot filters are omitted; runtime overrides and other driver families are also outside the comparison. Local display names can differ from HUB's labels; the table shows both.

**Use the descriptor first.** For example, 2,8 identifies an R1 Pro on Compx and an R1 NK on Bitmouse. Even within Compx, 3554:f58c covers multiple models. The inventory's Compx rows use FF04. ATK Control uses the FF02 report-8 collection for the corresponding V1 protocol. A matching USB ID or usage page alone cannot establish the packet format. Keep the unknown-device write guard.

## What the driver checks

The [shared UI module](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/useDevice-Bb8fueP-.js) combines device metadata, identity, firmware, sensor and fields returned by the controller. The [English labels](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/en-us-U1Wck6Xl.js) help interpret the controls. A translated label alone says nothing about availability. Explicit negatives matter, and some controller methods return success without doing anything on an unsupported sensor.

### Compx

Source — [Compx controller and model filters](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/filter-WLBxHWcC.js). The existing ten-byte V1 system read starts at address zero.

| Field | Driver evidence | ATK Control decision |
|---|---|---|
| Wheel anti-mistouch (`bhop`) | Byte 6 in 10 ms units, check byte 7. Zero means off. HUB uses CID 1 except MID 26, with separate firmware exceptions for 2,134 and 2,135 from 1.00. | 0.10 reads this field for every V1 identity that passes the HUB gate. It remains read-only; nonzero values still need owner confirmation. Require a valid pair. |
| DPI toggle and fast trigger | Byte 8 bit 7 is DPI toggle. Bits 0 and 1 describe left and right fast trigger. Byte 9 checks the entire value. | 0.10 reads both fields when the HUB model flags enable them. Read-only discovery, no setters. Never replace the whole field to change one option. |
| Sensor rotation | HUB checks the field and model policy. For CID 2 it also consults the firmware map. The bundled fallback for MAD R + 2,54 is 3.00. | Require model permission and a valid angle row. Check older firmware reports before setting minimum versions. Previewing a horizontal stroke before enabling a saved angle would help users calibrate. |
| Dynamic sensitivity | Shared UI admits PAW3955 MASTER and PAW3950 Ultra with configuration data. The Compx setter checks MASTER specifically. Settings and points begin at 0x1b30 and 0x1b34. | Start with 1,62. Exclude A9 MAG 2,134 and X1 MAG 2,135 despite MASTER sensors. Both explicitly disable this feature. |
| Virtual sensor position | The two layouts start at 0x1b48 and 0x1b50. The controller accepts MASTER or the second layout flag. | Establish axis order, sign, limits and enabled state from paired captures. Do not assume every Ultra has this capability. |
| Lighting and buttons | 1,3, 1,37, 1,62, 2,83 and 2,115 disable DPI RGB. 1,62 also disables the bottom button. The MAD 8K receiver 373b:1040 has noDongleRGB. | 0.10 honors the HUB exclusions except for reviewed LED paths (1,3; 1,62; 2,1). It also honors the 1,62 bottom-button exclusion. Direct owner reports still document lighting, stage colours and six button records for 1,62, so these flags need owner reconciliation rather than silent trust. Keep receiver lighting independent of stage colours. |
| X/Y DPI | The shared Compx sensor list includes PAW3395, 3395 Ultra, 3950, 3950DM, 3950 Ultra and 3955 MASTER. HUB's merge honors an explicit `XyDpi: false` before this derived value. | The 0.10 resolver applies this rule to V1 profiles and labels. It now keeps SE, 3311 and 3315 variants on one axis. Separate X/Y operation still has no owner confirmation on those sensors; equal-axis readback proves only that case. |

The two new readings require no additional query. Unsupported identities, short fields and failed checks yield unknown. A valid zero remains distinguishable from unknown. No new setters are included. The system blocks in [A9 Ultimate #11](https://github.com/NasirA1991/atk-control/issues/11) and [F1 V3 Ultimate+ #19](https://github.com/NasirA1991/atk-control/issues/19) decode as wheel guard off. The F1 also decodes as DPI toggle off. [R1 SE+ #29](https://github.com/NasirA1991/atk-control/issues/29) has the same last four bytes but neither field is enabled for that identity. The regression suite replays just these system blocks. Nonzero cases remain synthetic. A capture alone cannot confirm the physical effect.

### Bitmouse

Source — [Bitmouse controller and model filters](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/filter-Bb91Xg54.js). HUB reads feature support with command `0xb1` (parameter length 3, command length 1). Treat a failed request as unknown. For a successful reply, the first payload byte advertises the following capabilities.

| Mask | Meaning | Independent evidence needed |
|---|---|---|
| 0x01 | DPI toggle | Configuration byte 17, checked against the identity and model flags |
| 0x02 | Reverse scrolling | 0x27 read response, operation 0, enabled byte at offset 1 |
| 0x04 | Sensor offset V2 | Distinguish the old and new coordinate layouts |
| 0x08 | 13K mode | Sensor mode and firmware constraints. Independent of USB polling |
| 0x10 | Turn around | Separate 0xba configuration and button assignment |
| 0x20 | Glass mode | Exact sensor and response layout |
| 0x40 | LOD 26 | Vendor label only. Keep unknown lift-off levels unmapped |
| 0x80 | Frame sync | 0xbe state response. Keep distinct from Motion Sync |

Decode a synthetic reply offline with `python3 scripts/decode_hub_features.py "08 72 00 03 01 b1 01 82"`. It advertises reverse scrolling and frame sync. The script opens no device. The regular app sends no B1 query. An advertised feature may be disabled in the current profile.

- **Wheel guard** uses a separate firmware table. A9 Pro Max 2.0 2,1 and 2,27 and A9 Plus 3.0 2,34 have a 1.0.0 gate. Variant 2,14 is absent from that list. Command 0x22 returns an operation byte, status and little-endian 16-bit time. Verify units before reusing the V1 display.
- **Rotation** has a candidate two-byte memory read at 0x0a84 for enable and angle. R1 NK 2,8 and R1 SE+ 2,22 explicitly disable SensorAngle and XyDpi. Establish signed encoding and model support before enabling controls.
- **Dynamic sensitivity and offset** have minimum versions of 3.0.5 on ZERO+ 1,8 and 8,1, and 1.0.0 on A9 Mini 1,16. Other variants depend on the sensor or the offset V2 bit. These are candidates for discovery.

ATK Control follows the `noZeroKeyDebounce` flag for the A9 Pro Max 2.0 identities 2,1, 2,14 and 2,27 and for VXE R1 NK 2,8, so those debounce lists omit 0 ms. The other explicit exclusions above remain to be reconciled with owner evidence before existing controls change.

## Additional driver families

The shared module also registers these examples under vendor 373b. Collect a descriptor, report lengths, firmware, connection type and a read-only identity trace per family. Route each through a separate transport check before trying settings.

| Family | Examples | Usage page |
|---|---|---|
| Holtek | X1 10d8, U2 Pro 10ec, A9 Pro 112d | FF10 |
| Hechi | A9 Pro Max 1147, 1K dongle 1148 | FFA0 |
| Evision | X1 and F1 NearLink receiver filters 108c and 1179 | FFB2 |
| Waizowl | Duckbill Elite 1282 and receiver 1283 | FF02 |

## Implementation order

1. Collect nonzero examples and a 1,37 report and validate the wheel and toggle readbacks. Compare a valid off state with a missing row. Confirm the effect of switching profiles using existing captures.
2. Prioritise Bitmouse capability discovery and reverse scrolling. Replay successful, short, rejected and unsolicited replies offline. Compare A9 variants on cable and receiver. Keep unsupported firmware on its existing path.
3. Review model exclusions, including bottom buttons and split-axis DPI. For macros and keyboard shortcuts, first identify and preserve existing assignments. A restore action must disclose which custom mappings will be lost.
4. Before enabling any write, verify model, firmware and link, obtain permission, record the original setting and compare both profile banks after a reversible change and restoration. Retain firmware flashing and pairing in HUB.

## Reproduction

Download the two linked filter modules into a temporary directory using their original filenames. From the repository root run `PYTHONPATH=. python3 docs/audit/hub_catalog.py "$directory" > /tmp/hub-models.md` and compare with [the inventory](catalog.md). The extractor checks pinned file digests and reads declarations as text. It skips receiver-only filters and includes explicit boolean device flags and selected metadata. Missing flags are unknown. A new version needs a fresh review of the controller logic and parser before updating the digests.
