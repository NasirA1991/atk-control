"""High-level COMPX mouse controller built on the 0x55 EEPROM transport."""

from __future__ import annotations

import copy
import functools
import logging
import time
from dataclasses import replace

from . import capabilities, devices, protocol
from .protocol import (
    ADDR_ADVANCED,
    ADDR_ANGLE,
    ADDR_DPI_BASE,
    ADDR_DPI_LIGHT,
    ADDR_LIFT_OFF,
    ADDR_SENSOR_MODE,
    ADDR_STAGE_COLOR_BASE,
    ADDR_SYSTEM,
    CompxTransport,
    DeviceInfo,
    DeviceNotFound,
    ProtocolError,
    V2Transport,
    decode_pair,
    pack_dpi_stage,
    pack_pair,
    pack_rgb,
    unpack_dpi_stage,
    unpack_rgb,
)
from .state import Button, MouseState

logger = logging.getLogger(__name__)

BUTTON_ADDRESSES = (0x0060, 0x0068, 0x0070)
BUTTON_NAMES = ("Left", "Right", "Middle", "Back", "Forward", "Bottom")


def button_address(index: int) -> int:
    """Physical register address for a button slot, independent of read success."""
    if not 0 <= index < len(BUTTON_NAMES):
        raise ValueError("button index out of range")
    return BUTTON_ADDRESSES[index // 2] + (index % 2) * 4


def _same_range_observation_target(previous: MouseState, state: MouseState) -> bool:
    """Whether two snapshots describe the same mouse, bank and link."""
    fields = (
        "vendor_id", "product_id", "cid", "mid", "protocol", "firmware",
        "usb_bcd", "profile", "via_receiver", "wired", "receiver_pid",
        "receiver_name", "rf_id",
    )
    return all(getattr(previous, field) == getattr(state, field) for field in fields)


BUTTON_CLASS_LABELS = {
    0x00: "Disabled",
    0x01: "Mouse button",
    0x02: "DPI control",
    0x03: "Horizontal scroll",
    0x04: "Fire key",
    0x05: "Shortcut",
    0x06: "Macro",
    0x07: "Polling rate",
    0x08: "Lighting",
    0x09: "Profile",
    0x0A: "DPI lock",
    0x0B: "Wheel",
}
MOUSE_ACTION_LABELS = {
    0x00: "Disabled",
    0x01: "Left click",
    0x02: "Right click",
    0x04: "Middle click",
    0x08: "Back",
    0x10: "Forward",
}
DPI_ACTION_LABELS = {0x01: "DPI cycle", 0x02: "DPI up", 0x03: "DPI down"}

# Button actions that are shared across the ATK/VXE mouse family.  These are
# the safe, well-understood assignments; macro/shortcut classes are read-only.
BUTTON_ACTIONS: dict[str, tuple[int, int, int, str]] = {
    "left": (0x01, 0x01, 0x00, "Left click"),
    "right": (0x01, 0x02, 0x00, "Right click"),
    "middle": (0x01, 0x04, 0x00, "Middle click"),
    "back": (0x01, 0x08, 0x00, "Back"),
    "forward": (0x01, 0x10, 0x00, "Forward"),
    "dpi_cycle": (0x02, 0x01, 0x00, "DPI cycle"),
    "dpi_up": (0x02, 0x02, 0x00, "DPI up"),
    "dpi_down": (0x02, 0x03, 0x00, "DPI down"),
    "disabled": (0x00, 0x00, 0x00, "Disabled"),
}
BUTTON_ACTION_ORDER = (
    "left", "right", "middle", "back", "forward",
    "dpi_cycle", "dpi_up", "dpi_down", "disabled",
)
DEFAULT_BUTTON_ACTIONS = (
    "left", "right", "middle", "back", "forward", "dpi_cycle",
)
LOD_MM_BY_CODE = {1: 1.0, 2: 2.0, 3: 0.7}
PROFILE_CONFIRM_ATTEMPTS = 2
PROFILE_CONFIRM_DELAY = 0.05
SENSOR_MODE_CONFIRM_ATTEMPTS = 2
SENSOR_MODE_CONFIRM_DELAY = 0.05
IDENTITY_RETRY_SECONDS = 10.0


def button_action_key(key_class: int, value1: int, value2: int) -> str:
    for key, (cls, v1, v2, _label) in BUTTON_ACTIONS.items():
        if (cls, v1, v2) == (key_class, value1, value2):
            return key
    return ""


def decode_button_action(key_class: int, value1: int, value2: int) -> str:
    if key_class == 0x00:
        return "Disabled"
    if key_class == 0x01:
        return MOUSE_ACTION_LABELS.get(value1, f"Mouse 0x{value1:02x}")
    if key_class == 0x02:
        return DPI_ACTION_LABELS.get(value1, "DPI control")
    label = BUTTON_CLASS_LABELS.get(key_class, f"Action 0x{key_class:02x}")
    return f"{label} (0x{value1:02x}, 0x{value2:02x})"


def pack_button_record(key_class: int, value1: int, value2: int) -> bytes:
    total = (key_class + value1 + value2) & 0xFF
    return bytes((key_class & 0xFF, value1 & 0xFF, value2 & 0xFF,
                  (0x55 - total) & 0xFF))


class StaleSession(ProtocolError):
    """A queued edit no longer has a confirmed device and profile."""


class PersistenceUncertain(ProtocolError):
    """A write was applied, but its saved state could not be confirmed."""


class LeftClickLockout(ProtocolError):
    """The requested remap would leave no button on Left click."""


def removes_last_left_click(buttons, index: int, action: str) -> bool:
    """True when mapping ``index`` to ``action`` drops the only Left click.

    Only a change away from Left click on the last button that has it counts.
    A mouse whose current map already has no Left click (a macro on button 1,
    say) is not blocked from other edits.
    """
    if action == "left" or not 0 <= index < len(buttons):
        return False
    if buttons[index].action_id != "left":
        return False
    return not any(
        button.action_id == "left"
        for other, button in enumerate(buttons)
        if other != index
    )


LEFT_CLICK_LOCKOUT_MESSAGE = (
    "This would leave no button on Left click, and you could lose the ability "
    "to click. Map another button to Left click first, or confirm the change "
    "(atkctl: --force). Recover with `atkctl button 1 left` or `atkctl buttons-reset`."
)


def lod_mm(code: int | None) -> float | None:
    if code is None:
        return None
    return LOD_MM_BY_CODE.get(code)


class Controller:
    """One open configuration session.

    A controller is intentionally not thread-safe: a worker thread owns it.
    """

    def __init__(self, info: DeviceInfo, debug: bool = False) -> None:
        self.info = info
        self.transport = CompxTransport(
            info.path, debug=debug, lock_scope=f"vendor-{info.vendor_id:x}"
        )
        self.state = MouseState(
            vendor_id=info.vendor_id,
            product_id=info.product_id,
            usb_name=info.product_name,
            usb_bcd=protocol.format_bcd(info.bcd_device),
        )
        self.model: devices.Model | None = None
        self.receiver: devices.Receiver | None = None
        self.caps: devices.Capabilities = devices.default_capabilities()
        self.read_only = True
        # Some receivers never answer command 0x03.  Remember consecutive
        # failures so the live poll stops paying for three timeouts each time.
        self._online_misses = 0
        self._receiver_retry_at = 0.0

    # -- lifecycle ---------------------------------------------------------
    def open(self) -> MouseState:
        self.transport.open()
        try:
            return self.read_full()
        except Exception:
            self.transport.close()
            raise

    def close(self) -> None:
        self.transport.close()

    @property
    def path(self) -> str:
        return self.info.path

    @property
    def is_receiver(self) -> bool:
        return self.info.is_receiver

    # -- reads -------------------------------------------------------------
    def _read_optional(self, addr: int, length: int, attempts: int = 1) -> bytes | None:
        try:
            return self._read_with_retries(addr, length, attempts)
        except ProtocolError:
            return None

    def _read_with_retries(self, addr: int, length: int, attempts: int = 2) -> bytes:
        last: Exception | None = None
        for _ in range(max(1, attempts)):
            try:
                return self.transport.read_eeprom(addr, length)
            except DeviceNotFound:
                raise
            except ProtocolError as exc:
                last = exc
                time.sleep(0.03)
        if last is None:
            raise ProtocolError("the mouse did not answer")
        raise last

    def _identify(self) -> tuple[int | None, int | None, str]:
        cid = mid = None
        last: Exception | None = None
        # The transport retries each command three times already, and the worker
        # retries the whole connect, so one call here is enough.  Looping three
        # times on top of that cost 5.4 s on a sleeping mouse.
        try:
            cid, mid = self.transport.read_identity()
        except ProtocolError as exc:
            last = exc
        if cid is None and self.model is not None:
            # The model is already known, so this is a dropped poll, not a new
            # device.  Returning None here used to downgrade the mouse to an
            # unknown, read-only model and misread its DPI encoding.
            raise ProtocolError("The mouse stopped answering its identity command") from last
        if cid is None and self.receiver is not None:
            sleep_hint = (
                "The receiver answered, but the paired mouse did not. "
                "Turn the mouse on or move it, then retry."
            )
            raise ProtocolError(sleep_hint) from last
        firmware = ""
        # Query the firmware only after the mouse has answered the identity
        # command.  Both the 8K and 4K receivers return 0x12 once awake.
        if cid is not None:
            try:
                firmware = self.transport.read_firmware(attempts=2)
            except ProtocolError:
                pass
        return cid, mid, firmware

    def _read_system_extras(self, state: MouseState, system: bytes) -> None:
        capabilities.system_extras(state, system)

    def _observe_system(self, state: MouseState, system: bytes) -> None:
        self._read_system_extras(state, system)
        state.polling_observed = (len(system) >= 2 and
                                  decode_pair(*system[:2]) in protocol.POLLING_FROM_CODE)
        count = decode_pair(*system[2:4]) if len(system) >= 4 else None
        active = decode_pair(*system[4:6]) if len(system) >= 6 else None
        state.stages_observed = (count is not None and active is not None
                                 and 0 <= active < count <= 8 and count == len(state.stages)
                                 and active == state.active_stage)

    def _decode_system(self, system: bytes) -> tuple[int, int, int]:
        rate_code = system[0] if system else 0
        polling = protocol.POLLING_FROM_CODE.get(rate_code, self.state.polling_rate)
        stage_count = 1
        active = 0
        if len(system) >= 4:
            count = decode_pair(system[2], system[3])
            if count is not None:
                stage_count = max(1, min(8, count))
        if len(system) >= 6:
            active_value = decode_pair(system[4], system[5])
            if active_value is not None:
                active = max(0, min(stage_count - 1, active_value))
        return polling, stage_count, active

    def _read_stages(self, count: int) -> list[tuple[int, int]]:
        family = self.caps.sensor.family
        stages: list[tuple[int, int]] = []
        for index in range(max(1, min(count, 8))):
            if family == "master6":
                raw = self._read_with_retries(protocol.ADDR_MASTER_DPI_BASE + index * 6, 6)
                stage = protocol.unpack_master_dpi_stage(raw)
                sensor = self.caps.sensor
                if stage is None or not all(sensor.min_dpi <= dpi <= sensor.max_dpi for dpi in stage):
                    raise ProtocolError(f"Invalid Master DPI stage {index + 1}")
            else:
                raw = self._read_with_retries(ADDR_DPI_BASE + index * 4, 4)
                stage = unpack_dpi_stage(raw, family)
            if stage is None:
                raise ProtocolError(f"DPI stage {index + 1} failed its checksum")
            stages.append(stage)
        return stages

    def _read_colors(self, count: int) -> list[str]:
        colors: list[str] = []
        groups: dict[int, bytes | None] = {}
        for index in range(max(1, min(count, 8))):
            group_address = ADDR_STAGE_COLOR_BASE + (index // 2) * 8
            if group_address not in groups:
                groups[group_address] = self._read_optional(group_address, 8)
            raw = groups[group_address]
            if raw is None:
                return []
            color = unpack_rgb(raw[(index % 2) * 4:(index % 2) * 4 + 4])
            if color is None:
                return []
            colors.append(color)
        return colors

    def _read_advanced(self) -> dict[str, int | bool | None]:
        raw = self._read_optional(ADDR_ADVANCED, 10)
        result: dict[str, int | bool | None] = {
            "debounce": None,
            "motion_sync": None,
            "sleep_seconds": None,
            "straight_line": None,
            "ripple": None,
        }
        if raw is None or len(raw) < 10:
            return result
        debounce = decode_pair(raw[0], raw[1])
        if debounce is not None:
            result["debounce"] = debounce
        motion = decode_pair(raw[2], raw[3])
        if motion is not None and motion in (0, 1):
            result["motion_sync"] = bool(motion)
        sleep_units = decode_pair(raw[4], raw[5])
        if sleep_units is not None and sleep_units > 0:
            result["sleep_seconds"] = sleep_units * protocol.SLEEP_STEP_SECONDS
        straight = decode_pair(raw[6], raw[7])
        if straight is not None and straight in (0, 1):
            result["straight_line"] = bool(straight)
        ripple = decode_pair(raw[8], raw[9])
        if ripple is not None and ripple in (0, 1):
            result["ripple"] = bool(ripple)
        return result

    def _read_angle(self) -> tuple[int | None, bool | None]:
        raw = self._read_optional(ADDR_ANGLE, 4)
        if raw is None or len(raw) < 4:
            return None, None
        angle = decode_pair(raw[0], raw[1])
        enabled = decode_pair(raw[2], raw[3])
        if angle is None or enabled is None or enabled not in (0, 1):
            return None, None
        signed = angle - 0x100 if angle > 0x7F else angle
        if not -30 <= signed <= 30:
            return None, None
        return signed, bool(enabled)

    def _decode_sensor_mode(self, raw: bytes | None) -> int | None:
        if raw is None or len(raw) != 6:
            return None
        enabled = decode_pair(*raw[:2])
        delay = decode_pair(*raw[2:4])
        mode = decode_pair(*raw[4:6])
        # HUB stores sleep enable and delay here, not a fixed signature.
        # The zero-delay layout was captured on MAD R+ firmware 3.00.
        if enabled not in (0, 1) or delay is None or mode not in (0, 1, 2, 3):
            return None
        if delay == 6 or (enabled == delay == 0 and self.model == devices.MODEL_BY_CIDMID[2, 54]):
            return mode
        return None

    def _read_sensor_mode(self) -> int | None:
        return self._decode_sensor_mode(self._read_optional(ADDR_SENSOR_MODE, 6))

    def _confirm_sensor_mode(self, expected: int) -> int | None:
        """Read back a sensor-mode change without repeating the write."""
        last: int | None = None
        for attempt in range(SENSOR_MODE_CONFIRM_ATTEMPTS):
            if attempt:
                _check_receiver(self)
            mode = self._read_sensor_mode()
            if mode is not None:
                last = mode
            if mode == expected:
                return mode
            if attempt + 1 < SENSOR_MODE_CONFIRM_ATTEMPTS:
                time.sleep(SENSOR_MODE_CONFIRM_DELAY)
        return last

    def _read_lighting(self) -> tuple[int | None, int | None, int | None]:
        raw = self._read_optional(ADDR_DPI_LIGHT, 8)
        if raw is None or len(raw) < 8:
            return None, None, None
        effect = 0 if raw[0:2] == b"\x00\x00" else decode_pair(raw[0], raw[1])
        brightness_raw = 0 if raw[2:4] == b"\x00\x00" else decode_pair(raw[2], raw[3])
        speed = decode_pair(raw[4], raw[5])
        enabled = 0 if raw[6:8] == b"\x00\x00" else decode_pair(raw[6], raw[7])
        if effect is None or brightness_raw is None or speed is None or enabled is None:
            return None, None, None
        if effect not in (0, 1, 2) or enabled not in (0, 1):
            return None, None, None
        mode = 0 if effect == 0 or enabled == 0 else (2 if effect == 2 else 1)
        brightness = 0 if brightness_raw <= 0x10 else (1 if brightness_raw <= 0x80 else 2)
        speed_index = 0
        if speed >= 5:
            speed_index = 2
        elif speed >= 3:
            speed_index = 1
        return mode, brightness, speed_index

    def _read_profile_strict(self) -> int | None:
        profile = self.transport.read_profile()
        if profile is None:
            return None
        return profile + 1

    def _read_profile(self) -> int | None:
        try:
            return self._read_profile_strict()
        except ProtocolError:
            return None

    def _confirmed_layout(self) -> tuple[int, int]:
        """Verify the live stage count and active stage before a layout write."""
        system = self.transport.read_eeprom(ADDR_SYSTEM, 10)
        if len(system) < 6:
            raise ProtocolError("Incomplete system row; cannot verify the DPI stage layout")
        count = decode_pair(system[2], system[3])
        if count is None:
            raise ProtocolError("The mouse did not report a valid DPI stage count")
        active = decode_pair(system[4], system[5])
        if active is None:
            raise ProtocolError("The mouse did not report a valid active DPI stage")
        _check_target(self)
        if count != self.state.stage_count:
            raise StaleSession(
                "DPI stage layout changed. Refresh before editing stages."
            )
        if active >= count:
            raise ProtocolError("The active DPI stage is outside the reported layout")
        return count, active

    def _confirm_profile(self) -> int | None:
        """Retry an incomplete profile read, never a profile switch.

        A valid but different bank is returned immediately for the caller to
        classify as stale.  The receiver identity is checked again before a
        retry so a transient read can never confirm another mouse.
        """
        for attempt in range(PROFILE_CONFIRM_ATTEMPTS):
            if attempt:
                _check_receiver(self)
            try:
                profile = self._read_profile_strict()
            except (ProtocolError, OSError):
                profile = None
            if profile is not None:
                return profile
            if attempt + 1 < PROFILE_CONFIRM_ATTEMPTS:
                time.sleep(PROFILE_CONFIRM_DELAY)
        return None

    def _read_buttons(self, include_bottom: bool = True) -> list[Button]:
        """Return all button slots without collapsing unreadable records.

        Button writes use the physical slot index.  Dropping a corrupt record
        would shift every later button and make a remap land on the wrong
        physical button, so invalid records become disabled placeholders.
        """
        buttons: list[Button] = []
        for group_index, address in enumerate(BUTTON_ADDRESSES):
            raw = self._read_optional(address, 8)
            for slot in range(2):
                index = group_index * 2 + slot
                if index >= len(BUTTON_NAMES):
                    continue
                if index == 5 and not include_bottom:
                    continue
                if raw is None or len(raw) < 8:
                    buttons.append(Button(
                        name=BUTTON_NAMES[index],
                        action="Unreadable",
                        readable=False,
                    ))
                    continue
                record = raw[slot * 4:(slot + 1) * 4]
                key_class, value1, value2, check = record
                valid = (key_class + value1 + value2 + check) & 0xFF == 0x55
                if not valid:
                    buttons.append(Button(
                        name=BUTTON_NAMES[index],
                        action="Unreadable",
                        raw=" ".join(f"{byte:02x}" for byte in record),
                        readable=False,
                    ))
                    continue
                buttons.append(
                    Button(
                        name=BUTTON_NAMES[index],
                        action=decode_button_action(key_class, value1, value2),
                        raw=" ".join(f"{byte:02x}" for byte in record),
                        action_id=button_action_key(key_class, value1, value2),
                    )
                )
        return buttons

    def _read_receiver(self, *, full: bool = False) -> dict | None:
        if not self.info.is_receiver:
            return None
        if self._online_misses >= 3 and (not full or time.monotonic() < self._receiver_retry_at):
            return None
        info = self.transport.receiver_online()
        self._online_misses = 0 if info is not None else self._online_misses + 1
        if self._online_misses >= 3:
            # Retry only on an existing full refresh, never on every live poll.
            self._receiver_retry_at = time.monotonic() + 60
        return info

    def online_status(self) -> bool | None:
        """Cheap receiver-only liveness check (does not read the mouse)."""
        if not self.info.is_receiver:
            return True
        info = self._read_receiver()
        if not isinstance(info, dict) or "online" not in info:
            return None
        return bool(info["online"])

    def read_full(self) -> MouseState:
        """Read identity and all readable settings.  Missing optional rows are OK."""
        self.receiver = devices.receiver_for(self.info.product_id, self.info.product_name)
        previous = self.state
        # Invalidate the session before I/O without changing a published snapshot.
        self.state = self.state.without_feature_access()
        cid, mid, firmware = self._identify()
        # Scope the fixed-offset RF decoder to the observed V1 pairing.
        # The worker also uses this transport for its pre-switch recheck.
        self.transport.fixed_status_rf = (
            self.info.protocol == "v1" and self.info.vendor_id == 0x373B
            and self.info.product_id == 0x1040 and self.info.bcd_device == "0215"
            and (cid, mid) == (2, 54)
        )
        self.model = (devices.model_for(cid, mid, self.info.vendor_id, self.info.product_id)
                      if cid is not None and mid is not None else None)
        # Use the identified sensor's DPI family while decoding stages.  The
        # conservative default would decode a PAW3950 Ultra stage incorrectly.
        self.caps = devices.capabilities_for(
            model=self.model,
            receiver=self.receiver,
            sensor_name=self.model.sensor if self.model else None,
            usb_name=self.info.product_name,
        )

        # Bracket the settings reads so a bank switch cannot publish a
        # mixture of rows from two profiles.
        before = self._read_profile() if self.model else None
        # A read-only inspection profile must preserve working telemetry
        # even when a new firmware does not implement these settings rows.
        inspect_only = bool(self.model and self.model.read_only and (cid, mid) in ((2, 77), (1, 8), (1, 52)))
        system = (self._read_with_retries(ADDR_SYSTEM, 10) if self.model and not inspect_only
                  else self._read_optional(ADDR_SYSTEM, 10) or b"")
        polling, count, active = self._decode_system(system)
        try:
            stages = self._read_stages(count) if self.model and system else []
        except DeviceNotFound:
            raise
        except ProtocolError:
            if not inspect_only:
                raise
            stages = []
        if self.model is not None:
            model_name = self.model.name
        elif self.info.is_receiver:
            # The USB product is the receiver, not the paired mouse.
            model_name = "Unknown ATK/VXE mouse"
        else:
            model_name = devices.fallback_name(self.info.product_name)
        state = MouseState(
            vendor_id=self.info.vendor_id,
            product_id=self.info.product_id,
            usb_name=self.info.product_name,
            cid=cid,
            mid=mid,
            model_name=model_name,
            brand=self.model.brand if self.model else ("VXE" if "vxe" in self.info.product_name.lower() else "ATK"),
            sensor=self.model.sensor if self.model else "Unknown sensor",
            firmware=firmware,
            usb_bcd=protocol.format_bcd(self.info.bcd_device),
            via_receiver=self.info.is_receiver,
            receiver_name=self.receiver.name if self.receiver else "",
            receiver_pid=self.receiver.product_id if self.receiver else None,
            wired=not self.info.is_receiver,
            dpi=stages[active][0] if stages else 0,
            dpi_y=stages[active][1] if stages else 0,
            stages=stages,
            active_stage=active,
            stage_count=count,
            polling_rate=polling,
        )

        try:
            battery = self.transport.read_battery()
            percent = battery.get("percent")
            charging = battery.get("charging")
            voltage = battery.get("millivolts")
            if (
                isinstance(percent, int)
                and isinstance(charging, bool)
                and protocol.battery_is_plausible(percent, charging)
            ):
                state.battery = percent
                state.charging = charging
            else:
                state.battery = None
                state.charging = None
            state.voltage_mv = voltage if isinstance(voltage, int) else None
        except ProtocolError:
            pass

        capabilities.identify(state, self.model)
        if not self.info.supported or self.info.protocol != state.protocol:
            state.read_only = True
        self._observe_system(state, system)
        if self.model is None or (inspect_only and not (state.polling_observed and state.stages_observed)):
            state.telemetry_only = True
            state.stages = []
            state.stages_observed = False
            _check_receiver(self, state)
            self.state = state
            self.read_only = True
            self.caps = capabilities.resolve(state, self.model, self.receiver)
            return state
        advanced = self._read_advanced()
        state.debounce_ms = advanced["debounce"] if isinstance(advanced["debounce"], int) else None
        state.motion_sync = advanced["motion_sync"] if isinstance(advanced["motion_sync"], bool) else None
        state.sleep_seconds = advanced["sleep_seconds"] if isinstance(advanced["sleep_seconds"], int) else None
        state.straight_line = advanced["straight_line"] if isinstance(advanced["straight_line"], bool) else None
        state.ripple_control = advanced["ripple"] if isinstance(advanced["ripple"], bool) else None

        lift = self._read_optional(ADDR_LIFT_OFF, 2)
        if lift is not None and len(lift) >= 2:
            code = decode_pair(lift[0], lift[1])
            if code is not None:
                state.lod_code = code
                state.lod_mm = self.caps.lift_off_mm(code)

        angle, angle_enabled = self._read_angle()
        if angle is not None and self.model is not None and self.model.angle_supported:
            state.angle_degrees = angle
            state.angle_enabled = angle_enabled

        sensor_mode = self._read_sensor_mode()
        if sensor_mode is not None:
            state.sensor_mode = sensor_mode
            state.performance_mode = sensor_mode != 0

        led_mode, led_brightness, led_speed = self._read_lighting()
        if led_mode is not None:
            state.led_mode = led_mode
            state.led_brightness = led_brightness
            state.led_speed = led_speed

        colors = self._read_colors(count)
        if colors:
            state.stage_colors = colors

        state.buttons = self._read_buttons(self.caps.bottom_button and state.vendor_flags.get("BottomButton", True))

        receiver_info = self._read_receiver(full=True)
        if receiver_info is not None:
            state.receiver_online = bool(receiver_info["online"])
            state.rf_id = receiver_info["rf_id"]

        if state.via_receiver and state.receiver_online is None:
            # Older receivers do not implement command 0x03; the fact that the
            # mouse answered means the link is up.
            state.receiver_online = True

        state.profile = self._read_profile()
        if before != state.profile:
            raise StaleSession("Profile changed during refresh")
        _check_receiver(self, state)
        if (previous.ultra_long_range_checked
                and _same_range_observation_target(previous, state)):
            state.ultra_long_range = previous.ultra_long_range
            state.ultra_long_range_checked = True
            state.ultra_long_range_reply_length = previous.ultra_long_range_reply_length
        self.state = state
        self.caps = capabilities.resolve(state, self.model, self.receiver)
        self.read_only = state.read_only
        return state

    def read_live(self) -> MouseState:
        """Cheap poll used between full refreshes."""
        if not self.state.feature_access:
            return self.read_full()
        previous = self.state
        state = replace(self.state)
        try:
            battery = self.transport.read_battery()
            percent = battery.get("percent")
            charging = battery.get("charging")
            voltage = battery.get("millivolts")
            if (
                isinstance(percent, int)
                and isinstance(charging, bool)
                and protocol.battery_is_plausible(percent, charging)
            ):
                state.battery = percent
                state.charging = charging
            else:
                state.battery = None
                state.charging = None
            state.voltage_mv = voltage if isinstance(voltage, int) else None
        except ProtocolError:
            pass
        system = self._read_optional(ADDR_SYSTEM, 10)
        if system is not None:
            polling, count, active = self._decode_system(system)
            state.polling_rate = polling
            if self.model and (count != state.stage_count or active != state.active_stage):
                try:
                    stages = self._read_stages(count)
                    state.stages = stages
                    state.stage_count = count
                    state.active_stage = active
                    state.dpi, state.dpi_y = stages[active]
                except ProtocolError:
                    pass
        self._observe_system(state, system or b"")
        receiver_info = self._read_receiver()
        if receiver_info is not None:
            state.receiver_online = bool(receiver_info["online"])
            state.rf_id = receiver_info["rf_id"]
        elif self._online_misses >= 3:
            # The receiver stopped confirming its pairing.  Do not carry a
            # previous token forward as if it still described this mouse.
            state.rf_id = ""
        if self.model and self._read_profile() != state.profile:
            return self.read_full()
        _check_receiver(self, state)
        if not _same_range_observation_target(previous, state):
            state.ultra_long_range = None
            state.ultra_long_range_checked = False
            state.ultra_long_range_reply_length = None
        self.state = state
        self.caps = capabilities.resolve(state, self.model, self.receiver)
        return state

    def probe_features(self, *, strict: bool = True) -> bool:
        """Read the reviewed V1 Ultra Long Range state without changing it."""
        state = self.state
        allowed, reason = capabilities.ultra_long_range_availability(state, self.model)
        if not allowed:
            raise ProtocolError(f"Ultra Long Range Mode is unavailable: {reason}")
        if (not self.info.supported or self.info.protocol != "v1"
                or self.model is None or state.telemetry_only
                or not state.feature_access or state.receiver_online is False
                or state.vendor_id not in protocol.SUPPORTED_VIDS):
            raise ProtocolError("Ultra Long Range Mode requires a known, online V1 device")
        _check_target(self)
        try:
            try:
                enabled, reply_length = self.transport.read_far_distance()
            except (ProtocolError, OSError):
                self.state = replace(
                    state,
                    feature_access={},
                    feature_reasons={},
                    ultra_long_range=None,
                    ultra_long_range_checked=True,
                    ultra_long_range_reply_length=None,
                )
                self.caps = capabilities.resolve(
                    self.state, self.model, self.receiver
                )
                if strict:
                    raise
                return False
            _check_target(self)
        except StaleSession:
            self.state = self.state.without_feature_access()
            self.caps = capabilities.resolve(self.state, self.model, self.receiver)
            raise
        self.state = replace(
            state,
            ultra_long_range=enabled,
            ultra_long_range_checked=True,
            ultra_long_range_reply_length=reply_length,
        )
        self.caps = capabilities.resolve(self.state, self.model, self.receiver)
        return True

    def collect_raw_registers(self, start: int = 0x0000, end: int = 0x00C0,
                              chunk: int = 10) -> dict[int, bytes | None]:
        """Read the vendor register window for a sanitized support report.

        This is read-only and only used when the user explicitly asks for a
        report.  Failures are recorded per chunk rather than aborting.
        """
        result: dict[int, bytes | None] = {}
        for address in range(start, end + 1, chunk):
            length = min(chunk, end - address + 1)
            try:
                result[address] = self.transport.read_eeprom(address, length)
            except ProtocolError:
                result[address] = None
        return result

    # -- writes ------------------------------------------------------------
    def _require(self, condition: bool, message: str) -> None:
        if not condition:
            raise ProtocolError(message)

    def _require_dpi_writable(self) -> None:
        """Refuse DPI writes while the sensor codec is unverified.

        The declared sensor selects the DPI encoding, so an unidentified
        sensor means a read-back can confirm a value that the mouse stored
        five times too low (0.9.1).
        """
        model = self.model
        if model is not None and not model.dpi_writable:
            raise ProtocolError(
                f"DPI writes are disabled until the sensor is identified "
                f"({model.name} reports \"{model.sensor}\")"
            )

    def set_polling(self, hertz: int) -> int:
        if hertz not in self.caps.polling_rates:
            raise ProtocolError(f"{hertz} Hz is not available on this link")
        code = protocol.POLLING_TO_CODE.get(hertz)
        self._require(code is not None, f"Unknown polling rate {hertz} Hz")
        if code is None:
            raise ProtocolError(f"Unknown polling rate {hertz} Hz")
        # Only the polling field belongs to this write. Sending a read-modify-
        # write of the whole system row can overwrite a stage change made by
        # the mouse or another utility in between the read and the write.
        self.transport.write_eeprom(ADDR_SYSTEM, pack_pair(code))
        time.sleep(0.12)
        confirmed = self.transport.read_eeprom(ADDR_SYSTEM, 10)
        code = decode_pair(*confirmed[:2]) if len(confirmed) >= 2 else None
        actual = protocol.POLLING_FROM_CODE.get(code) if code is not None else None
        self._require(actual == hertz, f"The mouse kept {actual or 'an unknown'} Hz")
        self.state.polling_rate = hertz
        return hertz

    def set_active_stage(self, index: int) -> int:
        self._require(0 <= index < self.state.stage_count, "DPI stage out of range")
        self.transport.write_eeprom(ADDR_SYSTEM + 4, pack_pair(index))
        time.sleep(0.05)
        system = self.transport.read_eeprom(ADDR_SYSTEM, 10)
        actual = decode_pair(system[4], system[5])
        self._require(actual == index, f"The mouse kept DPI stage {(actual or 0) + 1}")
        self.state.active_stage = index
        self.state.dpi, self.state.dpi_y = self.state.stages[index]
        return index

    def set_active_stage_dpi(self, x: int, y: int | None = None) -> tuple[int, int]:
        """Set the resolution of whichever stage the mouse reports active now."""
        system = self.transport.read_eeprom(ADDR_SYSTEM, 10)
        active = decode_pair(system[4], system[5])
        if active is None:
            raise ProtocolError("The mouse did not report its active DPI stage")
        self._require(
            0 <= active < self.state.stage_count,
            "The mouse reported an active DPI stage outside the known stage range",
        )
        self.state.active_stage = active
        self.state.dpi, self.state.dpi_y = self.state.stages[active]
        # After a button-driven stage change the firmware can need a moment
        # before accepting a DPI write to the newly active stage.  Retry the
        # verified write; never fall back to the cached stage.
        last_error: ProtocolError | None = None
        for attempt in range(3):
            try:
                return self.set_stage_dpi(active, x, y)
            except StaleSession:
                raise
            except ProtocolError as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(0.15)
        if last_error is None:
            raise ProtocolError("The mouse did not retain the DPI settings")
        raise last_error

    def set_stage_dpi(self, index: int, x: int, y: int | None = None) -> tuple[int, int]:
        self._require_dpi_writable()
        self._require(0 <= index < self.state.stage_count, "DPI stage out of range")
        y = x if y is None else y
        restriction = capabilities.dpi_restriction(self.state, self.caps, x, y)
        if restriction:
            raise ProtocolError(restriction)
        family = self.caps.sensor.family
        packed = pack_dpi_stage(x, y, family)
        address = ADDR_DPI_BASE + index * 4
        self.transport.write_eeprom(address, packed)
        time.sleep(0.03)
        confirmed = unpack_dpi_stage(self.transport.read_eeprom(address, 4), family)
        self._require(confirmed is not None, "The mouse returned an invalid DPI stage")
        if confirmed is None:
            raise ProtocolError("the mouse returned an invalid DPI stage")
        self._require(confirmed == (x, y), f"The mouse kept {confirmed[0]}×{confirmed[1]} DPI")
        self.state.stages[index] = confirmed
        if index == self.state.active_stage:
            self.state.dpi, self.state.dpi_y = confirmed
        return confirmed

    def set_stage_color(self, index: int, color: str) -> str:
        self._require_dpi_writable()
        self._require(self.caps.stage_colors, "This mouse does not expose stage colours")
        self._require(0 <= index < self.state.stage_count, "DPI stage out of range")
        normalized = f"#{color.strip().lstrip('#').lower()}"
        packed = pack_rgb(normalized)
        self._require(packed is not None, "Colour must be #rrggbb")
        if packed is None:
            raise ProtocolError("Colour must be #rrggbb")
        group_address = ADDR_STAGE_COLOR_BASE + (index // 2) * 8
        group = bytearray(self.transport.read_eeprom(group_address, 8))
        self._require(len(group) == 8, "Incomplete stage colour group")
        group[(index % 2) * 4:(index % 2) * 4 + 4] = packed
        _check_target(self)
        self.transport.write_eeprom(group_address, bytes(group))
        time.sleep(0.03)
        confirmed_raw = self.transport.read_eeprom(group_address, 8)
        confirmed = unpack_rgb(confirmed_raw[(index % 2) * 4:(index % 2) * 4 + 4])
        self._require(confirmed == normalized, f"The mouse kept {confirmed or 'an invalid colour'}")
        while len(self.state.stage_colors) < self.state.stage_count:
            self.state.stage_colors.append("#ffffff")
        self.state.stage_colors[index] = confirmed or normalized
        return confirmed or normalized

    def set_lift_off_code(self, code: int) -> int:
        allowed = [item[0] for item in self.caps.lift_off_choices]
        self._require(code in allowed, "That lift-off value is not available")
        self.transport.write_eeprom(ADDR_LIFT_OFF, pack_pair(code))
        time.sleep(0.03)
        raw = self.transport.read_eeprom(ADDR_LIFT_OFF, 2)
        self._require(len(raw) == 2, "Incomplete lift-off readback")
        actual = decode_pair(raw[0], raw[1])
        self._require(actual == code, "The mouse did not retain the lift-off setting")
        self.state.lod_code = code
        self.state.lod_mm = self.caps.lift_off_mm(code)
        return code

    def _write_advanced_pair(self, offset: int, value: int, label: str) -> int:
        block = bytearray(self.transport.read_eeprom(ADDR_ADVANCED, 10))
        self._require(len(block) == 10, "Incomplete advanced settings row")
        block[offset:offset + 2] = pack_pair(value)
        _check_target(self)
        self.transport.write_eeprom(ADDR_ADVANCED, bytes(block))
        time.sleep(0.04)
        confirmed = self.transport.read_eeprom(ADDR_ADVANCED, 10)
        actual = decode_pair(confirmed[offset], confirmed[offset + 1])
        self._require(actual == value, f"The mouse did not retain {label}")
        return value

    def set_debounce(self, milliseconds: int) -> int:
        self._require(milliseconds in self.caps.debounce_options, "Unsupported debounce value")
        self._write_advanced_pair(0, milliseconds, "the debounce setting")
        self.state.debounce_ms = milliseconds
        return milliseconds

    def set_motion_sync(self, enabled: bool) -> bool:
        self._write_advanced_pair(2, 1 if enabled else 0, "Motion Sync")
        self.state.motion_sync = enabled
        return enabled

    def set_sleep(self, seconds: int) -> int:
        self._require(seconds in self.caps.sleep_options, "Unsupported sleep timer")
        units = round(seconds / protocol.SLEEP_STEP_SECONDS)
        self._write_advanced_pair(4, units, "the sleep timer")
        self.state.sleep_seconds = seconds
        return seconds

    def set_straight_line(self, enabled: bool) -> bool:
        self._write_advanced_pair(6, 1 if enabled else 0, "straight-line correction")
        self.state.straight_line = enabled
        return enabled

    def set_ripple(self, enabled: bool) -> bool:
        self._write_advanced_pair(8, 1 if enabled else 0, "ripple control")
        self.state.ripple_control = enabled
        return enabled

    def set_angle(self, degrees: int, enabled: bool) -> tuple[int, bool]:
        self._require(self.state.supports_angle, "This mouse does not expose sensor rotation")
        self._require(-30 <= degrees <= 30, "Sensor angle must be between -30 and 30")
        angle = degrees & 0xFF
        switch = 1 if enabled else 0
        payload = pack_pair(angle) + pack_pair(switch)
        self.transport.write_eeprom(ADDR_ANGLE, payload)
        time.sleep(0.03)
        confirmed, confirmed_enabled = self._read_angle()
        self._require(
            confirmed == degrees and confirmed_enabled == enabled,
            "The mouse did not retain the sensor rotation",
        )
        self.state.angle_degrees = degrees
        self.state.angle_enabled = enabled
        return degrees, enabled

    def set_sensor_mode(self, mode: int) -> int:
        self._require(self.state.supports_performance_mode, "Sensor sampling mode is not exposed")
        self._require(mode in (0, 1, 2), "Sensor mode must be Basic, Competitive or Competitive MAX")
        if mode >= 2:
            self._require(
                self.state.supports_sensor_max,
                "Competitive MAX has not been verified for this model; use ATK HUB for it",
            )
        row = bytearray(self.transport.read_eeprom(ADDR_SENSOR_MODE, 6))
        self._require(self._decode_sensor_mode(bytes(row)) is not None, "Invalid sensor mode row")
        row[4:6] = pack_pair(mode)
        _check_target(self)
        self.transport.write_eeprom(ADDR_SENSOR_MODE, bytes(row))
        time.sleep(0.04)
        confirmed = self._confirm_sensor_mode(mode)
        self._require(confirmed == mode, "The mouse did not retain the sensor sampling mode")
        self.state.sensor_mode = mode
        self.state.performance_mode = mode != 0
        return mode

    def set_performance_mode(self, enabled: bool) -> bool:
        mode = self.set_sensor_mode(1 if enabled else 0)
        return mode != 0

    def set_ultra_long_range(self, enabled: bool) -> bool:
        self._require(
            self.state.ultra_long_range is not None,
            "Ultra Long Range Mode has not been read",
        )
        self._require(
            self.state.vendor_flags.get("FarDistance", True) is not False,
            "HUB excludes Ultra Long Range Mode on this model",
        )
        value = bool(enabled)
        self.transport.set_far_distance(value)
        time.sleep(0.04)
        confirmed, reply_length = self.transport.read_far_distance()
        self._require(
            confirmed == value,
            "The mouse did not retain Ultra Long Range Mode",
        )
        self.state = replace(
            self.state,
            ultra_long_range=confirmed,
            ultra_long_range_checked=True,
            ultra_long_range_reply_length=reply_length,
        )
        return confirmed

    def set_button_action(self, index: int, action: str, force: bool = False) -> str:
        self._require(
            self.state.supports_button_remap,
            "Button remapping has not been verified for this model",
        )
        self._require(0 <= index < len(BUTTON_NAMES), "Button index out of range")
        self._require(action in BUTTON_ACTIONS, "Unsupported button action")
        if index == 5 and not self.caps.bottom_button:
            raise ProtocolError("This mouse has no bottom button")
        if not self.state.buttons:
            raise ProtocolError("Button assignments are not readable on this mouse")
        self.state.buttons = self._read_buttons(self.caps.bottom_button)
        if index < len(self.state.buttons) and not self.state.buttons[index].readable:
            raise ProtocolError(
                f"The {BUTTON_NAMES[index]} button record is unreadable; "
                "restore defaults before remapping it"
            )
        if index >= len(self.state.buttons):
            raise ProtocolError("Button record is unreadable")
        if not force and removes_last_left_click(self.state.buttons, index, action):
            raise LeftClickLockout(LEFT_CLICK_LOCKOUT_MESSAGE)
        key_class, value1, value2, label = BUTTON_ACTIONS[action]
        address = button_address(index)
        packed = pack_button_record(key_class, value1, value2)
        _check_target(self)
        self.transport.write_eeprom(address, packed)
        time.sleep(0.04)
        confirmed = self.transport.read_eeprom(address, 4)
        self._require(confirmed == packed, "The mouse did not retain the button assignment")
        updated = list(self.state.buttons)
        if index < len(updated):
            old = updated[index]
            updated[index] = Button(
                name=old.name, action=label, raw=" ".join(f"{b:02x}" for b in packed),
                action_id=action,
            )
            self.state.buttons = updated
        return label

    def reset_buttons(self) -> None:
        self._require(
            self.state.supports_button_remap,
            "Button remapping has not been verified for this model",
        )
        self._require(bool(self.state.buttons), "Button assignments are not readable on this mouse")
        indices = list(range(len(self.state.buttons)))
        snapshot = []
        for index in indices:
            address = button_address(index)
            raw = self.transport.read_eeprom(address, 4)
            self._require(len(raw) == 4, "Incomplete button snapshot")
            snapshot.append((address, raw))
        applied = 0
        try:
            for index, action in enumerate(DEFAULT_BUTTON_ACTIONS):
                if index not in indices:
                    continue
                key_class, value1, value2, _label = BUTTON_ACTIONS[action]
                packed = pack_button_record(key_class, value1, value2)
                address = button_address(index)
                _check_target(self)
                applied += 1
                self.transport.write_eeprom(address, packed)
                time.sleep(0.03)
                if self.transport.read_eeprom(address, 4) != packed:
                    raise ProtocolError(f"The mouse did not retain the default for button {index + 1}")
        except StaleSession:
            raise
        except (ProtocolError, OSError) as exc:
            restored = True
            for address, raw in snapshot[:applied]:
                _check_target(self)
                try:
                    self.transport.write_eeprom(address, raw)
                    time.sleep(0.02)
                    if self.transport.read_eeprom(address, 4) != raw:
                        restored = False
                except (ProtocolError, OSError):
                    restored = False
            self.state.buttons = self._read_buttons(
                self.caps.bottom_button
            )
            suffix = (
                "original mappings restored"
                if restored else "recovery was incomplete — review the button assignments"
            )
            raise ProtocolError(
                f"Button reset stopped after {applied} attempted change(s); {suffix}. ({exc})"
            ) from exc
        self.state.buttons = self._read_buttons(
            self.caps.bottom_button
        )

    def add_stage(self) -> int:
        self._require_dpi_writable()
        self._confirmed_layout()
        self._require(self.state.stage_count < 8, "This mouse already has eight DPI stages")
        count = self.state.stage_count
        new_index = count
        last_stage = self.state.stages[-1]
        restriction = capabilities.dpi_restriction(self.state, self.caps, *last_stage)
        if restriction:
            raise ProtocolError(f"Cannot copy the last stage. {restriction}")
        family = self.caps.sensor.family
        packed = pack_dpi_stage(last_stage[0], last_stage[1], family)
        address = ADDR_DPI_BASE + new_index * 4
        color = self.state.stage_colors[-1] if self.state.stage_colors else "#ffffff"
        packed_color = pack_rgb(color) if self.caps.stage_colors else None

        # Preflight every shared read before the first write.  In particular,
        # a failed colour-group read must never be replaced by zero bytes: the
        # other four bytes belong to a neighbouring stage.
        group_address = None
        group = None
        if packed_color is not None and self.caps.stage_colors:
            group_address = ADDR_STAGE_COLOR_BASE + (new_index // 2) * 8
            group = bytearray(self.transport.read_eeprom(group_address, 8))
            self._require(len(group) == 8, "Incomplete stage colour group")

        _check_target(self)
        self.transport.write_eeprom(address, packed)
        time.sleep(0.03)
        confirmed = unpack_dpi_stage(self.transport.read_eeprom(address, 4), family)
        self._require(confirmed == last_stage, "The mouse did not accept the new DPI stage")

        if group is not None and group_address is not None and packed_color is not None:
            slot = (new_index % 2) * 4
            group[slot:slot + 4] = packed_color
            _check_target(self)
            self.transport.write_eeprom(group_address, bytes(group))
            time.sleep(0.03)
            confirmed_group = self.transport.read_eeprom(group_address, 8)
            self._require(
                confirmed_group[slot:slot + 4] == packed_color,
                "The mouse did not retain the new stage colour",
            )

        # Write only the stage-count pair.  Rewriting the whole system row
        # from an earlier read could undo a polling or active-stage change the
        # mouse made in between (the same race set_polling() avoids).
        _check_target(self)
        self.transport.write_eeprom(ADDR_SYSTEM + 2, pack_pair(new_index + 1))
        time.sleep(0.05)
        system_after = self.transport.read_eeprom(ADDR_SYSTEM, 10)
        self._require(
            decode_pair(system_after[2], system_after[3]) == new_index + 1,
            "The mouse did not retain the new DPI stage count",
        )
        self.state.stages.append(confirmed or last_stage)
        if self.caps.stage_colors:
            self.state.stage_colors.append(color)
        self.state.stage_count = new_index + 1
        return self.state.stage_count

    def remove_last_stage(self) -> int:
        _count, live_active = self._confirmed_layout()
        self._require(self.state.stage_count > 1, "At least one DPI stage is required")
        new_count = self.state.stage_count - 1
        # Keep the live active stage (for example after a mouse DPI-button
        # change) and only clamp it when the last stage is being removed.
        active = min(live_active, new_count - 1)
        # Stage count and active stage go out in one write so the mouse never
        # holds an active stage beyond the count; the polling pair at
        # ADDR_SYSTEM is left alone.
        self.transport.write_eeprom(
            ADDR_SYSTEM + 2, pack_pair(new_count) + pack_pair(active)
        )
        count_ok = False
        active_ok = False
        for _attempt in range(3):
            time.sleep(0.05)
            system_after = self.transport.read_eeprom(ADDR_SYSTEM, 10)
            count_ok = decode_pair(system_after[2], system_after[3]) == new_count
            active_ok = decode_pair(system_after[4], system_after[5]) == active
            if count_ok and active_ok:
                break
        self._require(count_ok, "The mouse did not retain the new DPI stage count")
        self._require(
            active_ok,
            "The mouse did not retain the active DPI stage after removing a stage",
        )
        self.state.stages = self.state.stages[:new_count]
        self.state.stage_colors = self.state.stage_colors[:new_count]
        self.state.stage_count = new_count
        self.state.active_stage = active
        self.state.dpi, self.state.dpi_y = self.state.stages[active]
        return new_count

    def set_led_mode(self, mode: int, brightness: int, speed: int) -> tuple[int, int, int]:
        self._require(self.caps.dpi_lighting, "DPI lighting is not available on this model")
        self._require(self.state.supports_lighting, "This mouse does not expose DPI lighting")
        self._require(mode in (0, 1, 2), "LED mode must be off, steady or breathing")
        self._require(brightness in (0, 1, 2), "Invalid brightness")
        self._require(speed in (0, 1, 2), "Invalid LED speed")
        block = bytearray(self.transport.read_eeprom(ADDR_DPI_LIGHT, 8))
        effect = 0 if mode == 0 else (2 if mode == 2 else 1)
        block[0:2] = pack_pair(effect)
        block[2:4] = pack_pair(0 if mode == 0 else (0x10, 0x80, 0xFF)[brightness])
        block[4:6] = pack_pair((1, 3, 5)[speed])
        block[6:8] = pack_pair(0 if mode == 0 else 1)
        _check_target(self)
        self.transport.write_eeprom(ADDR_DPI_LIGHT, bytes(block))
        time.sleep(0.04)
        confirmed_mode, confirmed_brightness, confirmed_speed = self._read_lighting()
        if mode == 0:
            self._require(
                confirmed_mode == 0,
                "The mouse did not retain the lighting settings",
            )
        else:
            self._require(
                confirmed_mode == mode
                and confirmed_brightness == brightness
                and confirmed_speed == speed,
                "The mouse did not retain the lighting settings",
            )
        self.state.led_mode = mode
        self.state.led_brightness = confirmed_brightness if confirmed_brightness is not None else brightness
        self.state.led_speed = confirmed_speed
        return mode, self.state.led_brightness, speed

    def set_profile(self, profile: int) -> int:
        self._require(1 <= profile <= 4, "Profile must be between 1 and 4")
        self.transport.set_profile(profile - 1)
        time.sleep(0.08)
        confirmed = self._confirm_profile()
        self._require(confirmed == profile, f"The mouse kept profile {confirmed or '?'}")
        self.state = replace(self.state, profile=profile).without_feature_access()
        return profile

    def commit_settings(self) -> None:
        """Commit the active profile to the mouse's onboard storage.

        The protocol exposes profile configuration as a working copy; the
        vendor firmware only flushes it when the active profile changes.
        Switching to another profile and back preserves the active profile
        while forcing that flush.  Without this, changes survive until the
        mouse is powered off and then revert to the last saved profile.
        """
        current = self._confirm_profile()
        _check_receiver(self)
        if current is None:
            raise ProtocolError("The mouse did not report its active profile")
        self._require(self.caps.profiles, "This mouse does not expose onboard profiles")
        if current != self.state.profile:
            # A hardware switch already left the edited bank. Never bounce
            # an unrelated bank or continue with the prior bank's records.
            self.state = replace(self.state, profile=current).without_feature_access()
            return
        other = 2 if current == 1 else 1
        # A lost acknowledgement can still mean the first switch succeeded.
        try:
            self.transport.set_profile(other - 1)
            time.sleep(0.18)
            _check_target(self, check_profile=False)
            temporary = self._confirm_profile()
            _check_receiver(self)
            if temporary is None:
                raise PersistenceUncertain(
                    "The mouse did not confirm the temporary profile while saving; "
                    "the setting may have been saved"
                )
            if temporary != other:
                raise StaleSession("Could not verify the temporary profile while saving")
            self.transport.set_profile(current - 1)
            time.sleep(0.22)
            confirmed = self._confirm_profile()
            _check_receiver(self)
            if confirmed is None:
                raise PersistenceUncertain(
                    "The mouse did not confirm its active profile after saving; "
                    "the setting may have been saved"
                )
            self._require(confirmed == current,
                          "The mouse did not return to its profile after saving")
        except StaleSession:
            # Another bank or mouse may now be selected. A blind restoration
            # could change settings on the wrong target.
            raise
        except Exception:
            logger.exception("profile commit interrupted; restoring profile %d", current)
            try:
                _check_target(self, check_profile=False)
                bank = self._confirm_profile()
                _check_receiver(self)
                if bank == other:
                    self.transport.set_profile(current - 1)
            except StaleSession:
                raise
            except Exception:
                logger.exception("could not restore profile %d after failed commit", current)
            raise


_FIXED_REPLY_DOWNGRADE_MESSAGE = (
    "Fixed-target receiver reply requires a reviewed model; writes disabled."
)


def _enforce_v2_fixed_reply(ctl: Controller | V2Controller) -> None:
    if isinstance(ctl, V2Controller):
        ctl._enforce_fixed_reply_model()


def _preserve_v2_fixed_reply_downgrade(ctl: Controller | V2Controller) -> bool:
    if not isinstance(ctl, V2Controller):
        return False
    downgraded = ctl._downgrade_fixed_reply_model()
    return downgraded or (
        ctl.model is None
        and ctl.read_only
        and getattr(ctl.transport, "fixed_reply_seen", False) is True
    )


def _check_receiver(ctl: Controller | V2Controller, snapshot: MouseState | None = None) -> None:
    """Reject a changed pairing before publishing a snapshot or sending a write."""
    if not ctl.info.is_receiver:
        return
    state = snapshot if snapshot is not None else ctl.state
    if snapshot is not None and (state.cid is None or state.mid is None):
        # Anonymous telemetry has no identity to confirm and cannot grant writes.
        return
    try:
        actual = ctl.transport.read_identity()
        if snapshot is None:
            _enforce_v2_fixed_reply(ctl)
        if None in (state.cid, state.mid) or actual != (state.cid, state.mid):
            if not (isinstance(ctl, V2Controller) and ctl._downgrade_fixed_reply_model()):
                ctl.state = ctl.state.without_feature_access()
            raise StaleSession("Paired mouse changed. Refresh before editing settings.")
    except StaleSession:
        raise
    except (ProtocolError, OSError) as exc:
        if snapshot is None:
            _enforce_v2_fixed_reply(ctl)
        elif isinstance(ctl, V2Controller):
            ctl._downgrade_fixed_reply_model()
        ctl.state = ctl.state.without_feature_access()
        raise StaleSession(str(exc)) from exc


def _check_target(ctl: Controller | V2Controller, *, check_profile: bool = True) -> None:
    """Bracket the bank read so a pairing change during it blocks the write."""
    _enforce_v2_fixed_reply(ctl)
    _check_receiver(ctl)
    _enforce_v2_fixed_reply(ctl)
    if not check_profile:
        return
    try:
        confirmed = ctl._confirm_profile()
    except StaleSession:
        raise
    except (ProtocolError, OSError) as exc:
        _enforce_v2_fixed_reply(ctl)
        ctl.state = ctl.state.without_feature_access()
        raise StaleSession(str(exc)) from exc
    _enforce_v2_fixed_reply(ctl)
    if confirmed is None:
        ctl.state = ctl.state.without_feature_access()
        raise StaleSession(
            "The mouse did not confirm its active profile. Refresh before editing settings."
        )
    if confirmed != ctl.state.profile:
        ctl.state = ctl.state.without_feature_access()
        raise StaleSession("Active profile changed. Refresh before editing settings.")
    _check_receiver(ctl)
    _enforce_v2_fixed_reply(ctl)


def _guard_read_only(method):
    feature = capabilities.WRITE_FEATURE[method.__name__]

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        if (self.read_only or not self.info.supported or self.info.protocol != self.state.protocol
                or not self.state.can_write(feature)):
            reason = self.state.feature_reasons.get(feature, "no current permission")
            raise ProtocolError(f"{feature} is read-only ({reason})")
        _enforce_v2_fixed_reply(self)
        # Commit checks the current bank itself on V1 and is a no-op on V2.
        # set_performance_mode calls the guarded set_sensor_mode immediately;
        # that callee performs the same target check before any HID access.
        if method.__name__ != "set_performance_mode":
            _check_target(self, check_profile=method.__name__ != "commit_settings")
        _enforce_v2_fixed_reply(self)
        previous, previous_caps = self.state, self.caps
        # Keep tentative readback, including mutable stage lists, private until
        # the receiver and bank agree. Delegating setters check in their callee.
        verify = method.__name__ not in {
            "commit_settings", "set_active_stage_dpi", "set_performance_mode",
        }
        if verify or method.__name__ == "set_active_stage_dpi":
            self.state = copy.deepcopy(previous)
        try:
            result = method(self, *args, **kwargs)
            if verify:
                try:
                    # set_profile already confirmed the requested destination.
                    if method.__name__ != "set_profile" and self._confirm_profile() != previous.profile:
                        _enforce_v2_fixed_reply(self)
                        raise StaleSession("Active profile changed during the edit.")
                    _enforce_v2_fixed_reply(self)
                    _check_receiver(self)
                except StaleSession as exc:
                    if _preserve_v2_fixed_reply_downgrade(self):
                        raise
                    raise StaleSession(
                        "The edit may have been applied, but the target could not be confirmed. "
                        "Check the mouse and profile before retrying."
                    ) from exc
                except (ProtocolError, OSError) as exc:
                    _enforce_v2_fixed_reply(self)
                    raise StaleSession(
                        "The edit may have been applied, but the target could not be confirmed. "
                        "Check the mouse and profile before retrying."
                    ) from exc
            _enforce_v2_fixed_reply(self)
            return result
        except StaleSession:
            if not _preserve_v2_fixed_reply_downgrade(self):
                self.state = previous.without_feature_access()
                self.caps = previous_caps
            raise
        except Exception as exc:
            if _preserve_v2_fixed_reply_downgrade(self):
                raise StaleSession(_FIXED_REPLY_DOWNGRADE_MESSAGE) from exc
            # A partial table reload can also replace the capability snapshot.
            # Restore the last confirmed view, never attempt a hardware rollback.
            self.state, self.caps = previous, previous_caps
            raise

    return wrapper


_WRITE_METHODS = tuple(capabilities.WRITE_FEATURE)


V2_BUTTON_ACTIONS: dict[str, tuple[int, int, int, int]] = {
    "left": (1, 0, 0, 0),
    "right": (1, 0, 1, 0),
    "middle": (1, 0, 2, 0),
    "back": (1, 0, 3, 0),
    "forward": (1, 0, 4, 0),
    "dpi_cycle": (10, 0, 0, 0),
    "dpi_up": (11, 0, 0, 0),
    "dpi_down": (12, 0, 0, 0),
    "disabled": (255, 0, 0, 0),
}
V2_BUTTON_LABELS = {
    "left": "Left click", "right": "Right click", "middle": "Middle click",
    "back": "Back", "forward": "Forward", "dpi_cycle": "DPI cycle",
    "dpi_up": "DPI up", "dpi_down": "DPI down", "disabled": "Disabled",
}
V2_BUTTON_IDS = {value: key for key, value in V2_BUTTON_ACTIONS.items()}


class V2Controller:
    """Full controller for 0xff05 (A9 Pro Max 2.0 class) mice.

    The 0xff05 protocol uses a 64-byte request/response frame with a checksum
    and a command header.  It is not compatible with the v1 EEPROM commands.
    This controller implements the documented settings surface and keeps the
    same MouseState shape used by the rest of the application.
    """

    def __init__(self, info: DeviceInfo, debug: bool = False) -> None:
        self.info = info
        self.debug = debug
        self.transport = V2Transport(
            info.path,
            wireless=info.is_receiver,
            nearlink_nano=(info.vendor_id, info.product_id) == (0x373B, 0x1216),
            debug=debug,
            lock_scope=f"vendor-{info.vendor_id:x}",
            write_guard=self._authorize_v2_write,
        )
        self.model: devices.Model | None = None
        self.receiver = devices.receiver_for(info.product_id, info.product_name)
        self.caps = devices.capabilities_for(
            model=None, receiver=self.receiver, usb_name=info.product_name
        )
        self._identity_retry_after = 0.0
        self.state = MouseState(
            vendor_id=info.vendor_id,
            product_id=info.product_id,
            usb_name=info.product_name,
            usb_bcd=protocol.format_bcd(info.bcd_device),
            via_receiver=info.is_receiver,
            wired=not info.is_receiver,
            protocol="v2",
            read_only=True,
            telemetry_only=True,
        )
        self.read_only = True

    def open(self) -> MouseState:
        self.transport.open()
        try:
            return self.read_full()
        except Exception:
            self.transport.close()
            raise

    def close(self) -> None:
        self.transport.close()

    @property
    def path(self) -> str:
        return self.info.path

    @property
    def is_receiver(self) -> bool:
        return self.info.is_receiver

    @staticmethod
    def _require(condition: bool, message: str) -> None:
        if not condition:
            raise ProtocolError(message)

    def _require_dpi_writable(self) -> None:
        """Refuse DPI writes while the sensor codec is unverified."""
        model = self.model
        if model is not None and not model.dpi_writable:
            raise ProtocolError(
                f"DPI writes are disabled until the sensor is identified "
                f"({model.name} reports \"{model.sensor}\")"
            )

    def _identity(self) -> tuple[int | None, int | None, str]:
        cid: int | None = None
        mid: int | None = None
        firmware = ""
        try:
            cid, mid = self.transport.read_identity()
        except ProtocolError:
            if self.model is not None:
                raise
            logger.debug("v2 identity command failed", exc_info=True)
        try:
            firmware = self.transport.read_version()
        except ProtocolError:
            logger.debug("v2 firmware command failed", exc_info=True)
        if cid is None and firmware:
            # The mouse woke up during the handshake. The receiver's
            # own firmware is never sufficient proof of a paired mouse.
            try:
                cid, mid = self.transport.read_identity()
            except ProtocolError:
                logger.debug("v2 identity retry failed", exc_info=True)
        return cid, mid, firmware

    def _fixed_reply_unreviewed(self) -> bool:
        return bool(
            self.model is not None
            and getattr(self.transport, "fixed_reply_seen", False) is True
            and (self.info.vendor_id, self.info.product_id) not in self.model.usb_ids
        )

    def _apply_fixed_reply_downgrade(self, state: MouseState) -> None:
        self.model = None
        state.model_name = devices.fallback_name(self.info.product_name)
        state.brand = "ATK"
        state.sensor = "Unknown sensor"
        state.profile = None
        state.polling_observed = False
        state.lod_code = None
        state.lod_mm = None
        state.debounce_ms = None
        state.motion_sync = None
        state.straight_line = None
        state.ripple_control = None
        state.sleep_seconds = None
        state.dpi_toggle_enabled = None
        state.stages = []
        state.stages_observed = False
        state.stage_colors = []
        state.stage_count = 0
        state.active_stage = 0
        state.dpi = 0
        state.dpi_y = 0
        state.sensor_mode = None
        state.performance_mode = None
        state.led_mode = None
        state.led_brightness = None
        state.led_speed = None
        state.buttons = []
        capabilities.identify(state, None)
        state.fixed_reply_seen = True
        state.read_only = True
        state.telemetry_only = True

    def _downgrade_fixed_reply_model(self) -> bool:
        if not self._fixed_reply_unreviewed():
            return False
        state = replace(self.state)
        self._apply_fixed_reply_downgrade(state)
        self.read_only = True
        self.caps = capabilities.resolve(state, None, self.receiver)
        self.state = state.without_feature_access()
        return True

    def _enforce_fixed_reply_model(self) -> None:
        if self._downgrade_fixed_reply_model():
            raise StaleSession(_FIXED_REPLY_DOWNGRADE_MESSAGE)

    def _authorize_v2_write(self, _command: int) -> None:
        self._enforce_fixed_reply_model()
        if self.read_only or self.model is None:
            raise ProtocolError("Writes are disabled for this mouse")

    def _set_model(self, cid: int | None, mid: int | None) -> None:
        self.model = devices.v2_model_for(
            cid, mid, self.info.vendor_id, self.info.product_id, self.info.product_name
        )
        # A fixed envelope does not echo the target. Only use a settings
        # codec explicitly reviewed for this receiver and the live CID/MID.
        if self._fixed_reply_unreviewed():
            self.model = None
        self.receiver = devices.receiver_for(self.info.product_id, self.info.product_name)

    def _apply_battery(self, state: MouseState) -> bool:
        try:
            battery = self.transport.read_battery()
        except ProtocolError:
            return False
        percent = battery.get("percent")
        charging = battery.get("charging")
        if (
            isinstance(percent, int)
            and isinstance(charging, bool)
            and protocol.battery_is_plausible(percent, charging)
        ):
            state.battery = percent
            state.charging = charging
            current = True
        else:
            current = False
        voltage = battery.get("millivolts")
        state.voltage_mv = voltage if isinstance(voltage, int) else None
        return current

    def _config_complete(self, config: bytes) -> bool:
        # The captured ZERO row ends just before the optional DPI toggle.
        return len(config) >= (17 if self.model and self.model.short_config else 18)

    def _config_profile(self, config: bytes) -> int | None:
        return config[0] + 1 if self._config_complete(config) and config[0] < 4 else None

    def _read_profile(self) -> int | None:
        return self._config_profile(self.transport.read_config())

    def _confirm_profile(self) -> int | None:
        for attempt in range(PROFILE_CONFIRM_ATTEMPTS):
            if attempt:
                _check_receiver(self)
                self._enforce_fixed_reply_model()
            try:
                profile = self._read_profile()
            except (ProtocolError, OSError):
                profile = None
            self._enforce_fixed_reply_model()
            if profile is not None:
                return profile
            if attempt + 1 < PROFILE_CONFIRM_ATTEMPTS:
                time.sleep(PROFILE_CONFIRM_DELAY)
        return None

    def _confirmed_config(self) -> bytes:
        config = self.transport.read_config()
        self._enforce_fixed_reply_model()
        if self._config_profile(config) != self.state.profile:
            self.state = self.state.without_feature_access()
            raise StaleSession("Cannot verify the active profile after the write")
        return config

    def _apply_config(self, state: MouseState, config: bytes) -> None:
        state.polling_observed = False
        state.profile = state.lod_code = state.lod_mm = state.debounce_ms = None
        state.motion_sync = state.straight_line = state.ripple_control = None
        state.sleep_seconds = state.dpi_toggle_enabled = None
        if not self._config_complete(config):
            return
        state.polling_observed = config[2] in protocol.V2_CODE_TO_RATE
        state.profile = self._config_profile(config)
        if state.polling_observed:
            state.polling_rate = protocol.V2_CODE_TO_RATE[config[2]]
        state.lod_code = config[5] + 1
        if self.model and self.model.lift_off_map is not None:
            state.lod_mm = next((mm for code, mm in self.model.lift_off_map if code == state.lod_code), None)
        else:
            state.lod_mm = lod_mm(state.lod_code)
        state.motion_sync = bool(config[6]) if config[6] in (0, 1) else None
        state.straight_line = bool(config[7]) if config[7] in (0, 1) else None
        state.ripple_control = bool(config[8]) if config[8] in (0, 1) else None
        state.sleep_seconds = int.from_bytes(config[9:11], "little")
        state.debounce_ms = config[11]
        if (len(config) >= 18 and state.advertised.get("DPI toggle") and state.vendor_flags.get("DpiToggle", True)
                and config[17] in (0, 1)):
            state.dpi_toggle_enabled = bool(config[17])

    def _apply_dpi(self, state: MouseState, raw: bytes) -> None:
        state.stages_observed = False
        if len(raw) < 2 or not 0 <= raw[0] < raw[1] <= 8 or len(raw) < 2 + raw[1] * 8:
            return
        count = raw[1]
        stages: list[tuple[int, int]] = []
        colors: list[str] = []
        for index in range(count):
            offset = 2 + index * 8
            if offset + 7 > len(raw):
                break
            stages.append((
                int.from_bytes(raw[offset:offset + 2], "little"),
                int.from_bytes(raw[offset + 2:offset + 4], "little"),
            ))
            colors.append(f"#{raw[offset + 6]:02x}{raw[offset + 5]:02x}{raw[offset + 4]:02x}")
        if not stages:
            return
        count = len(stages)
        active = min(raw[0], count - 1)
        # Byte 1 is the table size, not the configured stage count: the R1 NK
        # always reports eight and leaves the unused slots at 0 DPI.  Trim
        # that tail so an unusable stage cannot be selected or activated.
        while len(stages) > active + 1 and stages[-1] == (0, 0):
            stages.pop()
        count = len(stages)
        active = min(active, count - 1)
        state.stages = stages
        state.stages_observed = all(x and y for x, y in stages)
        state.stage_colors = colors[:count]
        state.stage_count = count
        state.active_stage = active
        state.dpi, state.dpi_y = stages[active]

    def _apply_lighting(self, state: MouseState, raw: bytes) -> None:
        if len(raw) < 3 or raw[0] not in protocol.V2_CODE_TO_LIGHT_MODE:
            return
        state.led_mode = protocol.V2_CODE_TO_LIGHT_MODE[raw[0]]
        if state.led_mode == 0:
            state.led_brightness = 0
            state.led_speed = 0
            return
        state.led_brightness = min(
            range(3), key=lambda index: abs(protocol.V2_LIGHT_BRIGHTNESS[index] - raw[1])
        )
        state.led_speed = min(
            range(3), key=lambda index: abs(protocol.V2_LIGHT_SPEED[index] - raw[2])
        )

    def _apply_sensor_mode(self, state: MouseState, raw: int) -> None:
        if raw not in protocol.V2_CODE_TO_SENSOR_MODE:
            return
        state.sensor_mode = protocol.V2_CODE_TO_SENSOR_MODE[raw]
        state.performance_mode = state.sensor_mode != 0

    def _read_buttons(self, state: MouseState) -> None:
        # Do not let an earlier successful read stand in for verification.
        state.buttons = []
        raw = self.transport.read_buttons()
        self._require(len(raw) == 30, "Incomplete button assignments")
        buttons: list[Button] = []
        include_bottom = (self.model is not None and self.model.bottom_button
                          and state.vendor_flags.get("BottomButton", True))
        for index in range(6 if include_bottom else 5):
            offset = index * 5
            record = raw[offset:offset + 5]
            action = (record[0], record[1], record[2], record[3])
            raw_text = " ".join(f"{value:02x}" for value in record)
            if (
                action == (0, 0, 0, 0)
                and self.model is not None
                and self.model.normalizes_default_buttons
            ):
                # This firmware stores a factory-default assignment as class 0
                # instead of the explicit class-1 value.
                default_id = (
                    DEFAULT_BUTTON_ACTIONS[index]
                    if index < len(DEFAULT_BUTTON_ACTIONS) else ""
                )
                buttons.append(Button(
                    name=BUTTON_NAMES[index],
                    action=V2_BUTTON_LABELS.get(default_id, "Factory default"),
                    raw=raw_text,
                    action_id=default_id,
                    readable=True,
                ))
                continue
            action_id = V2_BUTTON_IDS.get(action, "")
            label = V2_BUTTON_LABELS.get(action_id, "Custom / unsupported")
            buttons.append(Button(
                name=BUTTON_NAMES[index],
                action=label,
                raw=raw_text,
                action_id=action_id,
                readable=action != (0, 0, 0, 0),
            ))
        if buttons:
            state.buttons = buttons

    def _dongle_firmware(self) -> str:
        """Version of the receiver itself; only receivers answer command 0x88."""
        if not self.info.is_receiver:
            return ""
        try:
            return self.transport.read_dongle_version()
        except ProtocolError:
            logger.debug("v2 dongle firmware read failed", exc_info=True)
            return ""

    def read_full(self) -> MouseState:
        # Invalidate the session before I/O without changing a published snapshot.
        self.state = self.state.without_feature_access()
        cid, mid, firmware = self._identity()
        self._set_model(cid, mid)
        state = MouseState(
            vendor_id=self.info.vendor_id,
            product_id=self.info.product_id,
            usb_name=self.info.product_name,
            cid=cid,
            mid=mid,
            model_name=self.model.name if self.model else devices.fallback_name(self.info.product_name),
            brand=self.model.brand if self.model else "ATK",
            sensor=self.model.sensor if self.model else "Unknown sensor",
            firmware=firmware,
            dongle_firmware=self._dongle_firmware(),
            fixed_reply_seen=getattr(self.transport, "fixed_reply_seen", False) is True,
            usb_bcd=protocol.format_bcd(self.info.bcd_device),
            via_receiver=self.info.is_receiver,
            receiver_name=self.receiver.name if self.receiver else "",
            receiver_pid=self.receiver.product_id if self.receiver else None,
            wired=not self.info.is_receiver,
            protocol="v2",
        )
        capabilities.identify(state, self.model)
        if not self.info.supported or self.info.protocol != state.protocol:
            state.read_only = True
        if self.model is None:
            self._apply_battery(state)
            if cid is None or mid is None:
                state.identity_issue = getattr(self.transport, "identity_issue", "") or "No valid identity reply"
                if self.info.is_receiver:
                    try:
                        state.receiver_online = self.transport.read_online()
                    except ProtocolError:
                        pass
            _check_receiver(self, state)
            state.fixed_reply_seen = getattr(self.transport, "fixed_reply_seen", False) is True
            self.state = state
            self.read_only = True
            self.caps = capabilities.resolve(state, self.model, self.receiver)
            return state

        try:
            self._apply_config(state, self.transport.read_config())
        except ProtocolError:
            logger.debug("v2 config read failed", exc_info=True)
        try:
            self._apply_dpi(state, self.transport.read_dpi())
        except ProtocolError:
            logger.debug("v2 DPI read failed", exc_info=True)
        try:
            self._apply_sensor_mode(state, self.transport.read_sensor_mode())
        except ProtocolError:
            logger.debug("v2 sensor mode read failed", exc_info=True)
        try:
            self._apply_lighting(state, self.transport.read_lighting())
        except ProtocolError:
            logger.debug("v2 lighting read failed", exc_info=True)
        try:
            self._read_buttons(state)
        except ProtocolError:
            logger.debug("v2 button read failed", exc_info=True)
        self._apply_battery(state)
        try:
            state.receiver_online = self.transport.read_online() if self.info.is_receiver else True
        except ProtocolError:
            state.receiver_online = None
        state.fixed_reply_seen = getattr(self.transport, "fixed_reply_seen", False) is True
        if self._fixed_reply_unreviewed():
            _check_receiver(self, state)
            self._apply_fixed_reply_downgrade(state)
            self.caps = capabilities.resolve(state, None, self.receiver)
            self.read_only = state.read_only
            self.state = state
            return state
        if state.profile is not None:
            try:
                confirmed = self._read_profile()
            except (ProtocolError, OSError):
                self._downgrade_fixed_reply_model()
                raise
            if confirmed != state.profile:
                self._downgrade_fixed_reply_model()
                raise StaleSession("Profile changed during refresh")
        _check_receiver(self, state)
        state.fixed_reply_seen = getattr(self.transport, "fixed_reply_seen", False) is True
        if self._fixed_reply_unreviewed():
            self._apply_fixed_reply_downgrade(state)
        self.caps = capabilities.resolve(state, self.model, self.receiver)
        self.read_only = state.read_only
        self.state = state
        return state

    def probe_features(self) -> None:
        """Opt-in HUB discovery. Advertisements never change write permissions."""
        state = self.state
        state.advertised = {}
        state.dpi_toggle_enabled = None
        if (not self.info.supported or self.info.protocol != "v2" or self.model is None
                or state.telemetry_only or not state.feature_access
                or state.receiver_online is False or state.vendor_id not in protocol.SUPPORTED_VIDS):
            raise ProtocolError("Feature discovery requires a known, online Bitmouse device")
        _check_target(self)
        try:
            try:
                state.advertised = self.transport.read_features()
            except ProtocolError:
                # A failed discovery request must not leave an old permission
                # snapshot behind if the target changed while it was in flight.
                _check_target(self)
                raise
            _check_target(self)
            if state.advertised.get("DPI toggle"):
                self._apply_config(state, self._confirmed_config())
        finally:
            if state is self.state:
                self.caps = capabilities.resolve(state, self.model, self.receiver)

    def read_live(self) -> MouseState:
        if not self.state.feature_access:
            return self.read_full()
        state = replace(self.state)
        battery_fresh = self._apply_battery(state)
        if state.identity_issue and self.state.battery is None and state.battery is not None:
            # Re-identify once on wake, without turning every poll into a full scan.
            return self.read_full()
        if (state.identity_issue and self.model is None and battery_fresh
                and time.monotonic() >= self._identity_retry_after):
            # A mouse can wake with battery telemetry already readable; waiting
            # for a None-to-value battery transition would then miss the wake.
            # Probe identity at most once per interval, and only after a fresh
            # battery reply proves that the receiver is answering.
            self._identity_retry_after = time.monotonic() + IDENTITY_RETRY_SECONDS
            try:
                self.transport.read_identity()
            except ProtocolError:
                pass
            else:
                return self.read_full()
        if self.model is None:
            _check_receiver(self, state)
            self.state = state
            return state
        # The stage button on the mouse changes the active index without
        # touching the config block, so read the one byte and reload only when
        # it moved.
        try:
            active = self.transport.read_memory(1, 1)
            if not active:
                state.stages_observed = False
            elif not state.stages_observed or active[0] != state.active_stage:
                self._apply_dpi(state, self.transport.read_dpi())
        except ProtocolError:
            state.stages_observed = False
        if self.info.is_receiver:
            try:
                state.receiver_online = self.transport.read_online()
            except ProtocolError:
                pass
        try:
            config = self.transport.read_config()
        except ProtocolError:
            config = b""
        profile = self._config_profile(config)
        state.fixed_reply_seen = getattr(self.transport, "fixed_reply_seen", False) is True
        if self._fixed_reply_unreviewed():
            self._downgrade_fixed_reply_model()
            return self.read_full()
        if profile is not None and profile != state.profile:
            # Every cached record belongs to the old bank, even if the
            # active stage index happens to be identical.  Reading the
            # config last also catches a switch during the stage read.
            return self.read_full()
        self._apply_config(state, config)
        _check_receiver(self, state)
        state.fixed_reply_seen = getattr(self.transport, "fixed_reply_seen", False) is True
        if self._fixed_reply_unreviewed():
            self._downgrade_fixed_reply_model()
            return self.read_full()
        self.state = state
        self.caps = capabilities.resolve(state, self.model, self.receiver)
        return state

    def online_status(self) -> bool | None:
        try:
            if self.is_receiver:
                return self.transport.read_online()
            self.transport.read_battery()
            return True
        except ProtocolError:
            return None

    def set_polling(self, hertz: int) -> int:
        self._require(not self.read_only, "This model is not verified yet")
        self._require(hertz in self.caps.polling_rates, f"{hertz} Hz is not available on this link")
        actual = self.transport.set_rate(hertz)
        self._require(actual == hertz, f"The mouse kept {actual} Hz")
        self.state.polling_rate = actual
        return actual

    def _send_stage(self, index: int, x: int, y: int, color: str, active: bool) -> None:
        restriction = capabilities.dpi_restriction(self.state, self.caps, x, y)
        if restriction:
            raise ProtocolError(restriction)
        if len(color) != 7 or not color.startswith("#") or pack_rgb(color) is None:
            raise ProtocolError("Colour must be #rrggbb")
        self._enforce_fixed_reply_model()
        self.transport.set_dpi(index, x, y, color, active)

    def _verify_stage(self, index: int, x: int, y: int, color: str) -> None:
        self._require(index < len(self.state.stages) and index < len(self.state.stage_colors),
                      "DPI stage disappeared")
        self._require(self.state.stages[index] == (x, y)
                      and self.state.stage_colors[index] == color.lower(),
                      "The mouse did not retain the complete DPI stage")

    def set_active_stage(self, index: int) -> int:
        self._require(not self.read_only, "DPI stages are read-only on this mouse")
        self._require_dpi_writable()
        self._reload_dpi()
        _check_target(self)
        self._require(0 <= index < self.state.stage_count, "DPI stage out of range")
        x, y = self.state.stages[index]
        self._require(index < len(self.state.stage_colors), "Missing DPI stage colour")
        color = self.state.stage_colors[index]
        self._send_stage(index, x, y, color, True)
        # Some 0xFF05 firmware applies the active-stage byte just after the
        # write reply, so an immediate read can still return the old stage.
        for _attempt in range(3):
            time.sleep(0.05)
            self._reload_dpi()
            if self.state.active_stage == index:
                self._verify_stage(index, x, y, color)
                return index
        raise ProtocolError("The mouse did not switch DPI stage")

    def set_active_stage_dpi(self, x: int, y: int | None = None) -> tuple[int, int]:
        """Set the resolution of whichever stage the mouse reports active now."""
        self._require(not self.read_only, "DPI stages are read-only on this mouse")
        active_raw = self.transport.read_memory(1, 1)
        self._enforce_fixed_reply_model()
        if not active_raw:
            raise ProtocolError("The mouse did not report its active DPI stage")
        active = active_raw[0]
        self._require(
            0 <= active < self.state.stage_count,
            "The mouse reported an active DPI stage outside the known stage range",
        )
        self.state.active_stage = active
        self.state.dpi, self.state.dpi_y = self.state.stages[active]
        # After a button-driven stage change the firmware can need a moment
        # before accepting a DPI write to the newly active stage.  Retry the
        # verified write; never fall back to the cached stage.
        last_error: ProtocolError | None = None
        for attempt in range(3):
            try:
                return self.set_stage_dpi(active, x, y)
            except StaleSession:
                raise
            except ProtocolError as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(0.15)
        if last_error is None:
            raise ProtocolError("The mouse did not retain the DPI settings")
        raise last_error

    def _reload_dpi(self) -> None:
        self.state.stages_observed = False
        try:
            self._apply_dpi(self.state, self.transport.read_dpi())
            self._enforce_fixed_reply_model()
            self._require(self.state.stages_observed, "Invalid DPI table")
        finally:
            if not (self.model is None and self.read_only and self.state.fixed_reply_seen):
                self.caps = capabilities.resolve(self.state, self.model, self.receiver)

    def set_stage_dpi(self, index: int, x: int, y: int | None = None) -> tuple[int, int]:
        self._require(not self.read_only, "DPI stages are read-only on this mouse")
        self._require_dpi_writable()
        self._reload_dpi()
        _check_target(self)
        self._require(0 <= index < self.state.stage_count, "DPI stage out of range")
        y = x if y is None else y
        self._require(index < len(self.state.stage_colors), "Missing DPI stage colour")
        color = self.state.stage_colors[index]
        self._send_stage(index, x, y, color, index == self.state.active_stage)
        self._reload_dpi()
        self._verify_stage(index, x, y, color)
        return self.state.stages[index]

    def set_stage_color(self, index: int, color: str) -> str:
        self._require(not self.read_only, "DPI colours are read-only on this mouse")
        self._require_dpi_writable()
        self._reload_dpi()
        _check_target(self)
        self._require(
            self.state.supports_stage_colors,
            "This mouse does not expose stage colours",
        )
        self._require(0 <= index < self.state.stage_count, "DPI stage out of range")
        x, y = self.state.stages[index]
        self._send_stage(index, x, y, color, index == self.state.active_stage)
        self._reload_dpi()
        self._verify_stage(index, x, y, color)
        return self.state.stage_colors[index]

    def set_lift_off_code(self, code: int) -> int:
        self._require(not self.read_only, "Lift-off distance is read-only on this mouse")
        allowed = [item[0] for item in self.caps.lift_off_choices]
        self._require(code in allowed, "That lift-off value is not available")
        self.transport.set_lod(code)
        config = self._confirmed_config()
        actual = config[5] + 1
        self._require(actual == code, "The mouse did not retain the lift-off setting")
        self.state.lod_code = actual
        self.state.lod_mm = lod_mm(actual)
        return actual

    def set_debounce(self, milliseconds: int) -> int:
        self._require(not self.read_only, "Debounce is read-only on this mouse")
        self._require(milliseconds in self.caps.debounce_options, "Unsupported debounce value")
        self.transport.set_debounce(milliseconds)
        actual = self._confirmed_config()[11]
        self._require(actual == milliseconds, "The mouse did not retain the debounce setting")
        self.state.debounce_ms = actual
        return actual

    def set_motion_sync(self, enabled: bool) -> bool:
        self._require(not self.read_only, "Motion Sync is read-only on this mouse")
        self.transport.set_motion_sync(enabled)
        actual = self._confirmed_config()[6]
        self._require(actual == enabled, "The mouse did not retain Motion Sync")
        self.state.motion_sync = enabled
        return enabled

    def set_sleep(self, seconds: int) -> int:
        self._require(not self.read_only, "The sleep timer is read-only on this mouse")
        self._require(seconds in self.caps.sleep_options, "Unsupported sleep timer")
        self.transport.set_sleep(seconds)
        actual = int.from_bytes(self._confirmed_config()[9:11], "little")
        self._require(actual == seconds, "The mouse did not retain the sleep timer")
        self.state.sleep_seconds = actual
        return actual

    def set_straight_line(self, enabled: bool) -> bool:
        self._require(not self.read_only, "Angle snap is read-only on this mouse")
        self.transport.set_angle_snap(enabled)
        actual = self._confirmed_config()[7]
        self._require(actual == enabled, "The mouse did not retain angle snap")
        self.state.straight_line = enabled
        return enabled

    def set_ripple(self, enabled: bool) -> bool:
        self._require(not self.read_only, "Ripple control is read-only on this mouse")
        self.transport.set_ripple(enabled)
        actual = self._confirmed_config()[8]
        self._require(actual == enabled, "The mouse did not retain ripple control")
        self.state.ripple_control = enabled
        return enabled

    def set_angle(self, degrees: int, enabled: bool) -> tuple[int, bool]:
        raise ProtocolError("Sensor rotation is not available on this mouse")

    def set_sensor_mode(self, mode: int) -> int:
        self._require(not self.read_only, "Sensor mode is read-only on this mouse")
        self._require(
            self.state.supports_performance_mode,
            "Sensor sampling mode is not available on this mouse",
        )
        self._require(mode in (0, 1, 2), "Sensor mode must be Basic, Competitive or Competitive MAX")
        if mode >= 2:
            self._require(
                self.state.supports_sensor_max,
                "Competitive MAX has not been verified for this model; use ATK HUB for it",
            )
        self.transport.set_sensor_mode(protocol.V2_SENSOR_MODE_TO_CODE[mode])
        actual = protocol.V2_CODE_TO_SENSOR_MODE.get(self.transport.read_sensor_mode())
        if actual != mode:
            raise ProtocolError("The mouse did not retain the sensor mode")
        self.state.sensor_mode = actual
        self.state.performance_mode = actual != 0
        return actual

    def set_performance_mode(self, enabled: bool) -> bool:
        return self.set_sensor_mode(1 if enabled else 0) != 0

    def set_ultra_long_range(self, enabled: bool) -> bool:
        raise ProtocolError("Ultra Long Range Mode is not supported on Bitmouse V2")

    def set_button_action(self, index: int, action: str, force: bool = False) -> str:
        self._require(not self.read_only, "Button remapping is read-only on this mouse")
        self._require(self.state.supports_button_remap, "Button remapping has not been verified for this model")
        self._require(0 <= index < len(BUTTON_NAMES), "Button index out of range")
        self._require(action in V2_BUTTON_ACTIONS, "Unsupported button action")
        if index == 5 and not self.caps.bottom_button:
            raise ProtocolError("This mouse has no bottom button")
        self._read_buttons(self.state)
        self._enforce_fixed_reply_model()
        if index >= len(self.state.buttons) or not self.state.buttons[index].readable:
            raise ProtocolError("Button record is unreadable")
        if not force and removes_last_left_click(self.state.buttons, index, action):
            raise LeftClickLockout(LEFT_CLICK_LOCKOUT_MESSAGE)
        _check_target(self)
        self.transport.set_button(index, V2_BUTTON_ACTIONS[action])
        self._enforce_fixed_reply_model()
        self._read_buttons(self.state)
        self._enforce_fixed_reply_model()
        actual = self.state.buttons[index].action_id if index < len(self.state.buttons) else ""
        self._require(actual == action, "The mouse did not retain the button assignment")
        return V2_BUTTON_LABELS[action]

    def reset_buttons(self) -> None:
        self._require(not self.read_only, "Button remapping is read-only on this mouse")
        self._require(bool(self.state.buttons), "Button assignments are not readable on this mouse")
        self._read_buttons(self.state)
        self._enforce_fixed_reply_model()
        snapshot = [button.action_id for button in self.state.buttons]
        self._require(all(action in V2_BUTTON_ACTIONS for action in snapshot),
                      "Cannot safely restore custom or unreadable button assignments")
        applied = 0
        try:
            for index, action in enumerate(DEFAULT_BUTTON_ACTIONS):
                if index >= len(self.state.buttons):
                    continue
                _check_target(self)
                # Include an unacknowledged write in recovery. It might have
                # reached the mouse before the transport reported an error.
                applied += 1
                self.transport.set_button(index, V2_BUTTON_ACTIONS[action])
                self._enforce_fixed_reply_model()
            self._read_buttons(self.state)
            self._enforce_fixed_reply_model()
            for index, action in enumerate(DEFAULT_BUTTON_ACTIONS):
                if index < len(self.state.buttons):
                    self._require(
                        self.state.buttons[index].action_id == action,
                        f"The mouse did not retain the default for button {index + 1}",
                    )
        except StaleSession:
            raise
        except (ProtocolError, OSError) as exc:
            self._enforce_fixed_reply_model()
            for button_index, action_id in enumerate(snapshot[:applied]):
                _check_target(self)
                try:
                    self.transport.set_button(button_index, V2_BUTTON_ACTIONS[action_id])
                except StaleSession:
                    raise
                except (ProtocolError, OSError):
                    self._enforce_fixed_reply_model()
                    break
                self._enforce_fixed_reply_model()
            try:
                self._read_buttons(self.state)
            except ProtocolError:
                logger.debug("Could not verify button recovery", exc_info=True)
            self._enforce_fixed_reply_model()
            raise ProtocolError(
                f"Button reset stopped after {applied} attempted change(s); review the assignments. ({exc})"
            ) from exc

    def add_stage(self) -> int:
        raise ProtocolError("This mouse cannot add or remove DPI stages")

    def remove_last_stage(self) -> int:
        raise ProtocolError("This mouse cannot add or remove DPI stages")

    def set_led_mode(self, mode: int, brightness: int, speed: int) -> tuple[int, int, int]:
        self._require(not self.read_only, "Lighting is read-only on this mouse")
        self._require(
            self.state.supports_lighting,
            "This mouse does not expose lighting",
        )
        self._require(mode in (0, 1, 2), "LED mode must be off, steady or breathing")
        self._require(brightness in (0, 1, 2), "Invalid brightness")
        self._require(speed in (0, 1, 2), "Invalid LED speed")
        raw_mode = protocol.V2_LIGHT_MODE_TO_CODE[mode]
        raw_brightness = 0 if mode == 0 else protocol.V2_LIGHT_BRIGHTNESS[brightness]
        raw_speed = 0 if mode == 0 else protocol.V2_LIGHT_SPEED[speed]
        self.transport.set_lighting(raw_mode, raw_brightness, raw_speed)
        raw = self.transport.read_lighting()
        self._require(len(raw) >= 3, "Incomplete lighting confirmation")
        actual_mode = protocol.V2_CODE_TO_LIGHT_MODE.get(raw[0])
        if mode == 0:
            self._require(actual_mode == 0, "The mouse did not retain the lighting mode")
        else:
            self._require(
                actual_mode == mode
                and raw[1] == raw_brightness
                and raw[2] == raw_speed,
                "The mouse did not retain the lighting settings",
            )
        self._apply_lighting(self.state, raw)
        return self.state.led_mode or 0, self.state.led_brightness or 0, self.state.led_speed or 0

    def set_profile(self, profile: int) -> int:
        self._require(not self.read_only, "Profiles are read-only on this mouse")
        self._require(1 <= profile <= 4, "Profile must be between 1 and 4")
        self.transport.set_profile(profile)
        actual = self._confirm_profile()
        self._require(actual == profile, f"The mouse kept profile {actual}")
        self.state = replace(self.state, profile=actual).without_feature_access()
        return profile

    def commit_settings(self) -> None:
        # The 0xff05 protocol writes the active profile directly; no v1 profile
        # bounce is needed.
        return

    # Memory blocks that describe the settings surface, at the addresses the
    # firmware itself documents (see docs/PROTOCOL.md).
    RAW_BLOCKS: tuple[tuple[int, int], ...] = (
        (0x0001, 66),  # DPI table: active index, count, eight stages
        (0x004A, 1),   # sensor sampling mode
        (0x004C, 3),   # LED mode, brightness, speed
        (0x0052, 30),  # six button records
    )

    def collect_raw_registers(self, start: int = 0, end: int = 0,
                              include_disabled: bool = True) -> dict[int, bytes | None]:
        """Read the 0xFF05 memory blocks for a support report (read-only).

        Without this a --raw report from a 0xFF05 mouse carried no device
        bytes at all, which is exactly the data the next model needs.
        """
        result: dict[int, bytes | None] = {}
        for address, length in self.RAW_BLOCKS:
            try:
                result[address] = self.transport.read_memory(address, length)
            except ProtocolError:
                result[address] = None
        self._downgrade_fixed_reply_model()
        return result


def probe_range_for_report(controller: Controller | V2Controller) -> MouseState:
    """Let explicit support reports include the current V1 range observation.

    This is intentionally not part of read_full/read_live. The normal report
    path already performs an explicit read-only refresh; a report is the one
    diagnostic where an unknown range value would defeat its purpose.
    """
    if isinstance(controller, V2Controller):
        return controller.state
    state = controller.state
    if state.feature_reasons.get("ultra_long_range") not in (
        "not probed yet",
        "no valid response",
    ):
        return state
    try:
        controller.probe_features(strict=False)
    except StaleSession:
        raise
    except (ProtocolError, OSError):
        logger.debug("optional Ultra Long Range probe for report failed", exc_info=True)
    return controller.state


for _controller in (Controller, V2Controller):
    for _write_name in _WRITE_METHODS:
        setattr(_controller, _write_name, _guard_read_only(getattr(_controller, _write_name)))


def controller_for(info: DeviceInfo, debug: bool = False) -> Controller | V2Controller:
    """Open the right controller for the discovered protocol generation."""
    if info.protocol == "v2":
        return V2Controller(info, debug=debug)
    return Controller(info, debug=debug)
