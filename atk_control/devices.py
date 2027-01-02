"""Supported ATK/VXE mice, sensors and transport capabilities."""

from __future__ import annotations

from dataclasses import dataclass

from .protocol import (
    DEFAULT_DEBOUNCE_OPTIONS,
    DEFAULT_SLEEP_OPTIONS,
    POLLING_CODES,
    RECEIVER_CEILINGS,
    RECEIVER_NAMES,
    dpi_values,
    is_receiver_product,
)


@dataclass(frozen=True)
class Sensor:
    name: str
    family: str
    min_dpi: int
    max_dpi: int

    def options(self) -> list[int]:
        return dpi_values(self.min_dpi, self.max_dpi, self.family)


SENSORS: dict[str, Sensor] = {
    "PAW3395": Sensor("PAW3395", "step50", 100, 30000),
    "PAW3395SE": Sensor("PAW3395SE", "step50", 100, 18000),
    "PAW3950": Sensor("PAW3950", "step50", 50, 36000),
    "PAW3950Ultra": Sensor("PAW3950Ultra", "ultra", 10, 42000),
    "PAW3955MASTER": Sensor("PAW3955MASTER", "master6", 50, 40000),
    "PAW3955": Sensor("PAW3955", "step50", 50, 50000),
    "PAW3950DM": Sensor("PAW3950DM", "step50", 50, 36000),
    "PAW3395Ultra": Sensor("PAW3395Ultra", "step50", 100, 30000),
    "PAW3311": Sensor("PAW3311", "step50", 200, 15000),
    "PAW3315": Sensor("PAW3315", "step50", 200, 16000),
    "CORE26K": Sensor("CORE26K", "step50", 50, 26000),
}

UNKNOWN_SENSOR = Sensor("Unknown sensor", "step50", 50, 30000)

# Support levels.  Recognised entries are read-only; experimental entries are
# writable but have not been tested control-by-control on that exact model;
# verified entries carry the evidence in ``Model.evidence``.
SUPPORT_RECOGNISED = "recognised"
SUPPORT_EXPERIMENTAL = "experimental"
SUPPORT_VERIFIED = "verified"


@dataclass(frozen=True)
class Model:
    cid: int
    mid: int
    name: str
    brand: str
    sensor: str
    max_polling: int = 8000
    angle_supported: bool = True
    dpi_lighting: bool = True
    stage_colors: bool = True
    performance_mode: bool = False
    sensor_max: bool = False
    button_remap: bool = False
    bottom_button: bool = True
    # Some firmware exposes a narrower debounce list than the family default.
    # None keeps the shared V1/V2 options.
    debounce_options: tuple[int, ...] | None = None
    usb_ids: tuple[tuple[int, int], ...] = ()
    # Some firmware stores a factory-default button assignment as class 0
    # instead of the explicit class-1 value.  Read that back as the slot's
    # default action rather than "Custom / unsupported".
    normalizes_default_buttons: bool = False
    # How much evidence backs this entry.  One field drives the README, the UI
    # banner and the CLI, so the three cannot describe a model differently.
    support: str = SUPPORT_EXPERIMENTAL
    # Where that support came from: issue, firmware, links, date.  Required for
    # a verified entry, which a test enforces.
    evidence: str = ""
    # Some V2 identities need an exact USB match even for inspection.
    require_usb_match: bool = False
    short_config: bool = False
    lift_off_map: tuple[tuple[int, float], ...] | None = None

    @property
    def sensor_profile(self) -> Sensor:
        return SENSORS.get(self.sensor, UNKNOWN_SENSOR)

    @property
    def experimental(self) -> bool:
        """Legacy read-only alias; use ``read_only``.

        This is not the ``SUPPORT_EXPERIMENTAL`` level; it predates the
        support field and is kept for existing state/JSON callers.
        """
        return self.support == SUPPORT_RECOGNISED

    @property
    def read_only(self) -> bool:
        return self.support == SUPPORT_RECOGNISED

    @property
    def dpi_writable(self) -> bool:
        """DPI needs an identified sensor.

        An unknown codec round-trips through its own encoder, so read-back
        cannot catch a wrong one: the A9 Ultimate shipped writing every DPI
        value five times too low until its sensor was identified.
        """
        return self.sensor in SENSORS and self.sensor_profile.family != "master6"


