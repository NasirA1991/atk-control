# How ATK Control decides what a mouse can do

For the 0.10.0 feature branch. Start with [Find my mouse](devices.csv) or run `atkctl caps`. **Writable** means the app has a supported command and the required current data. **Read-only** means a value can be inspected but the app blocks a change. **Unavailable** means there is no usable value or exposed control. A hardware test of one feature does not verify every setting on the same mouse.

## Identity coverage

| Family | Named by HUB | Existing local profiles | Additional read-only names | Generic labels skipped |
| --- | ---: | ---: | ---: | ---: |
| Compx | 161 | 50 | 111 | 6 |
| Bitmouse | 70 | 7 | 63 | 17 |
| Total | 231 | 57 | 174 | 23 |

The 57 local profiles include seven verified, 23 experimental and 27 read-only variants. No profile was promoted. The 174 additional matches show the HUB label and sensor metadata. They do not have a reviewed codec. These are HUB filter names, not an owner-verification level: the Compx HUB inventory uses FF04 filters, while this app's V1 transport is the FF02 report-8 collection. A Compx name is therefore a label when a V1 identity matches, not evidence of FF02 reachability. The USB descriptor still has to expose a supported interface. A search result does not guarantee the mouse will connect. Two devices with the same product name can use different protocols.

## Access rules

1. Discovery selects a transport from the HID descriptor. The lookup key is protocol, CID and the complete MID. A receiver can be paired with many mice. An absent identity, a partial reply or a USB match alone cannot grant writes. A failed full refresh revokes prior permissions. Before an edit through a receiver, the controller checks the paired identity again and rejects a mismatch or missing reply.
2. [Local profiles](../atk_control/devices.py) provide reviewed codecs and model limits. [Generated HUB data](../atk_control/hub_data.py) supplies names, sensor labels, flags and firmware thresholds. A catalog label cannot select a write codec. HUB's Compx FF04 filter alone cannot route a mouse to the FF02 transport.
3. [The resolver](../atk_control/capabilities.py) checks the connection, firmware and valid responses. It produces feature access, reasons and the ranges used by both controllers, GTK, the tray, CLI and support reports. Controller methods check access before sending a change. Range, checksum, button safety and read-back checks still apply.
4. A reported rate above the link ceiling or a forbidden zero debounce value never becomes a new choice. A missing profile or offline receiver blocks changes. An unmapped lift-off level stays read-only because the app cannot restore it.
5. Firmware minima are compared as numeric components. Compx rotation needs the checked angle row, a local profile and any bundled minimum for that identity. HUB uses `sensorAngle` with `cordedMode` as a fallback. An absent or malformed version fails a listed minimum. Where the bundle gives no threshold, existing reviewed model rules remain in force.
6. An explicit `XyDpi` exclusion keeps both axes together. For Compx, HUB also derives `XyDpi` from its sensor list (`PAW3395`, `PAW3395Ultra`, `PAW3950`, `PAW3950DM`, `PAW3950Ultra` and `PAW3955MASTER`); the resolver applies that rule unless the filter explicitly sets `XyDpi` false. An excluded bottom button is omitted from remapping and reset. The DPI LED and stage colors have separate gates. For the LED, the reviewed paths for Compx 1,3 and 1,62 and Bitmouse 2,1 are retained despite HUB's `DpiRgb` flag. They still require a readable lighting row. These exceptions preserve existing behavior and need further per-control owner checks. Other explicit LED exclusions block writes.

## Profile and write safety

