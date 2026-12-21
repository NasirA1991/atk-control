# ATK HUB feature-parity matrix

ATK Control implements only controls whose protocol and readback are understood
locally. This matrix compares the public ATK HUB Web driver with the local
0.10.0 client. It is a research and planning aid, not a promise that a feature
is available on every mouse.

Live check: **ATK HUB Web 3.2.37**, verified 2026-12-20. The Compx and Bitmouse
filter digests, the shared UI/utility modules and the generated identity
inventory are recorded in [the HUB research](audit/hub.md) and
[the inventory](audit/catalog.md). A newer driver has not been published.

Status terms:

- **Implemented and verified**: a write path exists and at least one owner
  hardware test covers that control on a named model; other models can differ.
- **Implemented, limited verification**: a write path exists and is tested with
  fake transports, but the control has not been checked across the applicable
  models or has a documented vendor/owner conflict.
- **Read-only discovery**: the app reads and displays the value but deliberately
  exposes no setter.
- **Safe read-only implementation possible**: the vendor exposes a read decoder
  and the local protocol can express it, but it is not implemented yet.
- **Vendor implementation identified**: HUB code or metadata exposes the
  feature, but its response/layout or local safety policy is not established.
- **Insufficient evidence**: a label or flag exists without a usable protocol
  interpretation; do not enable it.

## Applied in this review

- `2,133` now uses the HUB name **MAD R+** instead of the older local label
  **MAD R**; its sensor and bottom-button exclusion already matched HUB.
- `2,19` on Bitmouse V2 now displays **VXE R2 SE NK** and **PAW3315** from the
  HUB row (the owner issue called it Dragonfly R2). It remains **Read-only**:
  the owner report is still missing and no permission was added.
- The 0.10.0 review itself introduced no setter or hardware write command. The
  separately scoped Ultra Long Range Mode work is described below.

## Ultra Long Range Mode (feature branch)

- Implemented for local Compx V1 profiles through the shared capability
  resolver: 45 candidates (4 verified, 18 experimental, 23 recognised), five
  explicit HUB exclusions (`2,67`, `2,72`, `2,73`, `2,77`, `2,83`), and all seven local
  Bitmouse V2 profiles disabled.
- The read-only probe is opt-in (`atkctl caps --probe` or opening the GTK
  Performance page). It is absent from startup, live, battery and hidden/tray
  refresh loops.
- HUB's direct `SetFarDistanceMode` path is used without an inferred profile
  commit. The owner approved a controlled MAD R+ test that verified framing,
  acknowledgement, readback, the HUB display and HID-session persistence, then
  restored off. See the [hardware report](audit/ultra-long-range-hardware.md).
- Power-cycle persistence was not tested. Recognised profiles can be probed by
  CLI but remain read-only.

## Controls