# The MAD R family and common VXE R1 variants.  Values are deliberately
# conservative: a control appears only when the family is known to expose it.
MODELS: tuple[Model, ...] = (
    Model(2, 47, "MAD R MAJOR", "ATK", "PAW3950", 8000, bottom_button=False,
          usb_ids=((0x373B, 0x103E),)),
    Model(2, 49, "MAD R", "ATK", "PAW3395", 8000, bottom_button=False,
          usb_ids=((0x373B, 0x103F),)),
    Model(2, 54, "MAD R +", "ATK", "PAW3395", 8000, sensor_max=True,
          button_remap=True, bottom_button=False, usb_ids=((0x373B, 0x104B),),
          support=SUPPORT_VERIFIED,
          evidence="MAD 8K dongle 373b:1040, USB rev 2.15, every setting "
                   "written, read back and restored, 2026-11-04; USB cable "
                   "373b:104b, firmware 3.00, 16 reversible write/readback "
                   "checks and a USB reconnect round-trip, 2026-12-25 "
                   "(docs/PROTOCOL.md#mad-r)"),
    Model(2, 55, "MAD R MAJOR+", "ATK", "PAW3950", 8000, bottom_button=False,
          usb_ids=((0x373B, 0x104C),)),
    # ATK HUB 3.2.37 labels this identity "MAD R+"; the older local table
    # called it "MAD R". The sensor and bottom-button exclusion already agree.
    Model(2, 133, "MAD R+", "ATK", "PAW3950Ultra", 8000, bottom_button=False,
          usb_ids=((0x373B, 0x132B),)),
    Model(2, 7, "VXE R1 Pro", "VXE", "PAW3395", 8000),
    Model(2, 8, "VXE R1 Pro", "VXE", "PAW3395", 8000, sensor_max=True,
          button_remap=True, support=SUPPORT_VERIFIED,
          evidence="VXE 1K 3554:f58a and 4K 3554:f505 receivers, polling, DPI, "
                   "stage, colour, lift-off, debounce, sync, ripple, sleep, "
                   "performance and LED written, read back and restored, "
                   "2026-11-04 (docs/PROTOCOL.md#hardware-evidence)"),
    Model(2, 11, "VXE R1", "VXE", "PAW3395", 8000),
    Model(2, 12, "VXE R1", "VXE", "PAW3395", 8000),
    Model(2, 27, "VXE R1 Pro Max", "VXE", "PAW3395", 8000,
          usb_ids=((0x3554, 0xF58C),)),
    Model(2, 28, "VXE R1 Pro Max", "VXE", "PAW3395", 8000,
          usb_ids=((0x3554, 0xF58C),)),
    Model(2, 125, "VXE R1 Pro", "VXE", "PAW3950Ultra", 8000,
          usb_ids=((0x373B, 0x1272),)),
    Model(2, 126, "VXE R1 Pro Max", "VXE", "PAW3950Ultra", 8000,
          usb_ids=((0x373B, 0x1273),)),
    Model(2, 127, "VXE R1", "VXE", "PAW3950Ultra", 8000,
          usb_ids=((0x373B, 0x1271),)),
    Model(2, 39, "ATK X1 Pro Max", "ATK", "PAW3950", 8000,
          usb_ids=((0x373B, 0x1017),)),
    Model(2, 83, "ATK A9 Plus NearLink", "ATK", "PAW3395", 1000),
    # VXE R1 SE+ (CID/MID 2,31) at firmware 3.15 over its 1K receiver: a
    # complete 0xFF02 register set with four user DPI stages inside the
    # PAW3395SE 100-18,000 table (the retail specification agrees), standard
    # button records and a readable rotation row.  The 373b:1085 receiver is
    # shared with other VXE 1K mice, so the identity stays authoritative.
    Model(2, 31, "VXE R1 SE+", "VXE", "PAW3395SE", 1000, button_remap=True),
    # A second VXE R1 SE+ identity (CID/MID 2,32) reported in issue #29 on the
    # same 373b:1085 1K receiver, firmware 3.15.  Its complete register set
    # matches the 2,31 surface; the single DPI stage decodes as 1300 under the
    # PAW3395SE table.  The later owner-sequence feedback reported an
    # intermittent sensor-mode save error and did not include per-control
    # readback/persistence evidence; keep it experimental until that retest.
    Model(2, 32, "VXE R1 SE+", "VXE", "PAW3395SE", 1000, button_remap=True),
    # VXE R1 NK (NearLink, CID/MID 2,67) reported in issue #26: a separate
    # 0xFF02 revision behind the ATK NearLink Dongle (373b:10c9) and cable
    # (373b:10c7), not the 0xFF05 2,8 unit from issue #10.  The report reads
    # 1000 Hz, four stages (250/950/3100/4750), lift-off 1 mm, debounce 8 ms,
    # Motion Sync on, ripple/straight-line off, sleep 60 s, performance mode,
    # lighting/stage colours and no angle.  ATK HUB's model table identifies
    # 2,67 as a VXE R1 NK with PAW3395SE; the stage values fit that sensor.
    # The dongle is shared, so the identity is the key and no USB fallback is
    # attached.
    Model(2, 67, "VXE R1 NK", "VXE", "PAW3395SE", 1000,
          angle_supported=False, dpi_lighting=True, stage_colors=True,
          performance_mode=True, sensor_max=False, button_remap=True,
          bottom_button=True,
          support=SUPPORT_VERIFIED,
          evidence="VXE R1 NK (NearLink), firmware 1.27, cable 373b:10c7 and "
                   "receiver 373b:10c9; owner confirmed polling 500 -> 1000, "
                   "DPI stage change, button remap/reset and lighting "
                   "steady/off survived a reconnect, 2026-12-15 (issue #26)."),
    # The A9 Ultimate answers CID/MID 1,3: a different CID family from the
    # older 2,x mice, but on the same 0xff02 register layout.  The vendor
    # model table behind ATK HUB 3.2.28 lists 1,3 as an Ultimate-tier mouse
    # with a PAW3950Ultra (it calls that entry "ATK Ghost Ultimate"; the USB
    # product string says A9 Ultimate).  The unit's stage records agree: the
    # ultra encoding decodes 0x27/0x4f/0x9f/0x3f-0x44 as 400/800/1600/3200,
    # the usual factory ladder, while step-50 would read 2000-16000.
    Model(1, 3, "ATK A9 Ultimate", "ATK", "PAW3950Ultra", 8000,
          button_remap=True, usb_ids=((0x373B, 0x11B6),),
          support=SUPPORT_VERIFIED,
          evidence="ATK A9 Ultimate, firmware 3.03, wired 373b:11b6 and "
                   "8K dongle 373b:11d9; polling 8000 -> 4000 -> 8000 written, "
                   "read back and restored; 0.9.1 sensor/DPI and lift-off read "
                   "path confirmed; owner reported settings persisted across "
                   "reconnect on both links, 2026-11-16 (issue #11). "
                   "Lift-off code 6 observed, no scale write test."),
    # ATK HUB 3.2.37 maps 1,37 to the PAW3950Ultra 0xFF02 Tri-Mode variant.
    # The owner's 373b:11fe receiver report shows four ultra-encoded DPI
    # stages, the shared settings layout and six standard button records.
    # The vendor disables zero debounce and DPI RGB for this variant. Keep
    # lighting controls hidden until the hardware effect is verified.
    Model(1, 37, "ATK A9 Ultra Max 2.0 Tri-Mode", "ATK", "PAW3950Ultra", 8000,
          dpi_lighting=False, stage_colors=False, button_remap=True,
          debounce_options=(1, 2, 4, 8, 15, 20), support=SUPPORT_VERIFIED,
          evidence="Owner-tested on 373b:11fe 8K NANO receiver, firmware 3.03; "
                   "polling, DPI, stages, buttons and sensor settings read back "
                   "and restored; DPI survived a power cycle and its restoration "
                   "survived another, 2026-12-17 (docs/PROTOCOL.md#model-notes)."),
    # ATK A9 NB Ultra (CID/MID 2,115, firmware 2.10) over the 373b:11f4 8K
    # tower dongle.  The stage records decode under the PAW3950Ultra encoding
    # (400/800/1600/3200, not the 2000-16000 the step-50 table gives), and the
    # retail specification lists a PAW3950 Ultra.  Polling 1000 Hz, lift-off
    # level 6 (1.2 mm), debounce 1 ms, Motion Sync on, ripple off, sleep
    # 60 s, rotation off, lighting and the six standard button records.  No
    # performance mode.  The receiver is shared, so the identity is the key.
    Model(2, 115, "ATK A9 NB Ultra", "ATK", "PAW3950Ultra", 8000,
          button_remap=True, support=SUPPORT_EXPERIMENTAL),
    # ATK F1 V3 Ultimate+ (CID/MID 1,62) on the 373b:1278 8K dongle-L.  The
    # owner's raw report (issue #19, firmware 1.21) shows a complete 0xFF02
    # settings surface: polling 8000 Hz, five DPI stages, lift-off code 2,
    # debounce 4 ms, Motion Sync off, ripple on, sleep 60 s, rotation 0/on,
    # lighting and the standard button records.  The stage bytes (07/0f/1f/3f)
    # decode as 400/800/1600/3200 under the step-50 table, matching the
    # PAW3955 Master specification.  The 8K dongle is shared with other mice,
    # so no USB id is attached; the identity is the key.
    Model(1, 62, "ATK F1 V3 Ultimate+", "ATK", "PAW3955", 8000,
          button_remap=True, performance_mode=True,
          support=SUPPORT_EXPERIMENTAL),
    # ATK F1 Ultimate (CID/MID 2,42) over the 373b:1031 8K receiver (rev 2.15,
    # firmware 3.01).  Confirmed 44/44 reversible write/readback checks across
    # polling (up to 8000 Hz), all three sensor modes (Basic/Competitive/Max),
    # ultra DPI and X/Y split, stage switch/count, Motion Sync, ripple,
    # straight-line, debounce (0 ms supported), all 11 fine lift-off steps
    # (0.7-1.7 mm), sleep (60/120/600 s), rotation, Ultra Long Range Mode,
    # Forward button remap and profile switching, plus owner GUI verification
    # and dongle reconnect persistence.
    Model(2, 42, "ATK F1 Ultimate", "ATK", "PAW3950Ultra", 8000,
          dpi_lighting=False, stage_colors=False, performance_mode=True,
          sensor_max=True, button_remap=True, bottom_button=False,
          support=SUPPORT_VERIFIED,
          evidence="Owner-tested on 373b:1031 8K receiver (rev 2.15), "
                   "firmware 3.01; 44/44 reversible write/readback checks "
                   "(polling up to 8000 Hz, Basic/Competitive/Max sensor modes, "
                   "ultra DPI and X/Y split, stage switch/count, Motion Sync, "
                   "ripple, straight-line, debounce 0 ms, lift-off 0.7-1.7 mm, "
                   "sleep 60/120/600 s, rotation, Ultra Long Range Mode, "
                   "Forward button remap, profile 4->3->4) and GUI checklist "
                   "confirmed working including reconnect persistence, "
                   "2027-01-02 (docs/PROTOCOL.md#atk-f1-ultimate)."),
    Model(2, 114, "VXE R1 Ultra", "VXE", "PAW3395", 8000),
)

