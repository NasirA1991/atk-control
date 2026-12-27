# Ultra Long Range Mode — implementation and hardware verification

Date: 2026-12-20. Branch: `feature/ultra-long-range` (based on 0.10.0).
Owner approval was obtained before closing the running ATK Control instance,
before the read-only hardware probe and, separately, before the controlled
write test. No profile save, tag, release or merge was performed.

This report covers the Compx V1 `FarDistance` feature that ATK HUB calls
**Ultra Long Range Mode**. It is not lift-off distance. The [vendored evidence
and model matrix](ultra-range.md) remain the primary research record.

## Result

- **Supported path:** Compx V1, through the normal FF02 report-8 transport, with
  a matching local profile and no HUB `FarDistance: false` exclusion.
- **Read-only hardware check passed** on MAD R+ `2,54`, firmware `3.00`, PAW3395,
  through MAD 8K receiver `373b:1040` on profile 1.
- **Owner-approved write check passed** on the same device: the setter was
  acknowledged, the getter returned the new value, the value survived closing
  and reopening the HID session without a profile commit, the owner confirmed
  HUB displayed the enabled state, and the setter restored the original off
  state.
- **No profile-commit operation was called.** The vendor setter is a direct
  command and HUB does not pair it with a save command. The write test sent no
  EEPROM write (`0x07`) or profile-switch (`0x0f`) command.
- **V2 remains disabled.** All seven local Bitmouse V2 profiles explicitly set
  HUB `FarDistance: false`; the V2 command table assigns different meanings to
  `0x16` and `0x17`.

## Hardware and scope

- Host: Linux, hidraw device `/dev/hidraw15`; no serials or full RF identifier
  are recorded here.
- Device: MAD R+ (`2,54`), firmware `3.00`, sensor PAW3395, receiver
  `373b:1040` (`MAD 8K Dongle`), profile 1.
- The read-only probe reported the mode off. The owner confirmed the ATK HUB UI
  also showed off before the write test.
- The hardware write test is evidence for the MAD R+ only. Other local V1
  profiles are enabled by the same resolver and vendor evidence, not by an
  individual physical write test.

### Local V1 candidates

45 local Compx profiles are candidates. Only profiles above the app's approval
barrier are writable; recognised profiles remain read-only.

| Tier | Count | Models (local model names) |
| --- | ---: | --- |
| Verified, writable | 4 | MAD R+ `2,54`; VXE R1 Pro `2,8`; ATK A9 Ultimate `1,3`; ATK A9 Ultra Max 2.0 Tri-Mode `1,37` |
| Experimental, writable | 18 | MAD R MAJOR `2,47`; MAD R `2,49`; MAD R MAJOR+ `2,55`; MAD R+ `2,133`; VXE R1 Pro `2,7`; VXE R1 `2,11`; VXE R1 `2,12`; VXE R1 Pro Max `2,27`; VXE R1 Pro Max `2,28`; VXE R1 Pro `2,125`; VXE R1 Pro Max `2,126`; VXE R1 `2,127`; ATK X1 Pro Max `2,39`; VXE R1 SE+ `2,31`; VXE R1 SE+ `2,32`; ATK A9 NB Ultra `2,115`; ATK F1 V3 Ultimate+ `1,62`; VXE R1 Ultra `2,114` |
| Recognised, read-only | 23 | ATK F1 Pro `2,36`; ATK F1 Pro Max `2,37`; ATK X1 Pro `2,38`; ATK Z1 Pro `2,40`; ATK Z1 Pro Max `2,41`; ATK F1 Ultimate `2,42`; ATK X1 Ultra `2,43`; ATK F1 Ultra `2,45`; ATK X1 Ultimate `2,46`; ATK F1 Extreme `2,50`; ATK Z1 Ultra `2,53`; ATK U2 Mini `2,64`; ATK U2 Ultimate `2,65`; ATK U2 Ultra `2,66`; ATK A9 Pro Max `2,85`; ATK A9 Ultra `2,87`; ATK A9 `2,99`; ATK U2 Pro Max `2,100`; VXE R1 SE `2,29`; VXE R1S+ `2,63`; VXE X3 `2,121`; VXE X3 Pro `2,122`; VXE X3 Turbo `2,123` |

Read-only detection is available through `atkctl caps --probe` on these local
profiles. The desktop Performance page remains unavailable for read-only
profiles, as it does for their other settings.

### Explicit HUB exclusions

| Protocol | Tier | Models |
| --- | --- | --- |
| V1 | Verified | VXE R1 NK `2,67` |
| V1 | Experimental | ATK A9 Plus NearLink `2,83` |
| V1 | Recognised | VXE V3 `2,72`; VXE V3 Pro `2,73` |
| V2 | Local profiles | ATK Dragonfly A9 Pro Max 2.0 `2,1`, `2,14`, `2,27`; ATK A9 Plus 3.0 `2,34`; VXE R1 SE+ HyperCore 26K `2,22`; VXE R2 SE NK `2,19`; VXE R1 NK `2,8` |

These 11 explicit exclusions are rejected before any probe or write.

### Not locally profiled

The HUB matrix has 163 feature candidate rows; 45 of them are local V1
candidates (the list above). Separately, 11 local profiles are explicitly
excluded. The remaining 118 HUB candidate rows have no local model profile: 93
Compx label-only rows and 25 Bitmouse rows. They are not exposed by this app.
The complete row-by-row list is in [the range matrix](ultra-range.csv); no HUB
name alone creates a local write codec.

## Independent vendor verification

