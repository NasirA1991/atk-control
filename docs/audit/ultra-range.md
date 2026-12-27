# Ultra Long Range Mode in ATK HUB

Reviewed 2026-12-20 against ATK HUB Web 3.2.37 and ATK Control 0.10.0
(`6389c71`). [Search the complete model matrix](ultra-range.csv) by name,
then match **protocol, CID and MID**. The USB column identifies a HUB filter.
A wireless receiver can have a different ID.

**Start with the MAD R+ V1 (2,54), in read-only diagnostics.** The owner
reports seeing the option in HUB. The vendor code agrees. No hardware state
or write has been verified in this review. The running client held the
receiver lock, so the probe stopped before sending a command.

> **Implementation follow-up (2026-12-20).** The feature was subsequently
> implemented on the Compx V1 path. The MAD R+ read-only probe and an
> owner-approved write/readback/HUB/restore check are recorded in
> [implementation and hardware verification](ultra-long-range-hardware.md);
> timing and background-read checks are in the
> [performance assessment](ultra-long-range-performance.md). The original
> research text below is retained as the vendor-evidence record.

## Which mice qualify?

| Vendor family | Named candidates | Explicitly excluded | Anonymous filters |
| --- | ---: | ---: | ---: |
| Compx V1 | 138 | 23 | 6 |
| Bitmouse V2 | 25 | 45 | 17 |
| Total | 163 | 68 | 23 |

The 231 named rows are variants, including repeated retail names. **All 163
candidates inherit a default.** No named row explicitly enables this feature.
The only explicit positive is an anonymous Bitmouse filter (2,37). Keep all
23 anonymous filters out of product matching, including that one. The CSV's
`local_model_tier` describes the whole mouse. Even a verified mouse needs
separate range-mode evidence. The feature flag describes availability, never
the current switch position.

### MAD R family

| HUB model | V1 CID,MID | Sensor | Local model tier | Range evidence |
| --- | --- | --- | --- | --- |
| MAD R MAJOR | 2,47 | PAW3950 | Experimental | HUB default |
| MAD R | 2,49 | PAW3395 | Experimental | HUB default |
| MAD R + | 2,54 | PAW3395 | Verified | HUB default and owner UI observation |
| MAD R MAJOR+ | 2,55 | PAW3950 | Experimental | HUB default |
| MAD R+ | 2,133 | PAW3950Ultra | Experimental | HUB default |

The [previous hardware review](confirmed-edits-review-0.10.md) identified
the owner's 2,54 mouse on firmware 3.00 via receiver `373b:1040`. HUB lists
`373b:104b` for the mouse. Do not transfer the result to 2,133 by name.

### Priorities across the catalog

- Four verified V1 profiles are candidates. Start with MAD R+ (2,54),
  then recruit owners of A9 Ultimate (1,3), A9 Ultra Max 2.0 Tri-Mode
  (1,37) and VXE R1 Pro (2,8). Another 18 candidates are experimental
  V1 profiles, including R1 SE+ (2,31 and 2,32).
- The remaining 141 candidates comprise 23 recognised V1 profiles and 118
  label-only identities. Preserve their current restrictions. All 25 named
  V2 candidates are label-only, including ATK ZERO and A9 Ultimate 3.0.
- Exclude five local V1 variants (2,67 / 2,72 / 2,73 / 2,77 / 2,83) and **all seven**
  local V2 variants (2,1 / 2,8 / 2,14 / 2,19 / 2,22 / 2,27 / 2,34).
  For example V1 2,8 is R1 Pro while V2 2,8 is R1 NK. V2 R1 SE+ (2,22)
  is also excluded. A family name, sensor or NearLink suffix cannot replace
  the full lookup key.

## Vendor evidence