# Recognized from the ATK HUB device catalog (v3.2.27) but not validated on
# hardware by this project.  Keep these read-only: the catalog records the
# model/sensor, not proof that the unit uses the v1 16-byte transport or that
# every write is safe.  Promote a model into MODELS only after a report and a
# hardware test.  USB IDs are intentionally omitted for shared receivers; the
# mouse identity (CID/MID) is the reliable key.
EXPERIMENTAL_MODELS: tuple[Model, ...] = (
    # OpenMouse identifies the Compx variant and agrees on four-byte Ultra
    # stages. CID/MID 1,8 on Bitmouse is a different device (ZERO +).
    Model(1, 8, "ATK F1 Ultimate 2.0", "ATK", "PAW3950Ultra",
          bottom_button=False, dpi_lighting=False, stage_colors=False,
          support=SUPPORT_RECOGNISED),
    # A9 Mini+ only. The F1 V3's existing owner capture uses four-byte rows.
    Model(1, 52, "ATK A9 Mini+", "ATK", "PAW3955MASTER",
          dpi_lighting=False, stage_colors=False, support=SUPPORT_RECOGNISED),
    Model(2, 36, "ATK F1 Pro", "ATK", "PAW3950", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 37, "ATK F1 Pro Max", "ATK", "PAW3950", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 38, "ATK X1 Pro", "ATK", "PAW3950", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 40, "ATK Z1 Pro", "ATK", "PAW3950", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 41, "ATK Z1 Pro Max", "ATK", "PAW3950", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 43, "ATK X1 Ultra", "ATK", "PAW3950Ultra", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 45, "ATK F1 Ultra", "ATK", "PAW3950Ultra", 8000,
          bottom_button=False, stage_colors=False, support=SUPPORT_RECOGNISED),
    Model(2, 46, "ATK X1 Ultimate", "ATK", "PAW3950Ultra", 8000,
          bottom_button=False, support=SUPPORT_RECOGNISED),
    Model(2, 50, "ATK F1 Extreme", "ATK", "PAW3950Ultra", 8000,
          bottom_button=False, stage_colors=False, support=SUPPORT_RECOGNISED),
    Model(2, 53, "ATK Z1 Ultra", "ATK", "PAW3950Ultra", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 64, "ATK U2 Mini", "ATK", "PAW3950", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 65, "ATK U2 Ultimate", "ATK", "PAW3950Ultra", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 66, "ATK U2 Ultra", "ATK", "PAW3950", 8000, support=SUPPORT_RECOGNISED),
    Model(2, 85, "ATK A9 Pro Max", "ATK", "PAW3395Ultra", 1000,
          stage_colors=False, support=SUPPORT_RECOGNISED),
    Model(2, 87, "ATK A9 Ultra", "ATK", "PAW3950Ultra", 8000,
          stage_colors=False, support=SUPPORT_RECOGNISED),
    # Issue #33 confirms the FF02 identity and firmware, but contains no
    # settings rows. Use the HUB sensor for inspection only. Never match
    # by the shared 10c9 receiver or borrow the FF05 X1 SE codec.
    Model(2, 77, "ATK X1 SE NK", "ATK", "PAW3395SE", 1000,
          angle_supported=False, support=SUPPORT_RECOGNISED,
          evidence="Issue #33, receiver 373b:10c9, firmware 1.26. Identity and battery only."),
    Model(2, 99, "ATK A9", "ATK", "PAW3395SE", 1000,
          stage_colors=False, support=SUPPORT_RECOGNISED),
    Model(2, 100, "ATK U2 Pro Max", "ATK", "PAW3395Ultra", 8000,
          support=SUPPORT_RECOGNISED),
    Model(2, 29, "VXE R1 SE", "VXE", "PAW3395SE", 1000, support=SUPPORT_RECOGNISED),
    Model(2, 63, "VXE R1S+", "VXE", "PAW3311", 1000, support=SUPPORT_RECOGNISED),
    Model(2, 72, "VXE V3", "VXE", "PAW3311", 1000, support=SUPPORT_RECOGNISED),
    Model(2, 73, "VXE V3 Pro", "VXE", "PAW3395SE", 1000, support=SUPPORT_RECOGNISED),
    Model(2, 121, "VXE X3", "VXE", "PAW3315", 1000, support=SUPPORT_RECOGNISED),
    Model(2, 122, "VXE X3 Pro", "VXE", "PAW3395SE", 1000, support=SUPPORT_RECOGNISED),
    Model(2, 123, "VXE X3 Turbo", "VXE", "PAW3395SE", 1000, support=SUPPORT_RECOGNISED),
)