The five module digests were checked again on 2026-12-20:

```text
001c4bd14cdd68622450aa1dd35527939802bf2d91a1bca48d30e1bb341e925a  filter-WLBxHWcC.js
22ea7d988484a1fd40b155e1b33073aa032af0c1953259a87f1d38b0cd866493  filter-Bb91Xg54.js
1977fa27b9042f8e8904fde865afed6ddb136939ef75613b8ffddbd59ed352eb  utils-Ci1u0yIL.js
0f1b3339f87d1de53902a33f3db23f52337e327e8e9475f1dc3b9fa4c1ffe929  useDevice-Bb8fueP-.js
4c907b06b03c875ae1387ded12d9c21716d557280b481c51282ecb122c0e0722  locales-DMhQyaHw.js
```

Running `docs/audit/ultra_range.py` against those files produced a byte-for-byte
identical copy of `docs/audit/ultra-range.csv`.

The relevant vendor implementation is as follows.

- The Compx command table maps `SetFarDistanceMode = 22` (`0x16`) and
  `GetFarDistanceMode = 23` (`0x17`). The base 16-byte frame has the data-length
  byte at offset 4 and the first data byte at offset 5. The Compx filter's
  getter reads the first data byte from command `0x17`. Its setter creates a
  frame with `dataValidLen = 10`, writes the state byte at the first data byte
  and sends command `0x16`.
- The HUB feature merge defaults `farDistance` to true when live support is
  absent and the model metadata does not explicitly set it false. Only
  `xyDpi` and `sensorAngle` receive live feature-support overrides. No
  `FarDistance` bit or identity-specific firmware minimum was found in the
  reviewed code.
- The UI displays the control unless the model metadata (`deviceFeatures`) is
  explicitly false; the second UI path has the same true fallback.
- The Bitmouse V2 driver has a separate `SetFarDistance = 27` command and reads
  decimal address 75 (`0x4b`) through `GetAddressData`; the B1 feature map has
  no range bit. It is not interchangeable with the V1 commands.

## Protocol read-only check

The normal lock was acquired, a full read-only refresh was performed, and the
feature probe used `_simple_command(0x17, attempts=1)`. The raw wire frames
were:

```text
request   08 17 00 00 00 00 00 00 00 00 00 00 00 00 00 00 36
reply     08 17 00 00 00 0a 00 00 00 00 00 00 00 00 00 00 2c
```

- Command `0x17`, status `0x00`, declared length `0x0a` (10), first data byte
  `0x00` (off), checksum `0x2c`.
- Target identity and active profile were re-read before and after. The
  identity was `2,54`, firmware `3.00`, profile 1.
- The probe read no settings other than the normal full refresh, and sent no
  setting-write or profile-switch request.

The normal refresh uses the HUB's `FarDistance` feature metadata. It is not
probed in startup, live, battery or hidden/tray read loops. The CLI performs it
only with `atkctl caps --probe`; the GTK Performance page requests it when that
page is opened.

## Controlled write check

The owner approved the enable → readback → HUB check → disable sequence, with
automatic restore. The test used the direct controller method under the normal
vendor lock and did not call `commit_settings()`. It sent only commands
`0x16` (setter) and `0x17` (getter); the raw range frames were:

```text
enable setter    08 16 00 00 00 0a 01 00 00 00 00 00 00 00 00 2c
enable ack       08 16 00 00 00 0a 01 00 00 00 00 00 00 00 00 2c
read back on     08 17 00 00 00 0a 01 00 00 00 00 00 00 00 00 2b
after close/open 08 17 00 00 00 0a 01 00 00 00 00 00 00 00 00 2b
restore setter   08 16 00 00 00 0a 00 00 00 00 00 00 00 00 00 2d
restore ack      08 16 00 00 00 0a 00 00 00 00 00 00 00 00 00 2d
restore readback 08 17 00 00 00 0a 00 00 00 00 00 00 00 00 00 2c
```

- The setter was acknowledged with a matching command/status/checksum frame.
  The getter returned `0x01` and then `0x00` as requested; both lengths were 10.
- The intended length was 10 and the nine remaining data bytes were zero. The
  decoder accepts only an explicit first byte of 0 or 1 and rejects a declared
  length of 0; zero padding alone is never read as off.
- While the wire value was on, the owner confirmed the ATK HUB UI also displayed
  Ultra Long Range Mode as on.
- Closing the HID session and reopening it (the same device and profile, without
  a reboot or power cycle) retained the on value. No profile save was called.
- The restore readback returned off. The current read at the end of the session
  was `2,54`, firmware `3.00`, profile 1, range off.
- **Persistence limit:** it was not tested across a device power cycle. The
  vendor path has no save command and the HID-session reopen retained the
  value; a power-cycle check remains a separate hardware step if that evidence is
  required for a release claim.

## Automated coverage

The code tests cover HUB flag false, default absence, label-only/anonymous
profiles, the V1/V2 `2,8` collision, all seven local V2 exclusions, wrong
framing and values, declared length 0, stale targets, receiver swaps, profile
changes, readback mismatch, the guard on recognized profiles, and the absence
of profile commits for both the probe and the setter. Automated tests use fake
transports; the hardware results above are the only physical-device evidence.

The GTK presentation is the **Wireless** card in the Performance page:
[demo screenshot](../screenshots/ultra-long-range.png). The screenshot uses
synthetic demo data and shows the switch on; it is not a capture of the tested
unit.

See the [performance impact assessment](ultra-long-range-performance.md) and the
[feature-parity matrix](../FEATURE_PARITY.md).