- Before editing, both controllers check the active profile. Through a receiver they also check the paired identity. Full reads compare profile numbers before and after collecting settings. A profile change during a live poll triggers a full refresh even if the active DPI index is unchanged.
- A stale target cancels pending edits. Review the newly displayed profile before trying again. A device can change between individual HID transactions, so these checks cannot make a multi-command edit atomic.
- Methods that read a row before writing it revalidate the target immediately before the write. A discovery probe revalidates before and after its feature read and after a failed read. A single missed profile reply is read again (never written), with the receiver identity checked before the retry; a persistent failure during a save restores the original bank when the same target can still be verified and reports that persistence could not be confirmed.
- The same DPI limits apply to typed values, a copied Compx stage and Bitmouse activation or colour packets. If a linked-axis mouse already holds unequal values, set the stage to a supported equal pair before copying or resending it.
- Bitmouse reset needs a complete, restorable mapping and a fresh read after the reset. The `buttons_reset` decision is separate from `buttons`. A failed verification means the actual setting is uncertain. Refresh before retrying.
- Rate, sensor mode, lighting and switch confirmations reject unknown codes. Compx polling also requires a valid checksum. No new write commands or model permissions are introduced.
- These guards add HID traffic: target revalidation can add identity and profile reads, and reset performs them around each write. That trade-off is deliberate for safety; consolidate duplicate nested checks and measure latency on each link before the release candidate.

The [safety regression tests](../tests/test_hardware_safety.py) and the [independent review cases](../tests/test_hardware_safety_review.py) use simulated transports. Run them with `python3 -m unittest discover -s tests -p 'test_hardware_safety*.py'`. They cover profile changes, left-click protection, DPI records, malformed replies, queued edits, partial resets, target changes during reads and save rollback.

The [hardware-safety follow-up review](audit/hardware-safety-review-0.10.md) records the independent reproductions, the remaining release blockers and the measured HID-query cost of these guards.

The [feature-parity matrix](FEATURE_PARITY.md) classifies implemented, read-only,
vendor-identified and evidence-gated features and lists the next safe read-only
work.

## Read-only research