MODEL_BY_CIDMID: dict[tuple[int, int], Model] = {
    (m.cid, m.mid): m for m in MODELS + EXPERIMENTAL_MODELS
}
MODEL_BY_USB: dict[tuple[int, int], Model] = {}
for _model in MODELS + EXPERIMENTAL_MODELS:
    for _usb in _model.usb_ids:
        MODEL_BY_USB[_usb] = _model

# The A9 Pro Max 2.0 generation uses the 0xff05 protocol.  Its identity table
# overlaps CID/MID values used by older mice, so it must be looked up
# separately from the v1 table.
_FINE_LIFT_OFF = tuple((level, (level + 6) / 10) for level in range(1, 12))

V2_MODELS: tuple[Model, ...] = (
    Model(2, 1, "ATK Dragonfly A9 Pro Max 2.0", "ATK", "PAW3395Ultra", 8000,
          angle_supported=False, dpi_lighting=True, stage_colors=True,
          performance_mode=True, sensor_max=True, button_remap=True,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x11DC), (0x373B, 0x1264))),
    Model(2, 14, "ATK Dragonfly A9 Pro Max 2.0", "ATK", "PAW3950Ultra", 8000,
          angle_supported=False, dpi_lighting=True, stage_colors=True,
          performance_mode=True, sensor_max=True, button_remap=True,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x11DC), (0x373B, 0x1264))),
    Model(2, 27, "ATK Dragonfly A9 Pro Max 2.0", "ATK", "PAW3950DM", 8000,
          angle_supported=False, dpi_lighting=True, stage_colors=True,
          performance_mode=True, sensor_max=True, button_remap=True,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x11DC), (0x373B, 0x1264))),
    # ATK A9 Plus 3.0 (CID/MID 2,34) over the shared 373b:1216 1K receiver.
    # The owner's report (issue #17, firmware 1.0.20) shows a 0xFF05 config
    # block with polling 1000 Hz, debounce 8 ms, Motion Sync on, ripple off,
    # sleep 30 s and an unmapped lift-off level 6.  It has no angle, lighting,
    # stage colours or performance mode, and every button record is all-zero,
    # which this firmware uses for a slot's factory default.
    # The 0xFF05 model table in ATK HUB lists CID/MID 2,34 as "ATK A9 Plus
    # 3.0 NK" with a PAW3950Ultra; atk-hub-linux agrees.  The 0xFF04 table
    # reuses 2,34 for the VXE R1 Pro Max, so the transport and receiver
    # identity must not be mixed.  The owner confirmed DPI 1600 on stage 2
    # and persistence across a power cycle and both links on 2026-12-19.
    Model(2, 34, "ATK A9 Plus 3.0", "ATK", "PAW3950Ultra", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=False, sensor_max=False, button_remap=True,
          bottom_button=True,
          debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x1216), (0x373B, 0x1337)),
          normalizes_default_buttons=True,
          support=SUPPORT_VERIFIED,
          evidence="Issue #17 report, firmware 1.0.20, 1K receiver "
                   "373b:1216; owner confirmed polling, lift-off, debounce, "
                   "Motion Sync, ripple, sleep, profiles and buttons, "
                   "2026-12-12; DPI 1600 on stage 2 survived off/on and both "
                   "cable and receiver, 2026-12-19. ATK HUB offers debounce "
                   "1/2/4/8/15/20, with no 0 ms option."),
    # VXE R1 SE+ (HyperCore 26K), CID/MID 2,22, firmware 1.0.20.  This newer
    # 0xFF05 revision reports four stages (400/800/1600/2400), polling 1000 Hz,
    # debounce 4 ms, Motion Sync on, ripple off, sleep 30 s, performance mode
    # on, no rotation, no lighting or stage colours, and class-0 button
    # records.  The 26K sensor is already in SENSORS, and the 0xFF05 DPI block
    # stores values directly, so DPI writes use that range.
    Model(2, 22, "VXE R1 SE+ (HyperCore 26K)", "VXE", "CORE26K", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=False, button_remap=True,
          bottom_button=True,
          debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x12DC), (0x373B, 0x133F)),
          normalizes_default_buttons=True,
          support=SUPPORT_VERIFIED,
          evidence="VXE R1 SE+ (HyperCore 26K), firmware 1.0.20, receiver "
                   "373b:133f and cable 373b:12dc; owner confirmed polling, "
                   "DPI stages, profiles, buttons, sensor controls and battery, "
                   "with settings surviving a power cycle, 2026-12-16 "
                   "(issue #21)."),
    # VXE R2 SE NK (CID/MID 2,19) over the shared 373b:1216 1K receiver.
    # ATK HUB 3.2.37 labels this identity "VXE R2 SE NK" with a PAW3315; the
    # owner issue called it "VXE Dragonfly R2". The report is still missing,
    # so this remains recognition-only: no capability rows or writes.
    Model(2, 19, "VXE R2 SE NK", "VXE", "PAW3315", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=False, sensor_max=False, button_remap=False,
          bottom_button=True,
          usb_ids=((0x373B, 0x1216),),
          support=SUPPORT_RECOGNISED),
    # VXE R1 NK (NearLink) reuses CID/MID 2,8, which the v1 table maps to the
    # older wired VXE R1 Pro, but it speaks 0xff05.  Its receiver (373b:1216)
    # also answers for the A9 Plus, so the identity - never the USB id - picks
    # the model.  The firmware reports a factory default button as class 0 and
    # the mouse has no lighting, stage colours, rotation or performance-mode
    # hardware.
    Model(2, 8, "VXE R1 NK", "VXE", "PAW3395SE", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=False, sensor_max=False, button_remap=True,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x1216), (0x373B, 0x124C)),
          normalizes_default_buttons=True),
    # VXE R1 S NK (CID/MID 2,9, PAW3311) on the shared 1K receiver
    # (373b:1216) and its USB cable (373b:124d), reported in issue #36.
    # HUB rules out split-axis DPI, performance and rotation modes and a
    # 0 ms debounce.  The R1 NK V2 frame and class-0 default-button records
    # were exercised on both links.  Issue #36's full reversible-write run
    # passed on 2026-12-26, so this model is verified with its documented
    # limits.
    Model(2, 9, "VXE R1 S NK", "VXE", "PAW3311", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=False, sensor_max=False, button_remap=True,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x1216), (0x373B, 0x124D)),
          normalizes_default_buttons=True,
          support=SUPPORT_VERIFIED,
          evidence="Issue #36, firmware 1.0.12: 1K receiver 373b:1216 "
                   "(dongle 1.0.16) and USB cable 373b:124d, 2026-12-26; "
                   "polling, DPI, lift-off, debounce, sleep, Motion Sync, "
                   "ripple, straight-line, button 4, profile and active "
                   "stage written, read back and restored across power "
                   "cycles (docs/PROTOCOL.md#r1-s-nk-v2)"),
    # Read-only Bitmouse identities selected from the OpenMouse product
    # catalogue (revision da38edb) and the checked-in ATK HUB 3.2.37 data.
    # No local owner write run exists for these entries, so every feature is
    # read-only.  The exact USB product id must match: a shared receiver that
    # happens to report the same CID/MID must not select a different mouse.
    # Only ZERO has a captured fine scale. Leave other levels unmapped.
    Model(1, 1, "ATK ZERO", "ATK", "PAW3950Ultra", 8000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=True, button_remap=False,
          bottom_button=False,
          usb_ids=((0x373B, 0x1154), (0x373B, 0x1155)),
          require_usb_match=True, short_config=True, lift_off_map=_FINE_LIFT_OFF,
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse captured ATK ZERO config/DPI replies and "
                   "product entry 0x1154/0x1155 (revision da38edb); ATK HUB "
                   "3.2.37 agrees on CID/MID 1,1 and PAW3950Ultra. Read-only."),
    Model(1, 2, "ATK A9 Ultimate 3.0", "ATK", "PAW3950Ultra", 8000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=True, button_remap=False,
          bottom_button=True,
          usb_ids=((0x373B, 0x1211),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x1211, CID/MID 1,2 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "PAW3950Ultra. Read-only, no local capture."),
    Model(1, 3, "ATK Ghost Ultimate", "ATK", "PAW3950Ultra", 8000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=True, button_remap=False,
          bottom_button=True,
          usb_ids=((0x373B, 0x123A),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x123a, CID/MID 1,3 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "PAW3950Ultra. Read-only, no local capture."),
    Model(1, 4, "ATK A9 Mini +", "ATK", "PAW3955MASTER", 8000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=True, button_remap=False,
          bottom_button=True,
          usb_ids=((0x373B, 0x1251),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x1251, CID/MID 1,4 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "PAW3955MASTER. Read-only, no local capture."),
    Model(1, 8, "ATK ZERO +", "ATK", "PAW3955MASTER", 8000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=True, button_remap=False,
          bottom_button=False,
          usb_ids=((0x373B, 0x129E),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x129e, CID/MID 1,8 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "PAW3955MASTER. Distinct from the 0xFF02 F1 Ultimate 2.0. "
                   "Read-only."),
    Model(2, 4, "ATK A9 Plus NK", "ATK", "PAW3395Ultra", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=False, button_remap=False,
          bottom_button=True,
          usb_ids=((0x373B, 0x1224),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x1224, CID/MID 2,4 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "PAW3395Ultra. Read-only, no local capture."),
    Model(2, 13, "ATK A9 Plus NK", "ATK", "PAW3950Ultra", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=False, button_remap=False,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x1263),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x1263, CID/MID 2,13 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "PAW3950Ultra. Read-only, no local capture."),
    Model(2, 26, "ATK A9 Plus NK", "ATK", "PAW3950DM", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=False, button_remap=False,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x1300),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x1300, CID/MID 2,26 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "PAW3950DM. Read-only, no local capture."),
    Model(2, 29, "ATK A9 3.0 NK", "ATK", "CORE26K", 1000,
          angle_supported=False, dpi_lighting=False, stage_colors=False,
          performance_mode=True, sensor_max=False, button_remap=False,
          bottom_button=True, debounce_options=(1, 2, 4, 8, 15, 20),
          usb_ids=((0x373B, 0x1305),),
          require_usb_match=True, lift_off_map=(),
          support=SUPPORT_RECOGNISED,
          evidence="OpenMouse Bitmouse product 0x1305, CID/MID 2,29 "
                   "(revision da38edb); ATK HUB 3.2.37 agrees on name and "
                   "CORE26K. Distinct from the 0xFF02 VXE R1 SE. Read-only."),
)
V2_MODEL_BY_CIDMID: dict[tuple[int, int], Model] = {
    (model.cid, model.mid): model for model in V2_MODELS
}

@dataclass(frozen=True)
class Receiver:
    product_id: int
    name: str
    max_polling: int


def receiver_for(product_id: int, usb_name: str = "") -> Receiver | None:
    if not is_receiver_product(product_id, usb_name):
        return None
    name = RECEIVER_NAMES.get(product_id, usb_name or "Wireless receiver")
    if "vxe" in usb_name.lower() and product_id in (0x11A9, 0xF505, 0xF58D):
        name = "VXE 4K Dongle"
    return Receiver(
        product_id=product_id,
        name=name,
        max_polling=RECEIVER_CEILINGS.get(product_id, 1000),
    )


def v2_model_for(cid: int | None, mid: int | None,
                 vendor_id: int, product_id: int,
                 usb_name: str = "") -> Model | None:
    if cid is None or mid is None:
        # The dongle can be paired with another mouse.  Require the identity
        # command before enabling writes; the USB ID alone is not proof.
        return None
    model = V2_MODEL_BY_CIDMID.get((cid, mid))
    if model and model.require_usb_match and (vendor_id, product_id) not in model.usb_ids:
        return None
    return model


def model_for(cid: int | None, mid: int | None,
              vendor_id: int, product_id: int,
              usb_name: str = "") -> Model | None:
    if cid is not None or mid is not None:
        if cid is None or mid is None:
            return None
        return MODEL_BY_CIDMID.get((cid, mid))
    model = MODEL_BY_USB.get((vendor_id, product_id))
    if model is not None:
        return model
    return None


def fallback_name(usb_name: str) -> str:
    name = usb_name.strip() or "ATK/VXE Mouse"
    lowered = name.lower()
    for word in ("compx", "atk", "vxe"):
        if lowered.startswith(word):
            return name[len(word):].strip() or name.upper()
    return name




@dataclass
class Capabilities:
    name: str
    brand: str
    sensor: Sensor
    model: Model | None
    receiver: Receiver | None
    polling_rates: list[int]
    lift_off_choices: list[tuple[int, float]]
    debounce_options: list[int]
    sleep_options: list[int]
    dpi_lighting: bool
    stage_colors: bool
    angle: bool
    performance_mode: bool
    sensor_max: bool
    button_remap: bool
    profiles: bool
    bottom_button: bool
    dpi_options: list[int]
    link_ceiling: int = 1000

    def lift_off_mm(self, code: int | None) -> float | None:
        return next((mm for level, mm in self.lift_off_choices if level == code), None)


def capabilities_for(
    *,
    model: Model | None,
    receiver: Receiver | None,
    sensor_name: str | None = None,
    active_polling: int = 1000,
    debounce: int | None = None,
    sleep: int | None = None,
    usb_name: str = "",
) -> Capabilities:
    sensor = model.sensor_profile if model else SENSORS.get(sensor_name or "", UNKNOWN_SENSOR)
    if receiver is not None:
        ceiling = min(receiver.max_polling, model.max_polling if model else 8000)
    elif model is not None:
        # A wired link is 1 kHz unless the mouse itself reports a faster rate:
        # the A9 Ultimate answers 4000 Hz while plugged in.
        ceiling = min(model.max_polling, max(1000, active_polling))
    else:
        ceiling = 1000
    polling = [hz for _code, hz in POLLING_CODES if hz <= ceiling]

    # Only curated Compx models use HUB's SilenceHeightUltimate scale.
    # Bitmouse shares sensor names but uses a separate offset index.
    choices = [(1, 1.0), (2, 2.0)]
    if model and model.lift_off_map is not None:
        choices = list(model.lift_off_map)
    elif (model is not None and sensor.name in ("PAW3950Ultra", "PAW3955", "PAW3955MASTER")
            and MODEL_BY_CIDMID.get((model.cid, model.mid)) == model):
        choices = list(_FINE_LIFT_OFF)
    elif sensor.name in ("PAW3950", "PAW3950DM"):
        choices.insert(0, (3, 0.7))
    name = model.name if model else fallback_name(usb_name)
    brand = model.brand if model else ("VXE" if "vxe" in usb_name.lower() else "ATK")
    debounce_choices = model.debounce_options if model else None
    return Capabilities(
        name=name,
        brand=brand,
        sensor=sensor,
        model=model,
        receiver=receiver,
        polling_rates=polling,
        lift_off_choices=choices,
        debounce_options=list(DEFAULT_DEBOUNCE_OPTIONS if debounce_choices is None else debounce_choices),
        sleep_options=list(DEFAULT_SLEEP_OPTIONS),
        dpi_lighting=model.dpi_lighting if model else True,
        stage_colors=model.stage_colors if model else True,
        angle=model.angle_supported if model else True,
        performance_mode=model.performance_mode if model else False,
        sensor_max=model.sensor_max if model else False,
        button_remap=model.button_remap if model else False,
        profiles=True,
        bottom_button=model.bottom_button if model else True,
        dpi_options=sensor.options(),
        link_ceiling=ceiling,
    )


def default_capabilities() -> Capabilities:
    return capabilities_for(model=None, receiver=None)