| Feature | HUB evidence / applicable family | ATK Control status |
| --- | --- | --- |
| DPI stage management | Compx and Bitmouse write and readback; per-model stage limits | **Implemented and verified** on MAD R+ and other verified models; experimental/read-only models follow the resolver |
| Independent X/Y DPI | Compx sensor-derived `XyDpi`; Bitmouse flags | **Implemented and verified** where the sensor allows it. SE, 3311 and 3315 models stay linked; Bitmouse `2,8`, `2,19` and `2,22` are explicitly linked |
| DPI stage colours | Compx and Bitmouse RGB records; `DpiRgb` controls the lighting path | **Implemented and verified** where the local lighting/stage-colour rows are readable. `1,62` remains a documented HUB-versus-owner conflict |
| DPI indicator lighting | `DpiRgb`; reviewed LED exceptions | **Implemented, limited verification**; Compx `1,3`, `1,62` and Bitmouse `2,1` keep owner-tested paths despite HUB exclusions |
| Polling rate and receiver ceiling | Compx and Bitmouse rate codes; receiver ceilings | **Implemented and verified** on documented 1K/4K/8K links; no receiver-independent override |
| Sensor modes: Basic/Competitive | Shared sampling-mode row/command | **Implemented and verified** on applicable models |
| Competitive MAX | HUB `AthleticsMax` and mode 2; Compx `cordedMode` firmware gates | **Implemented, limited verification**. HUB's firmware-gate policy differs from local owner evidence for `2,8`; do not change without owner confirmation |
| Competitive MAX 13K | Mode 3 is readable; Bitmouse B1 has a 13K bit | **Read-only discovery**: mode 3 is shown as read-only; no setter |
| Motion Sync | Compx and Bitmouse configuration | **Implemented and verified** on applicable models |
| Ripple control | Compx configuration | **Implemented and verified** on applicable models |
| Straight-line correction | Compx configuration | **Implemented and verified** on applicable models |
| Sensor rotation | Compx angle/firmware gates; Bitmouse `SensorAngle` | **Implemented and verified** on Compx. Local Bitmouse profiles have no rotation; HUB explicitly disables it for the documented V2 identities |
| Lift-off distance | Compx and Bitmouse LOD row/configuration | **Implemented, limited verification**; unmapped levels are locked so their original value is not lost |
| Debounce | Compx and Bitmouse; `noZeroKeyDebounce` gate | **Implemented and verified** on documented models; the HUB zero-debounce exclusion is enforced |
| Sleep timer | Compx and Bitmouse configuration | **Implemented and verified** on applicable models |
| Wheel guard | Compx system row and firmware gates; Bitmouse `MouseBhop` | **Read-only discovery** on Compx; not exposed on Bitmouse. No setter |
| Reverse scrolling | Bitmouse B1 bit 2; command `0x27` | **Safe read-only implementation possible**; needs a real capture |
| DPI toggle | Compx system row; Bitmouse B1 bit 1 and config byte 17 | **Read-only discovery** on Compx and through the opt-in V2 `caps --probe` |
| Fast trigger enable bits | Compx system row and fast-trigger flags | **Read-only discovery** on Compx; the timing values are not read |
| Independent left/right button timing, button-response timing | Compx fast-trigger timing at `0x1B4C`; HUB fast-trigger paths | **Safe read-only implementation possible**; do not add a setter until a capture confirms the units and response |
| Sensor offset / V2 sensor-center point | Bitmouse B1 bit 4 and descriptor/`0x17` reads; Compx `SensorCenterPoint`/`V2` | **Vendor implementation identified**; layouts are not implemented locally |
| Dynamic sensitivity | Compx addresses `0x1B30`/`0x1B34`; HUB sensor/firmware gates | **Safe read-only implementation possible**; explicitly disabled for `2,134`/`2,135` |
| Glass mode | Bitmouse B1 bit 32 | **Vendor implementation identified**; exact sensor layout is unconfirmed |
| LOD 26 | Bitmouse B1 bit 64 | **Insufficient evidence**; the vendor label does not establish a distance or readback layout, so unknown lift-off levels stay locked |
| Turn around | Bitmouse B1 bit 16; command `0xBA` | **Safe read-only implementation possible**; needs a real capture |
| Frame sync | Bitmouse B1 bit 128; command `0xBE` | **Safe read-only implementation possible**; keep distinct from Motion Sync |
| Angle snapping | No separate local protocol; HUB exposes sensor rotation and straight-line controls | **Insufficient evidence** as a distinct control |
| Ultra Long Range Mode | HUB `FarDistance`; Compx commands `0x16`/`0x17`; Bitmouse memory 75 and command `0x1b` | **Implemented and verified** on MAD R+ (read, setter acknowledgement, readback, HUB display, restored off). Resolver covers 45 local V1 candidates; five explicit V1 exclusions and all seven local V2 profiles stay unavailable |
| Receiver lighting | HUB `noDongleRGB` metadata and receiver paths | **Vendor implementation identified**; no local receiver-lighting control |
| Battery and charging | Compx and Bitmouse battery/charging reads | **Implemented and verified** where the device reports values; unknown samples stay unknown |
| Button remapping and factory reset | Compx and Bitmouse button records; HUB button maps | **Implemented, limited verification**; the left-click lockout and restore-defaults paths are guarded, while macros and custom shortcut restoration are out of scope |
| Bottom button | HUB `BottomButton`; local six-record paths | **Implemented, limited verification**. Compx `1,62` has six records in the owner report but HUB disables the bottom button; the conservative HUB/owner conflict remains |
| Middle DPI button | HUB `middleDpiButton` on several read-only V3 profiles | **Vendor implementation identified**; no state read or setter |
| Profile management | Compx and Bitmouse profile commands; up to four local profiles | **Implemented, limited verification**; per-device profile count and HUB macro/profile management are not implemented |
| Mouse-specific lighting | Compx LED effects; Bitmouse lighting flags | **Implemented, limited verification**; model and sensor gates apply |
| Revision-specific receiver ceilings | HUB receiver and link metadata | **Implemented and verified** for the documented receiver ceilings |
| Electromagnetic switch / decoration lighting | HUB `ElectromagneticSwitch2`, `DecorationLight` metadata | **Vendor implementation identified**; no local decoder |
| Macros, firmware flashing, receiver pairing, export/import, factory reset | HUB features and metadata | **Vendor implementation identified, intentionally left to ATK HUB**; ATK Control does not expose them |

## Protocol and inventory scope

- The 57 local profiles all match a HUB Compx or Bitmouse CID/MID. There are
  231 named HUB identities, including 174 additional read-only names. The 23
  generic `Mouse` rows and auxiliary upgrade data are not new identities.
- HUB's Compx filters use FF04 (usage page `65284`). ATK Control's V1 transport
  uses the FF02 report-8 collection, so an FF04 name is not proof that a V1
  device is reachable. The local V2 transport uses FF05.
- Separate HUB providers for Waizowl, Holtek, Hechi and Evision NearLink devices
  are outside the current protocol support and are not activated by catalog
  names.
- HUB fetches mutable `mouse-upgrade.json`, `mouse-endurance-v2.json` and
  `axon-type.json` resources. They matched the embedded fallbacks on
  2026-12-20, but bypass the pinned filter digests. Treat future vendor gate
  changes as evidence to review, not as automatic local permissions.
- The live filters also carry read-only metadata not yet imported:
  `noShowPower` (truthful battery-display policy is unclear),
  `isNearlink` (connection label), and `identifyByCidMid` (identity-first
  matching, already a local invariant). None requires a new write path.

## What is safe to add next

The next read-only candidates, in order, are:

1. Bitmouse angle, reverse-scrolling, frame-sync, turn-around and separate V2
   far-distance reads, behind an opt-in probe with a real response fixture.
2. Compx fast-trigger timing, sensor-center and dynamic-sensitivity reads,
   scoped to identities whose flags and firmware permit them.
3. Import of additional read-only HUB metadata (`isNearlink`,
   `identifyByCidMid`, and the meaning of `noShowPower`) only when it has a
   clear user-facing purpose.
4. Promotion of additional local codecs only after a raw report, owner test,
   readback and persistence evidence. A HUB name or flag alone is never enough.

No setter for the remaining missing features above is justified by the current evidence.
Keep the resolver's read-only boundary and the existing target/profile checks
in place while these reads are investigated.

## Sources

- [ATK HUB research and protocol notes](audit/hub.md)
- [HUB inventory](audit/catalog.md) and [generator](audit/hub_catalog.py)
- [Capability rules](CAPABILITIES.md)
- [Protocol evidence](PROTOCOL.md)
- [Hardware verification](TESTING.md)