The [original HUB audit](audit/hub.md) records the public sources and discovery hypotheses. On 2026-12-20 the [HUB entry point](https://hub.atk.pro/) referenced 3.2.37. Fresh downloads matched the two pinned filter digests. The generator also checks the shared UI and utility module digests. Only static declarations and controller logic were inspected. The app runs no vendor JavaScript.

- The [Compx driver](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/filter-WLBxHWcC.js) reads wheel guard in 10 ms units from system byte 6. Require a checked pair, a named identity, CID 1 except MID 26 or a listed upgrade (2,134 and 2,135 from 1.00), and no negative flag. Byte 8 bit 7 is DPI toggle. Bits 0 and 1 are left and right fast trigger. Each requires the corresponding positive model flag and a valid byte 9. These readings reuse the existing system request. The same controller derives `XyDpi` from the sensor list above; the [HUB utility module](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/utils-Ci1u0yIL.js) supplies the merge precedence, so an explicit `XyDpi: false` stays false. The checked-in generator pins that module's digest too.
- The [shared UI](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/useDevice-Bb8fueP-.js) supplies the Compx angle fallback table. The 2,54 minimum is 3.00. The explicit 2,78 and 2,83 minima are 1.30.
- The [Bitmouse driver](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/filter-Bb91Xg54.js) reads an operation byte, CID and a little-endian 32-bit MID. Truncating MID could turn 257 into 1. The optional `atkctl caps --probe` reads command `0xb1` only on a locally profiled V2 device. It requires a successful matching target, command and one-byte payload. [All eight bits](audit/hub.md#bitmouse) indicate advertisements. Only the DPI toggle has a state decoder here, using config byte 17 when advertised and permitted. No Bitmouse probe runs during startup or normal refresh. No new V2 write command was added.
- **Hardware check.** The MAD R+ (2,54, firmware 3.00, PAW3395) reported 1,000 Hz through the MAD 8K receiver (373b:1040). Rotation was readable. At 0x00b5 the six bytes were `00 55 00 55 01 54`. HUB identifies the first two pairs as sensor sleep enable and delay. The old fixed delay check hid Competitive mode. The app now accepts this additional checked layout on MAD R+ and validates it again before an existing mode write. Only reads were performed on the physical device.
- **Still unverified.** Bitmouse B1 and nonzero Compx extras were tested with synthetic replies. Capture real B1 replies and compare reverse scrolling, frame sync, sensor offset and dynamic sensitivity against independent state reads before implementing controls. No new transport, pairing or firmware update path is enabled.

## Ultra Long Range Mode (`FarDistance`)

Compx V1 exposes Ultra Long Range Mode through command `0x17`
(`GetFarDistanceMode`) and setter `0x16` (`SetFarDistanceMode`). This is not
lift-off distance. The [hardware report](audit/ultra-long-range-hardware.md)
records the independent vendor check, the read-only probe, the owner-approved
write check and the raw frames.

- **Eligibility.** The resolver requires a supported V1 transport, a matching
  HUB identity, a local model profile and an explicit HUB `FarDistance` value
  that is not false. The feature is enabled for 45 local Compx profiles (4
  verified, 18 experimental and 23 recognised). Five V1 profiles are explicitly
  excluded: VXE R1 NK `2,67`, VXE V3 `2,72`, VXE V3 Pro `2,73`, ATK X1 SE NK
  `2,77` and ATK A9 Plus NearLink `2,83`. Recognised profiles remain read-only.
- **Bitmouse V2 stays disabled.** All seven local V2 profiles explicitly set
  `FarDistance: false`. Its `0x16`/`0x17` commands mean debounce and memory
  read, and its separate memory-75/command-`0x1b` range path has no B1 feature
  bit or local profile. [Research](audit/ultra-range.md) treats it as a
  separate feature until a capture and eligibility decision exist.
- **No inferred firmware gate.** No dedicated Compx firmware minimum or live
  `FarDistance` feature bit was found in the reviewed HUB code. A valid getter
  response is still required; the normal firmware/identity checks apply.
- **Unknown is not false.** The state tracks a separate `checked` flag and the
  last declared reply width. A missing payload length, invalid checksum,
  unexpected value, timeout or stale target leaves the value unknown. A zero
  data length is never read as off, and only an explicit first data byte of
  `0` or `1` is accepted. The provisional decoder accepts declared lengths 1-10;
  the first MAD R+ capture declared 10.
- **Observations are preserved** across full refreshes while identity, profile
  and firmware are unchanged. They are cleared on identity, profile or
  firmware change.
- **Read timing.** The default startup, live, battery and hidden/tray loops do
  not read this feature. The GTK Performance page requests it when opened
  (including an explicit `--page performance` launch); `atkctl caps --probe`
  and the explicit toggle command request it from the CLI. Explicit
  support-report generation also performs the probe when the value is unknown.
  The page keeps the card hidden until a value is observed.
- **Writes.** The direct vendor setter is acknowledged and read back. HUB does
  not send a profile-save command with it, so ATK Control does not infer one.
  The controlled MAD R+ test confirmed the setter, readback, HUB display and a
  HID-session reopen, then restored off. The remaining power-cycle check is
  called out as a limit in the hardware report.

The [performance assessment](audit/ultra-long-range-performance.md) records the
measured foreground probe cost and the no-background-read checks.

## Reproduce the inventory

Download the two filter modules, the shared UI module and the utility module with their original filenames into a directory named by `HUB_DIR`. The generator rejects a different digest for any of them. From the repository root run the following commands. Review the diff before updating checked-in data. Generate to a temporary file first so an unreviewed bundle cannot overwrite the catalog.

```sh
PYTHONPATH=. python3 docs/audit/hub_catalog.py "$HUB_DIR" --python > /tmp/atk-hub-data.py
diff -u atk_control/hub_data.py /tmp/atk-hub-data.py
PYTHONPATH=. python3 docs/audit/hub_catalog.py "$HUB_DIR" > /tmp/atk-inventory.md
diff -u docs/audit/catalog.md /tmp/atk-inventory.md
python3 scripts/device_list.py
python3 -m unittest discover -s tests
```

The [inventory](audit/catalog.md) compares the pinned filters with curated profiles. The [searchable list](devices.csv) includes the extra read-only matches. To promote a variant, collect a [sanitized report](DEVICE_REPORTS.md), confirm identity, firmware, link and codec, and add regression fixtures. Obtain owner approval before changing physical settings.
