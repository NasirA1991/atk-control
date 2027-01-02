# ATK and VXE mouse protocols

[Model lookup](devices.csv) · [V1 registers](#registers-used) · [V2 framing](#v2-frame) · [Hardware evidence](#hardware-evidence) · [Testing procedure](TESTING.md)

Use this guide to trace a setting from the Linux HID interface to the owner report that established its behaviour. For everyday use, start with the [hardware guide](HARDWARE.md).

## Identify the transport

| Field | V1 | V2 |
| --- | --- | --- |
| Vendor usage page | `0xFF02` | `0xFF05` |
| Report ID | `0x08` | `0x08` |
| Bytes including ID | 17 | 64 |
| Mouse identity command | `0x10` | `0x4a` |
| Settings | EEPROM register blocks | Commands and memory reads |
| Save behaviour | [Profile round trip](#onboard-profile-commit); Ultra Long Range uses its own direct command | Direct to the active profile |

The descriptor identifies the protocol. The protocol plus CID/MID identifies the mouse variant. For example, `2,8` is the R1 Pro on V1 and the R1 NK on V2. The receiver alone cannot distinguish them.

| Code | Responsibility |
| --- | --- |
| [protocol.py](../atk_control/protocol.py) | Discovery, frame layout, transport and codecs |
| [devices.py](../atk_control/devices.py) | Model identity, sensor, receiver limits and support level |
| [controller.py](../atk_control/controller.py) | Settings, validation, readback and persistence |
| [worker.py](../atk_control/worker.py) | Desktop polling, reconnects and queued edits |
| [diagnostics.py](../atk_control/diagnostics.py) | Device reports and discovery evidence |

## Receiver identification

Use the paired mouse's identity on shared receivers. When a mouse sleeps, its USB receiver can remain visible. Wait for a valid identity before interpreting its configuration. Unknown identities stay read-only.

| Receiver example | Ceiling |
| --- | --- |
| MAD `373b:1040`, ATK Wireless `373b:11d9` | 8,000 Hz |
| Product IDs `11a9`, `f505`, `f58d` | 4,000 Hz |
| NearLink `373b:1216`, `373b:10c9` | 1,000 Hz |

### MAD 8K status and mouse identification

On the V1 MAD R+ (CID 2, MID 54, mouse firmware 3.00) with receiver
`373b:1040` revision 2.15, status command `0x03` declares one byte.
After removing the report ID, the online reply starts with
`03 00 00 00 01 01`. Offsets 6–8 carry RF ID bytes 3, 2 and 1,
followed by six zero bytes and the checksum. ATK HUB 3.2.38's
`GetWirelessMouseOnline` reads the RF fields at fixed offsets.

The decoder accepts this exception only for the above receiver revision
and model, with the complete checksum-valid online layout. Zero and
all-ones identifiers remain ineligible. Other short layouts still cannot
establish identity. The pre-switch pairing check uses the same decoder.

Repeated passive observations on one connected pair agreed. A physical
swap between two same-model mice and persistence across a USB reconnect
remain unverified. Do not include real RF IDs in fixtures or reports.

## Safety

Model recognition alone cannot establish write support. Respect the read-only flag, sensor codec, model exclusions and feature availability. Multi-field updates preserve adjacent values. Readback checks the immediate state. A separate power-cycle check establishes whether a value persisted.

## Transport

### V1 frame

Linux exposes the `0xFF02`, usage `0x0002` collection through hidraw. The complete report has this layout.

```text
08 <cmd> <status> <addr_hi> <addr_lo> <len> <data...> <checksum>
```

The V1 decoder checks that the 17 bytes sum to `0x55` modulo 256. The main commands are receiver status (`0x03`), battery (`0x04`), EEPROM write (`0x07`), EEPROM read (`0x08`), identity (`0x10`), firmware (`0x12`), Ultra Long Range setter (`0x16`) and getter (`0x17`).

## Registers used

| Address | Meaning |
|---|---|
| `0x0000` | polling rate, DPI stage count, active stage (value/checksum pairs) |
| `0x0006` | [Wheel guard](audit/hub.md#compx) in 10 ms units, read-only on selected identities |
| `0x0008` | Button mode, bit 7 indicates DPI toggle on 1,62, read-only |
| `0x000a` | lift-off distance |
| `0x000c` | four-byte DPI stage records |
| `0x002c` | DPI stage colours (four bytes per colour, in groups of two) |
| `0x004c` | DPI indicator LED effect, brightness, speed |
| `0x00a9` | debounce, Motion Sync, sleep, straight-line, ripple |
| `0x00b5` | Sleep enable, delay and mode in checked pairs. See [MAD R+ evidence](CAPABILITIES.md#read-only-research) |
| `0x00bd` | sensor rotation angle and enable switch (may be unprogrammed) |
| `0x0060`–`0x0074` | button assignment records (four bytes each; read/write) |

Polling codes: `08`=125, `04`=250, `02`=500, `01`=1000, `10`=2000,
`20`=4000, `40`=8000 Hz.

## Onboard profile commit

The V1 COMPX EEPROM writes update the active working profile. They are visible to
immediate read-back but are not necessarily in flash. The firmware flushes the
working profile when the active profile changes.

ATK Control therefore commits after a write batch by switching to another
profile and back, preserving the original active profile. Verified on both
tested mice:

- VXE R1 Pro, profile 1, stage 1: 1200 DPI survived a full power cycle.
- MAD R +, profile 1, stage 2: 1200 DPI survived a full power cycle.

The test values were restored to the original 1600 DPI afterward.

## Ultra Long Range Mode (V1)

ATK HUB calls this feature `FarDistance`; it is not lift-off distance. Eligible
Compx V1 mice use command `0x17` to read a single first data byte and command
`0x16` to set it. The setter declares a ten-byte data area and writes only its
first byte. The [hardware verification](audit/ultra-long-range-hardware.md)
contains the owner-approved frames and restored state.

```text
request   08 17 00 00 00 00 00 00 00 00 00 00 00 00 00 00 36
reply     08 17 00 00 00 0a 00 00 00 00 00 00 00 00 00 00 2c
setter    08 16 00 00 00 0a 01 00 00 00 00 00 00 00 00 2c
```

- The getter reply uses status 0, a declared length of 10 on the tested MAD R+
  and the first data byte at offset 5. The provisional decoder accepts declared
  lengths 1-10 and only the explicit values 0 or 1. A zero declared length is
  never treated as off.
- The HUB setter is a direct command. HUB does not pair it with a profile-save
  command, and the local controller does not perform the EEPROM profile bounce
  used by other V1 settings. The hardware check confirmed the value across a
  HID close/reopen; a power-cycle check remains a separate step.
- HUB's Compx feature map defaults `FarDistance` to true when the model does not
  explicitly set it false. The local resolver requires a matching HUB identity
  and local profile, rejects explicit false values and keeps every local
  Bitmouse V2 profile disabled. Recognised local profiles remain read-only.
- The app does not add this setting to the normal full/live, battery or
  hidden/tray loops. `atkctl caps --probe`, the GTK Performance page and
  explicit support reports request it when a current value is needed. Each
  request and setter attempt is sent once; identity and active profile are
  checked before and after the operation.
- Bitmouse V2 has different meanings for these command IDs and a separate memory
  read; those are not used here. See [the range research](audit/ultra-range.md).

## 0xFF05 / 64-byte protocol

The ATK Dragonfly A9 Pro Max 2.0 uses this protocol on its cable (`373b:1264`) and 8K dongle (`373b:11dc`). Both expose a 63-byte report plus report ID 8.

### V2 frame

```text
Request  08 <checksum> 72 <param_len> <sn> <target> <command> <cmd_len> <data...>
Reply    08 72 <status> <sn> <target> <command> <len> <data...>
```

- The request checksum is `sum(frame[2:]) & 0xff`.
- Target 1 addresses the paired mouse through a receiver. Target 0 addresses the receiver itself or a wired mouse.
- The [R1 NK owner’s frame notes](https://github.com/user-attachments/files/34747985/vxe-r1-nk-protocol-notes.md) document a reply layout with `3b 00` header bytes and a trailing `3c`. The 0.10.1 report for [#31](https://github.com/NasirA1991/atk-control/issues/31) shows that requiring those bytes was too narrow for the `373b:1216` family: its identity reply had status `0x00`, target `0`, declared length `6` and 57 available payload bytes. The report does not disclose byte 2 or the final body byte, so neither is required. For this receiver family only, a target-0 reply to a mouse-targeted request is accepted when the body is 63 bytes, the command echoes, status is zero and the declared payload fits. Feature discovery still requires an exact target echo. Identity, length, pairing and model/USB checks remain; writes still require a reviewed model and matching receiver, not the USB ID alone.
- Status `0xff` indicates rejection. Status `0x73` denotes an unsolicited event such as a DPI or profile change. Ignore it while waiting for a command reply.
- Memory reads return up to 10 bytes per request. The battery reply holds a percentage followed by a little-endian voltage in millivolts. For example, `52 c6 0f` means 82% and 4038 mV.
- Writes go directly to the active profile. ATK Control does not offer V2 sensor rotation or stage count changes.

The [R1 NK owner’s read-only retest](https://github.com/NasirA1991/atk-control/issues/31#issuecomment-7923114399) confirmed target-zero replies, identity 2,8, firmware 1.0.12, receiver firmware 1.0.20, 82% battery, 800 DPI, 1000 Hz and profile 1. The retest did not exercise writes or the A9 Plus cable. The recorded failing identity declared six bytes. A three-byte prefix is insufficient to distinguish higher MID values.

Identity replies contain operation zero, one CID byte and four little-endian MID bytes. The optional `atkctl caps --probe` sends `0xb1` with parameter length 3 and command length 1. See [Bitmouse discovery](audit/hub.md#bitmouse) and [capability rules](CAPABILITIES.md).

## Reference cross-check

The V2 framing and memory map were checked against the public `Kamrulhasan12345/atk-hub-linux` implementation before 0.9.1. These are protocol command IDs. Some entries are included for identification only.

| Command group | IDs in hexadecimal | Memory offsets in decimal |
| --- | --- | --- |
| Device | Identity `4a`, firmware `1c`, configuration `09`, memory read `17` | |
| Power and link | Battery `07`, charging `0f`, receiver online `81`, receiver firmware `88` | |
| Movement | Polling `01`, DPI `02`, lift-off `03`, sensor mode `1f` | DPI 1–66, sensor mode 74 |
| Processing | Angle snap `0b`, ripple `0c`, Motion Sync `0d`, sleep `15`, debounce `16` | |
| Assignments | Button `05`, profile `0a`, lighting `14` | Lighting 76–78, buttons 82–111 |
| Outside the app | Macro `06`, reset `13` | |

The reference maps `2,1`, `2,8`, `2,14` and `2,27` to PAW3395Ultra, PAW3395SE, PAW3950Ultra and PAW3950DM respectively. The [A9 Ultimate 1,3](#newer-0xff02-identities) uses V1.

### V2 interpretation notes

- **Read-only inspection.** Nine additional Bitmouse profiles require both
  a matching USB pair and a live CID/MID. The [OpenMouse product table](https://github.com/OpenMouse-Project/mouse-protocol/blob/da38edb512abda0cabde626f6f60c0aab914e8ae/src/bitmouse/index.ts)
  and HUB catalogue agree on the identities. The [ATK ZERO capture](https://github.com/OpenMouse-Project/mouse-protocol/blob/da38edb512abda0cabde626f6f60c0aab914e8ae/src/drivers/atk/bitmouse-protocol.test.ts)
  supports a 17-byte configuration on that model. Writable models still
  require 18 bytes. Synthetic tests also cover the [R1 NK](https://github.com/OpenMouse-Project/mouse-protocol/tree/da38edb512abda0cabde626f6f60c0aab914e8ae/captures/vxe-r1-nk)
  and [R1 Pro](https://github.com/OpenMouse-Project/mouse-protocol/tree/da38edb512abda0cabde626f6f60c0aab914e8ae/captures/vxe-r1-pro).
- **Lift-off.** Config byte 5 stores the level minus one. ZERO maps levels
  1–11 to 0.7–1.7 mm for display only. The other eight new profiles show
  raw levels until their scales are confirmed. Existing V2 profiles keep
  their previous mappings and write restrictions.
- **The receiver's own firmware** answers dongle command `136` (`0x88`). The
  tested 8K dongle reports `1.0.19` while the mouse reports `1.0.14`; both are
  now shown. After the 1.0.19 update the dongle's USB manufacturer string
  changed from `ATK` to `MADLIONS`, so discovery must key on VID/PID and the
  mouse identity, never on the product string.

## Hardware evidence

Observations below apply to the recorded hardware and firmware. For the current support status, use the [device list](devices.csv). Original test values illustrate a particular unit and are not recommended defaults.

| Model | Evidence |
| --- | --- |
| MAD R+ | [MAD 8K receiver and USB cable](#mad-r) |
| VXE R1 Pro | [1K](#vxe-r1-pro) · [4K](#vxe-4k-receiver) · [Additional controls](#additional-atk-hub-parity-work) |
| ATK A9 Ultimate | [Sensor decoding](#newer-0xff02-identities) · [Owner verification](#a9-ultimate-verification) |
| VXE R1 SE+ | [PAW3395SE variants](#other-0xff02-identities) · [HyperCore 26K](#r1-se-hypercore-26k) |
| VXE R1 NK | [V1 lighting and controls](#r1-nk-v1) · [V2 stage and button quirks](#r1-nk-v2) |
| VXE R1 S NK | [V2 report](#r1-s-nk-v2) |
| ATK Dragonfly A9 Pro Max 2.0 | [V2 owner report](#a9-pro-max-20) |
| ATK A9 Ultra Max, A9 Plus, F1 V3 and VXE R2 | [Model notes](#model-notes) |

### MAD R+

Verified on a MAD R + (CID/MID `2,54`, PAW3395) through the MAD 8K dongle
(`373b:1040`, USB revision 2.15) on CachyOS, kernel 7.3.1:

- read of identity, battery, two DPI stages, stage colours, advanced settings,
  sensor mode, lighting, profiles and buttons;
- reversible writes and read-back for polling (1000 → 8000 → 1000 Hz), DPI,
  active stage, stage colour, lift-off, debounce, Motion Sync, ripple,
  straight-line, sleep, performance mode and DPI LED;
- profile switch 1 → 2 → 1 with identical settings restored;
- receiver online telemetry.

The firmware in the 8K-dongle test left the sensor-rotation row unprogrammed, so
that control was hidden on that link. Firmware command `0x12` works after the
wireless mouse has answered CID/MID and is awake.

Verified on the same identity through its USB cable (`373b:104b`, firmware
3.00) on CachyOS, kernel 7.4.0-3-cachyos on 2026-12-25:

- read of identity, battery, one DPI stage and its colour, advanced settings,
  sensor mode, lighting, rotation, profile and buttons;
- reversible writes with read-back and restoration for polling (1000 → 500 →
  1000 Hz), X/Y DPI (1600×1600 → 800×1200 → 1600×1600), stage colour,
  lift-off (1.0 → 2.0 → 1.0 mm), debounce (0 → 4 → 0 ms), Motion Sync, ripple,
  straight-line, sleep (1800 → 600 → 1800 s), performance mode, sensor mode
  (Competitive → MAX → Competitive), rotation (off 0° → on 15° → off 0°), DPI
  LED and the Forward-button slot;
- adding a second stage, activating it and removing it again (1 → 2 → 1
  stages; active stage 1 → 2 → 1), and a profile switch 1 → 2 → 1, with
  profile 1's final visible settings matching the recorded baseline;
- a USB cable disconnect/reconnect: after unplugging the mouse, it returned
  with the recorded visible configuration unchanged;
- a 1000 Hz link ceiling and writable 125, 250, 500 and 1000 Hz rates; 8000 Hz
  remains an 8K-receiver-only test;
- `wheel_guard`, `dpi_toggle` and `fast_trigger` unavailable (“no valid
  response”).

Not covered in this cable session: a button reset and observed physical
movement, clicks, lighting or rotation.

### VXE R1 Pro

Verified on a VXE R1 Pro (CID/MID `2,8`, PAW3395) through its VXE 1K receiver
(`3554:f58a`, USB revision 1.09):

- identity, battery, four DPI stages, stage colours, advanced settings,
  sensor mode, lighting, profile and button reads;
- reversible writes with read-back for polling (1000 → 500 → 1000 Hz), DPI,
  active stage, stage colour, lift-off, debounce, Motion Sync, ripple,
  straight-line, sleep, performance mode and DPI LED;
- 1K receiver ceiling correctly limits the UI and CLI to 1000 Hz;
- sensor-rotation row is unprogrammed and the control is hidden;
- firmware command `0x12` returns the mouse firmware once awake.

### VXE 4K receiver

The same VXE R1 Pro was then tested through a VGN/VXE 4K receiver
(`3554:f505`, USB revision 1.09, product string `Compx VGN Dragonfly 4K
Receiver`). The mouse answered with CID/MID `2,8` once awake.

All of the 1K tests were repeated over this receiver, and additionally:

- 4K receiver ceiling was reported as 4000 Hz;
- polling 1000 → 4000 → 2000 → 1000 Hz was written and read back;
- all touched registers were restored byte-for-byte afterwards.

The receiver reports the paired mouse online over command `0x03`; the mouse
still has to be awake before its configuration channel answers.

### Additional ATK HUB parity work

Validated against the VXE R1 Pro over the 4K receiver on 2026-11-04:

- firmware command `0x12` succeeds **after** the mouse has answered CID/MID;
  the tested unit reported `1.20`. The earlier read failure happened because the
  query was sent before the sleeping mouse was awake.
- lift-off codes follow the vendor UI: `1` = 1 mm, `2` = 2 mm, `3` = 0.7 mm
  (0.7 mm is only offered on PAW3950/PAW3950DM). The prior 1/4/11 mapping was
  wrong for this family.
- sensor sampling modes in register `0x00b5` are `0` Basic, `1` Competitive,
  `2` Competitive MAX and `3` Competitive MAX 13K. Mode `2` was written,
  verified and restored to `1`.
- the six button records at `0x0060` were written and read back. Forward was
  remapped to Back, then restored. Standard mouse and DPI actions are supported;
  macro/shortcut records are preserved.
- the DPI stage count was increased from four to five and reduced back to four;
  the final raw snapshot was restored. Stage count lives in the system row.

### Newer 0xFF02 identities

An ATK A9 Ultimate (firmware `3.03`) was reported on the cable (`373b:11b6`)
and through its 8K dongle (`373b:11d9`). Both links answered CID/MID `1,3`,
which is a different CID family from the older `2,x` mice but the same
`0xff02` register layout: the polling row decoded as 4000 Hz with four stages,
`0x00a9` decoded as debounce 1 ms, Motion Sync on, sleep 300 s, straight-line
and ripple off, `0x004c` as lighting off with brightness/speed 1, `0x002c` as
unpacked stage colours and `0x0060` as the six standard button records.

The sensor is a PAW3950Ultra, which also fixes the DPI decode: the four stage
records are `27 27 00 xx`, `4f 4f 00 xx`, `9f 9f 00 xx` and `3f 3f 44 xx`.
Under the ultra encoding those are 400 / 800 / 1600 / 3200 DPI, the usual
factory ladder; the step-50 table would read 2000 / 4000 / 8000 / 16000. The
sensor comes from ATK HUB's model table (see the reference cross-check above),
which lists `1,3` as an Ultimate-tier mouse; the table calls that entry
"ATK Ghost Ultimate" while the USB product string says "ATK A9 Ultimate".

### Compx fine lift-off scale

ATK HUB Web 3.2.38 [selects the fine scale](https://bpcdn.atkgear.com/hub-v3/production/3.2.38/static/SensorOffsetStage-DX8ZkGLT.js)
for PAW3950Ultra and PAW3955MASTER. Its [lift-off control](https://bpcdn.atkgear.com/hub-v3/production/3.2.38/static/useDevice-BxUJL1w1.js)
maps levels 1–11 to 0.7–1.7 mm. The [OpenMouse driver](https://github.com/OpenMouse-Project/mouse-protocol/blob/da38edb512abda0cabde626f6f60c0aab914e8ae/src/drivers/atk/hid.ts)
also uses the checked pair at `0x000a`. ATK Control applies the scale only to
curated V1 profiles with these sensors. Level 6 means 1.2 mm. Levels outside
this range stay locked. Existing identity, profile and readback checks apply.
Tests exercise all eleven levels with a simulated transport. Real hardware
confirmation of the scale is pending. V2 keeps its own offset interpretation.

### F1 Ultimate 2.0 inspection

The [OpenMouse model list](https://github.com/OpenMouse-Project/mouse-protocol/blob/da38edb512abda0cabde626f6f60c0aab914e8ae/src/drivers/atk/products.ts)
and HUB agree on Compx `1,8` and PAW3950Ultra. ATK Control uses the existing
four-byte Ultra decoder for read-only inspection. Invalid system or stage data
falls back to telemetry. Bitmouse `1,8` identifies an ATK ZERO + instead.

### A9 Mini+ inspection

Compx `1,52` matches the A9 Mini+ identified by both HUB and OpenMouse.
The [HUB 3.2.38 controller](https://bpcdn.atkgear.com/hub-v3/production/3.2.38/static/filter-D1n9PaaP.js)
and [OpenMouse codec](https://github.com/OpenMouse-Project/mouse-protocol/blob/da38edb512abda0cabde626f6f60c0aab914e8ae/src/atk/index.ts)
use six bytes per stage starting at `0x1b00`. The two little-endian axes store
DPI minus one before optional doubling (flag bits 0 and 4). The six bytes
must sum to `0x55` modulo 256. Unknown flags, invalid checksums or values
outside 50–40000 DPI cause telemetry fallback. No stage writes are enabled.
The similarly named `1,31` stays telemetry-only. The F1 V3 Ultimate+ uses
its existing observed four-byte layout pending a separate hardware comparison.

The wired link also proves the 1 kHz cable cap is only a default: the mouse
itself reported 4000 Hz, so the wired ceiling is now
`min(model.max_polling, max(1000, reported rate))`.

### A9 Ultimate verification

An **ATK A9 Ultimate** (CID/MID `1,3`, firmware `3.03`, PAW3950Ultra) was then
confirmed by its owner on both links (`373b:11b6` cable and `373b:11d9` 8K
dongle, [issue #11](https://github.com/NasirA1991/atk-control/issues/11)):

- 0.9.1 reads the four stages in the PAW3950Ultra encoding and reports the
  `10–42000` DPI range;
- polling `8000 → 4000 → 8000 Hz` was written, read back and restored;
- the owner reported settings changes surviving a reconnect on both links;
- the older app displayed code `2` as 2.0 mm. The fine scale maps that code
  to 0.8 mm and the original code `6` to 1.2 mm.

### Other 0xFF02 identities

A VXE R1 SE+ (CID/MID `2,31`, firmware `3.15`) was reported behind its 1K
receiver (`373b:1085`, USB revision 1.10). Every readable register decoded with
the shared map: polling 1000 Hz, four stages (950 / 1650 / 1200 / 2950 DPI, all
multiples of 50 inside the PAW3395SE table), lift-off code `1`, debounce 8 ms,
Motion Sync on, sleep 60 s, rotation `0` / off, LED off with brightness and
speed `1`, two stage colours and the six standard button records. The model is
writable from 0.9.2; its owner confirmed polling and DPI writes, but the
remaining controls have not been exercised, so it stays labelled experimental
in the [device list](devices.csv).

A second VXE R1 SE+ identity (CID/MID `2,32`, firmware `3.15`) was reported in
[issue #29](https://github.com/NasirA1991/atk-control/issues/29) on the same `373b:1085` 1K receiver. Its readable registers show
polling 1000 Hz, one 1300 DPI stage, lift-off `1`, debounce 8 ms, Motion Sync
on, ripple and straight-line correction off, sleep 60 s, rotation off, the
lighting/stage-colour rows and the six standard button records. The DPI record
decodes under PAW3395SE, so it is included as an experimental profile.

The contributor later reported that the owner-requested sequence worked, with
one intermittent error while saving a sensor sampling mode change. The final
status pasted in the issue shows the VXE R1 SE+, firmware 3.15, Competitive
sensor mode, 1200 DPI and experimental support, but does not include the
reporting version, the exact error text or control-by-control readback and
power-cycle rows. The final DPI also differs from the 1300 DPI in the original
report. `2,32` therefore remains experimental. The 0.10.0 profile-save path
retries one incomplete profile confirmation before reporting a failure and
distinguishes an unconfirmed save from a rejected or confirmed-unsaved change;
the sensor-mode readback also retries once without repeating the write. A
targeted Basic/Competitive and power-cycle retest is still needed before
promotion.

### R1 SE+ (HyperCore 26K)

An owner of a **VXE R1 SE+ (HyperCore 26K)** (CID/MID `2,22`, firmware `1.0.20`,
1K receiver `373b:133f`, cable `373b:12dc`) confirmed on [issue #21](https://github.com/NasirA1991/atk-control/issues/21) that polling,
DPI stages, profiles, buttons, sensor controls and battery reads work, and that
the settings survive a power cycle. It was marked verified in 0.9.20. ATK HUB
does not offer a `0 ms` debounce choice for this revision, so ATK Control's
choices for it are `1 / 2 / 4 / 8 / 15 / 20 ms`.

### R1 NK V1

A second VXE R1 NK (NearLink, CID/MID `2,67`, firmware `1.27`) was reported in
[issue #26](https://github.com/NasirA1991/atk-control/issues/26) behind the `0x10c9` ATK NearLink Dongle. This one answers `0xFF02`,
not `0xFF05` like the `2,8` unit from [issue #10](https://github.com/NasirA1991/atk-control/issues/10). The report reads polling
1000 Hz, four stages (250 / 950 / 3100 / 4750), lift-off `1` (1 mm), debounce
8 ms, Motion Sync on, ripple and straight-line correction off, sleep 60 s,
performance mode, lighting, stage colours and no angle row, plus the six
standard button records. ATK HUB's model table lists `2,67` as VXE R1 NK with
a PAW3395SE sensor, and those stage values fit that sensor. The dongle is
shared, so the identity and not the USB ID picks the model.

The owner confirmed on 2026-12-15 ([issue #26](https://github.com/NasirA1991/atk-control/issues/26)) that polling 500 -> 1000, a DPI
stage change, a button remap/reset and lighting steady/off survived a
reconnect. That moved the entry to **verified** in 0.9.19. Lift-off, debounce,
sleep, Motion Sync, ripple, straight-line, performance mode and profile
switching were not exercised in that pass and remain untested caveats.

### R1 NK V2

A VXE R1 NK (NearLink, CID/MID `2,8`, firmware `1.0.12`) was later mapped
command-by-command by a reporter on the cable (`373b:124c`) and through the
`373b:1216` NANO receiver. That mapping matches this section byte for byte:
same frame, checksum, target rules, `0x4a` identity payload and per-command
lengths, plus the same config, DPI, button, memory and lighting commands. Two
firmware quirks are handled:

- the DPI table size byte always reads `8` even when only a leading run of
  slots is configured, so unused 0 DPI slots are trimmed before they reach the
  UI;
- a button slot written back to its own factory default reads as class `0`, not
  as the explicit class-1 value, so class `0` is decoded as that slot's default
  action when the model declares `normalizes_default_buttons`.

That receiver also answers for an R1 S NK (`2,9`, see below) and for other
NearLink mice, so the model must come from CID/MID, never from the USB id.
The mouse has no lighting, stage colours or performance-mode hardware.

### R1 S NK V2

Two reports in [issue #36](https://github.com/NasirA1991/atk-control/issues/36)
on 2026-12-26 identified a VXE R1 S NK (CID/MID `2,9`, PAW3311, firmware
`1.0.12`) through both the shared `373b:1216` NANO receiver (dongle firmware
`1.0.16`) and the `373b:124d` USB cable. Both links advertised the `0xFF05`
protocol and the receiver reported the fixed reply format. The HUB entry marks
out split-axis DPI, performance and rotation modes and a 0 ms debounce. The R1
NK V2 frame and class-0 default-button decoding were exercised on both links.

Both 0.10.2 reports were read-only because the model was not registered. An
early 0.10.3 single-setting test on 2026-12-26 found that a polling change
persisted through the receiver but reverted on the cable after reconnecting;
the reporter's independent test through the official ATK Hub web app matched
that result. The app reads `config[2]` back after every polling write, and
`0xFF05` writes the active profile directly with no separate commit command.
The reporter then ran
[scripts/verify-r1-s-nk.sh](../scripts/verify-r1-s-nk.sh) on 0.10.3 on both
links (logs attached to [issue #36](https://github.com/NasirA1991/atk-control/issues/36)).
The script changed each advertised setting, checked immediate readback,
power-cycled the mouse, checked persistence, restored the original value and
power-cycled again:

- polling (1000 → 500 → 1000 Hz), DPI (800 → 1200 → 800), lift-off, debounce,
  sleep, Motion Sync, ripple control, straight-line correction and the
  Forward-button slot passed readback, persistence and restoration on both
  links;
- profile switches 1 → 2 → 1 and active DPI stage changes persisted on both
  links. On the cable the mouse did not answer immediately after one
  stage-test power cycle, so the script's restore command was rejected and
  the mouse remained on stage 1; the receiver completed the full 1 → 2 → 1
  stage cycle;
- the full run kept polling on the cable across a power cycle; the earlier
  single-setting cable revert did not reproduce.

Not covered: the factory button reset, observed physical movement or clicks,
and the lighting, stage-colour, rotation, performance-mode and split-axis DPI
controls that the HUB entry marks unavailable. The receiver is shared; the
model is selected from CID/MID, never from the USB id. The model is verified.

### A9 Pro Max 2.0

The V2 implementation draws on public protocol observations from `atk-hub-linux` and `atk-tool`. The owner confirmed that settings survived a power cycle on both links. Individual controls still need verification, so this model remains experimental. Bluetooth exposes no configuration collection.

## Model notes

These reports describe specific firmware and connections. See the [device list](devices.csv) for support levels.

### ATK A9 Ultra Max 2.0 Tri-Mode

CID/MID `1,37`, firmware `3.03`, `0xFF02`, 8K NANO receiver `373b:11fe`.

ATK HUB 3.2.37 maps this exact identity to a PAW3950Ultra. The raw stage records are `27 27 00 07`, `4f 4f 00 b7`, `9f 9f 00 17` and `3f 3f 44 93`. They decode as 400/800/1600/3200 DPI under the ultra encoding; the generic step-50 fallback incorrectly reported 2000/4000/8000/16000. The report has four stages, six standard button records, a readable sensor-mode and rotation row, 8 ms debounce, Motion Sync on, 60 s sleep and lift-off level `6` (1.2 mm). ATK HUB marks this variant with `noZeroKeyDebounce` and disables DPI RGB, so ATK Control omits 0 ms debounce and hides lighting and stage colours.

On the receiver, reversible writes with read-back succeeded for polling (1000 to 500 to 1000 and 1000 to 8000 to 1000 Hz), stage 3 DPI (1600 to 1700 to 1600, plus separate X/Y values 1700/1800), active stage 2 to 3 to 2, stage count 4 to 5 to 4, button 4 (Back to Forward to Back) and the factory button reset, debounce, Motion Sync, sleep, ripple, straight-line correction, Basic/Competitive sensor mode, rotation (including 5 degrees) and profile 1 to 2 to 1. All tested values returned to their originals.

The temporary 1700 DPI stage survived a power cycle, and the restored 1600 DPI stage survived a second power cycle. The owner felt the DPI change during use and confirmed normal tracking, clicks, scrolling and side buttons afterward. Lighting is hidden; lift-off level `6` cannot be restored through this app, so lift-off writes were not tested. The cable and Bluetooth remain untested.

### ATK A9 Plus 3.0

CID/MID `2,34`, firmware `1.0.20`, `0xFF05`, 1K receiver `373b:1216`.

The config block reads polling 1000 Hz, lift-off level `6` (unmapped), debounce 8 ms, Motion Sync on, ripple off, sleep 30 s and class-0 button records. Polling, debounce, Motion Sync, ripple, sleep, profiles and button remapping are writable. Lift-off is locked at this unmapped level. There is no lighting, rotation or performance mode. ATK HUB's 0xFF05 model table lists `2,34` as an ATK A9 Plus 3.0 NK with a PAW3950Ultra, so DPI stage values are writable; stage colours remain read-only.

The owner in [issue #17](https://github.com/NasirA1991/atk-control/issues/17) confirmed polling, lift-off, debounce, Motion Sync, ripple, sleep, profiles and buttons on 2026-12-12, and DPI 1600 on stage 2 surviving a power cycle and both cable and receiver links on 2026-12-19. ATK HUB offers debounce `1`, `2`, `4`, `8`, `15` and `20` ms on this revision, with no `0 ms` choice, so the app matches that list.

### ATK F1 V3 Ultimate+

CID/MID `1,62`, firmware `1.21`, `0xFF02`, 8K dongle `373b:1278`.

The report shows polling 8000 Hz, five stages (400/800/1600/3200/3200, active stage 2), lift-off code 2 (0.8 mm on the fine scale, originally reported as 2.0 mm), debounce 4 ms, Motion Sync off, ripple on, sleep 60 s, rotation `0` / on, performance mode and the six standard button records. Polling up to 8 kHz, lift-off, debounce, Motion Sync, ripple, sleep, rotation, lighting, Basic/Competitive performance mode, profiles, DPI and stage colours are writable.

The later raw report decodes the stage bytes (`07`/`0f`/`1f`/`3f`) as 400/800/1600/3200 under the step-50 table, matching the PAW3955 Master specification.

### ATK F1 Ultimate

[Owner report #46](https://github.com/NasirA1991/atk-control/issues/46) covers CID/MID `2,42`, firmware `3.01`, `0xFF02`, 8K receiver `373b:1031` (rev `2.15`).

The raw report matches the PAW3950Ultra encoding (`4f 4f 00 b7` = 800x800, `9f 9f 00 17` = 1600x1600, active stage 2 of 2, matching the official ATK HUB UI), polling 1000 Hz, lift-off code `1` (0.7 mm on the fine 0.7–1.7 mm scale), 0 ms debounce, Motion Sync off, ripple off, straight-line off, 60 s sleep, rotation `0` / off, Ultra Long Range Mode off (10-byte reply), profile 4 and five standard button records (no bottom button). ATK HUB marks `DpiRgb` and `BottomButton` false; the separate 8K receiver LED is not controlled here.

On the receiver on 2027-01-02, 44/44 reversible write/read-back checks passed and returned to the baseline state: polling (1000 to 2000/4000/8000 and back), all three sensor modes (Basic, Competitive and Max), DPI (1600 to 1650 and X/Y 1600x1500 and back), active stage (2 to 1 to 2), stage count (2 to 3 to 2), Motion Sync, ripple, straight-line correction, debounce (0 to 4 to 0 ms), all 11 fine lift-off codes (1–11, 0.7–1.7 mm), sleep (60 to 120/600 to 60 s), rotation (10 deg on and back), Ultra Long Range Mode toggle, button 5 (Forward to Back to Forward, exact raw bytes restored) and profile switching (4 to 3 to 4). Note: ATK HUB displays `25 min` instead of `10 min` in its sleep picker, though firmware accepted and read back `600 s`.

The owner completed the full GUI checklist and confirmed settings worked and persisted after reconnect on the 8K receiver on 2027-01-02. USB cable operation was not separately reported.

### VXE R2 SE NK

CID/MID `2,19`, firmware `1.0.18`, `0xFF05`, 1K receiver `373b:1216`.

The owner issue (which called the mouse a VXE Dragonfly R2) identifies the
protocol, but the attached report is missing. ATK HUB 3.2.37 labels the same
identity `VXE R2 SE NK` with a PAW3315 sensor. This is still recognition-only:
settings remain locked until the raw blocks are provided.

## Credits

Protocol facts were recovered from the public ATK HUB WebHID driver and
corroborated with readback on physical hardware. ATK Control is independent
and not affiliated with ATK or VXE.

[All guides](README.md) · [Contributing](../CONTRIBUTING.md)