The [live entry point](https://hub.atk.pro/) linked to [build 3.2.37](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/index-CeuIjAiS.js)
during review. The following modules were fetched and checked against the
local copies. Only static code and data were inspected.

- [English text](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/locales-DMhQyaHw.js)
  maps `farDistance` to Ultra Long Range Mode. ATK describes a trade-off
  between long-distance wireless performance and battery life. This is
  independent of sensor lift-off height.
- [Feature merge](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/utils-Ci1u0yIL.js)
  gives a model's explicit false priority. Otherwise it uses live support,
  then the model flag, then the default (`farDistance: true`).
  The [parameter UI](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/useDevice-Bb8fueP-.js)
  consults resolved support, then metadata, then true. A second UI path
  consults metadata with the same fallback. The switch shows selected for
  value 1. No dedicated minimum firmware threshold was found in these paths.
- [Compx controller](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/filter-WLBxHWcC.js)
  uses `GetFarDistanceMode` (23, `0x17`) and reads the first data byte.
  `SetFarDistanceMode` (22, `0x16`) declares ten data bytes. The version
  feature fields do not advertise range support. HUB uses FF04 filters
  while the local V1 transport uses FF02, so validate the reply framing.
- [Bitmouse controller](https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static/filter-Bb91Xg54.js)
  reads one status byte at decimal 75 (`0x4b`) via `_getFarDistance`.
  The setter is command 27 (`0x1b`). The B1 feature map has no range bit.
  **Never reuse V1 commands on V2**. V2 command `0x16` changes debounce
  and `0x17` is a memory read. Setter IDs are reference information only.

## Implementation handoff

1. Keep the CSV out of runtime code. Use the existing
   [catalog](../../atk_control/hub_data.py) and [resolver](../../atk_control/capabilities.py).
   Require a supported transport, matching identity and local profile.
   Reject `vendor_flags.get("FarDistance") is False` before any probe.
   Missing data alone grants no access. Keep unknown, excluded, observed off
   and observed on distinct. Clear observations on identity or profile change.
2. Extend the existing V2-only `atkctl caps --probe` deliberately, initially
   only for the V1 pilot. Avoid extra reads in startup, battery or tray loops.
   Under the normal lock, verify identity and active profile before and after.
   In [protocol.py](../../atk_control/protocol.py), evaluate
   `_simple_command(0x17, attempts=1)` on the pilot. After checksum,
   command and success checks, validate payload length (`reply[4]`, 1–10)
   and inspect `reply[5]` in the stripped report. Record actual length
   before tightening the decoder. Accept only 0 or 1 provisionally. A timeout,
   invalid checksum, missing byte, unexpected value or stale target must
   leave state unknown. Do not infer off from zero padding.
3. Keep V2 disabled until there is an eligible local profile and capture.
   Later evaluate `read_memory(75, 1)` with address and length checks.
   Do not conflate adjacent sensor mode (74) or lighting (76) with range.
4. Test both flag states, default absence, anonymous and label-only rows,
   protocol collisions (2,8), same-name variants, malformed and delayed
   replies, receiver swaps, profile changes and unchanged polling traffic.
   Assert no setting writes or profile switches. Use synthetic fixtures
   until real captures exist and clearly label them.
5. Compare a sanitized read with the owner's HUB display on the same device,
   firmware, link and profile. Record both states only with owner permission
   for any physical change. Before considering a write, establish exact
   framing, acknowledgement, scope (mouse, receiver or profile), readback,
   persistence after reconnect and restoration. Never infer a profile-save
   cycle from another setting. Keep writes disabled until independently
   verified. Use the same resolver in CLI, diagnostics, controller and GUI.

## Reproduce the matrix

From the repository root on the research branch, run the following commands.
The [generator](ultra_range.py) reuses the [pinned inventory parser](hub_catalog.py),
checks module digests, and cross-checks all named rows with the local HUB table.
It neither executes vendor JavaScript nor opens HID devices.

```bash
set -eu
d=$(mktemp -d)
base=https://bpcdn.atkgear.com/hub-v3/production/3.2.37/static
for f in filter-WLBxHWcC.js filter-Bb91Xg54.js utils-Ci1u0yIL.js useDevice-Bb8fueP-.js locales-DMhQyaHw.js
do
    curl -fsSL "$base/$f" -o "$d/$f"
done
PYTHONPATH=. python3 docs/audit/ultra_range.py "$d" > "$d/matrix.csv"
diff -u docs/audit/ultra-range.csv "$d/matrix.csv"
```
