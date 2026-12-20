"""Resolve reviewed permissions, vendor metadata and observed hardware rows."""

from __future__ import annotations

import re
from dataclasses import replace

from . import devices, protocol
from .hub_data import HUB, V1_ANGLE_MINIMUM, V1_XY_DPI_SENSORS
from .state import MouseState

WRITE_FEATURE = {
    "set_polling": "polling", "set_active_stage": "dpi",
    "set_active_stage_dpi": "dpi", "set_stage_dpi": "dpi",
    "set_stage_color": "stage_colors", "set_lift_off_code": "lift_off",
    "set_debounce": "debounce", "set_motion_sync": "motion_sync",
    "set_sleep": "sleep", "set_straight_line": "straight_line",
    "set_ripple": "ripple", "set_angle": "angle",
    "set_sensor_mode": "sensor_mode", "set_performance_mode": "sensor_mode",
    "set_button_action": "buttons", "reset_buttons": "buttons_reset",
    "add_stage": "stage_count", "remove_last_stage": "stage_count",
    "set_led_mode": "lighting", "set_profile": "profile", "commit_settings": "profile",
    "set_ultra_long_range": "ultra_long_range",
}

# The HUB sends SetFarDistanceMode directly and never pairs it with a profile
# save.  Do not infer a profile bounce from other V1 settings.
NO_PROFILE_COMMIT = frozenset({"set_ultra_long_range"})

# Keep existing model-specific LED paths with device evidence and regression
# coverage. HUB's DpiRgb exclusion does not describe individual stage colors.
LED_EXCEPTIONS = {("v1", 1, 3), ("v1", 1, 62), ("v2", 2, 1)}
WHEEL_MINIMUM = {(2, 134): (1, 0), (2, 135): (1, 0)}
V1_SENSOR_ALIASES = {"PAW3955": "PAW3955MASTER"}
ULTRA_LONG_RANGE = "ultra_long_range"


def identify(state: MouseState, model: devices.Model | None) -> None:
    """Vendor-only matches supply display metadata, never a Model or codec."""
    state.read_only = model is None or model.read_only
    state.support = model.support if model else "unknown"
    state.experimental = bool(model and model.experimental)
    state.telemetry_only = model is None
    if state.cid is None or state.mid is None or state.vendor_id not in protocol.SUPPORTED_VIDS:
        state.support = "unknown"
        state.read_only = True
        return
    entry = HUB.get((state.protocol, state.cid, state.mid))
    if entry:
        name, sensor, flags = entry
        state.vendor_flags = flags.copy()
        if model is None:
            state.model_name = name
            state.brand = name.split()[0] if name.startswith(("VXE ", "ATK ")) else ""
            state.sensor = sensor
            state.support = devices.SUPPORT_RECOGNISED
            state.experimental = True
            state.telemetry_only = True


def ultra_long_range_availability(state: MouseState, model: devices.Model | None) -> tuple[bool, str]:
    """Apply HUB's FarDistance feature map and the V1-only evidence boundary.

    An explicit vendor false is an exclusion.  A missing local profile cannot
    grant access.  The Bitmouse V2 command IDs mean different things and all
    currently curated V2 profiles explicitly disable this feature.
    """
    if state.cid is None or state.mid is None:
        return False, "identity is not known"
    entry = HUB.get((state.protocol, state.cid, state.mid))
    if entry is None:
        return False, "no matching HUB identity"
    if entry[2].get("FarDistance") is False:
        return False, "HUB excludes this feature for this model"
    if state.protocol != "v1":
        if state.protocol == "v2":
            return False, "Bitmouse V2 range control has not been independently verified"
        return False, "unsupported configuration protocol"
    if model is None or (model.cid, model.mid) != (state.cid, state.mid):
        return False, "a matching local model profile is required"
    if state.vendor_id not in protocol.SUPPORTED_VIDS:
        return False, "unsupported vendor ID"
    return True, ""


def meets_minimum(state: MouseState, table: dict[tuple[int, int], tuple[int, int]]) -> bool:
    if state.cid is None or state.mid is None:
        return False
    minimum = table.get((state.cid, state.mid))
    if minimum is None or not re.fullmatch(r"[0-9]{1,2}\.[0-9]{2}", state.firmware):
        return False
    return tuple(map(int, state.firmware.split("."))) >= minimum


def system_extras(state: MouseState, data: bytes) -> None:
    """Only decode checked fields from the already requested Compx row."""
    state.wheel_guard_ms = state.dpi_toggle_enabled = state.fast_trigger = None
    if state.protocol != "v1" or state.support == "unknown":
        return
    flags = state.vendor_flags
    wheel = state.cid == 1 and state.mid != 26
    wheel |= meets_minimum(state, WHEEL_MINIMUM)
    if wheel and flags.get("MouseBhop", True) and len(data) >= 8:
        units = protocol.decode_pair(data[6], data[7])
        if units is not None:
            state.wheel_guard_ms = units * 10
    mode = protocol.decode_pair(data[8], data[9]) if len(data) >= 10 else None
    if mode is not None:
        if flags.get("DpiToggle"):
            state.dpi_toggle_enabled = bool(mode & 128)
        if flags.get("FastTrigger"):
            state.fast_trigger = bool(mode & 1), bool(mode & 2)


def xy_dpi_allowed(state: MouseState) -> bool:
    """Apply HUB's model rule, including its Compx sensor-derived XyDpi step."""
    if state.vendor_flags.get("XyDpi") is False:
        return False
    if state.protocol == "v1":
        entry = (HUB.get(("v1", state.cid, state.mid))
                 if state.cid is not None and state.mid is not None else None)
        sensor = entry[1] if entry else state.sensor
        return V1_SENSOR_ALIASES.get(sensor, sensor) in V1_XY_DPI_SENSORS
    return state.vendor_flags.get("XyDpi", True)


def dpi_restriction(state: MouseState, caps: devices.Capabilities, x: int, y: int) -> str | None:
    """Check every serialized DPI pair, including copied or unchanged values."""
    if x != y and not state.can_write("xy_dpi"):
        return "Separate X/Y DPI is unavailable"
    if x not in caps.dpi_options or y not in caps.dpi_options:
        return f"{x}×{y} DPI is not supported by {caps.sensor.name}"
    return None


def resolve(state: MouseState, model: devices.Model | None,
            receiver: devices.Receiver | None) -> devices.Capabilities:
    """Project the same feature decisions into legacy flags and range lists."""
    v2 = state.protocol == "v2"
    table = devices.V2_MODEL_BY_CIDMID if v2 else devices.MODEL_BY_CIDMID
    if (model is None or model.support not in (devices.SUPPORT_VERIFIED, devices.SUPPORT_EXPERIMENTAL)
            or state.protocol not in ("v1", "v2")
            or state.vendor_id not in protocol.SUPPORTED_VIDS
            or (state.cid, state.mid) != (model.cid, model.mid)
            or table.get((model.cid, model.mid)) != model):
        state.read_only = True
    if receiver is None and state.via_receiver:
        receiver = devices.Receiver(state.product_id, "Unknown receiver", 1000)
    elif v2 and model and receiver is None:
        receiver = devices.Receiver(0, "USB cable", model.max_polling)
    caps = devices.capabilities_for(
        model=model, receiver=receiver, usb_name=state.usb_name,
        active_polling=state.polling_rate if state.polling_observed else 1000,
    )
    caps.name, caps.brand = state.model_name, state.brand
    if state.vendor_flags.get("noZeroKeyDebounce"):
        caps.debounce_options = [v for v in caps.debounce_options if v]
    if state.telemetry_only:
        caps.polling_rates = []
        caps.dpi_options = []
    access: dict[str, str] = {}
    reasons: dict[str, str] = {}

    def decide(key: str, observed: bool, allowed: bool = True,
               reason: str = "model or protocol restriction") -> bool:
        if not observed:
            access[key], reasons[key] = "unavailable", "no valid response"
        elif not allowed:
            access[key], reasons[key] = "read-only", reason
        elif state.read_only or state.telemetry_only:
            access[key], reasons[key] = "read-only", "identity not approved for writes"
        elif state.profile not in (1, 2, 3, 4):
            access[key], reasons[key] = "read-only", "cannot save without a valid profile"
        elif state.receiver_online is False:
            access[key], reasons[key] = "read-only", "receiver offline"
        else:
            access[key] = "writable"
        return access[key] == "writable"

    dpi = state.stages_observed and bool(state.stages)
    codec = bool(model and model.dpi_writable)
    state.dpi_writable = decide("dpi", dpi, codec, "unverified sensor codec")
    decide("xy_dpi", dpi, codec and xy_dpi_allowed(state), "X and Y must match on this model")
    caps.bottom_button &= state.vendor_flags.get("BottomButton", True)
    state.supports_stage_count = decide("stage_count", dpi, codec and not v2)
    caps.stage_colors &= dpi and len(state.stage_colors) == len(state.stages)
    state.supports_stage_colors = caps.stage_colors
    decide("stage_colors", caps.stage_colors, codec)
    decide("polling", state.polling_observed and not state.telemetry_only)
    caps.profiles = state.profile in (1, 2, 3, 4)
    decide("profile", caps.profiles)
    decide("lift_off", state.lod_code is not None,
           any(code == state.lod_code for code, _ in caps.lift_off_choices),
           "current lift-off level cannot be restored")
    for key, value in (("motion_sync", state.motion_sync),
                       ("sleep", state.sleep_seconds), ("straight_line", state.straight_line),
                       ("ripple", state.ripple_control)):
        decide(key, value is not None)
    decide("debounce", state.debounce_ms is not None,
           state.vendor_flags.get("KeyDebounceDelay", True))
    caps.angle &= (not v2 and state.angle_degrees is not None and state.angle_enabled is not None
                   and state.vendor_flags.get("SensorAngle", True))
    state.supports_angle = caps.angle
    gated = (state.cid is not None and state.mid is not None
             and (state.cid, state.mid) in V1_ANGLE_MINIMUM)
    decide("angle", caps.angle, not gated or meets_minimum(state, V1_ANGLE_MINIMUM),
           "firmware below HUB minimum or unknown")
    caps.performance_mode = state.sensor_mode is not None and (not v2 or caps.performance_mode)
    state.supports_performance_mode = caps.performance_mode
    caps.sensor_max &= caps.performance_mode and state.vendor_flags.get("AthleticsMax", True)
    state.supports_sensor_max = caps.sensor_max
    decide("sensor_mode", caps.performance_mode)
    decide("sensor_max", caps.performance_mode, caps.sensor_max)
    caps.dpi_lighting &= state.led_mode is not None
    state.supports_lighting = caps.dpi_lighting
    led_allowed = (state.vendor_flags.get("DpiRgb", True)
                   or (state.protocol, state.cid, state.mid) in LED_EXCEPTIONS)
    decide("lighting", caps.dpi_lighting, led_allowed, "HUB excludes DPI lighting")
    caps.button_remap &= any(b.readable for b in state.buttons)
    state.supports_button_remap = decide("buttons", bool(state.buttons), caps.button_remap)
    restorable = not v2 or all(button.action_id for button in state.buttons)
    decide("buttons_reset", bool(state.buttons), caps.button_remap and restorable,
           "cannot restore custom or unreadable assignments" if not restorable
           else "button remapping unavailable")
    for key, observed in (("wheel_guard", state.wheel_guard_ms), ("dpi_toggle", state.dpi_toggle_enabled),
                          ("fast_trigger", state.fast_trigger)):
        decide(key, observed is not None, False, "discovery only")
    range_allowed, range_reason = ultra_long_range_availability(state, model)
    if not range_allowed:
        access[ULTRA_LONG_RANGE] = "unavailable"
        reasons[ULTRA_LONG_RANGE] = range_reason
    elif not state.ultra_long_range_checked:
        access[ULTRA_LONG_RANGE] = "unavailable"
        reasons[ULTRA_LONG_RANGE] = "not probed yet"
    else:
        decide(ULTRA_LONG_RANGE, state.ultra_long_range is not None)
    state.feature_access, state.feature_reasons = access, reasons
    return caps


def snapshot_ranges(state: MouseState) -> devices.Capabilities:
    """Rebuild missing range metadata without modifying the published snapshot."""
    table = devices.V2_MODEL_BY_CIDMID if state.protocol == "v2" else devices.MODEL_BY_CIDMID
    model = None
    if state.cid is not None and state.mid is not None:
        model = table.get((state.cid, state.mid))
    receiver = devices.receiver_for(state.receiver_pid or state.product_id, state.receiver_name)
    copy = replace(state)
    identify(copy, model)
    return resolve(copy, model, receiver if state.via_receiver else None)


def summary(state: MouseState) -> list[str]:
    lines = []
    for key, access in state.feature_access.items():
        reason = state.feature_reasons.get(key)
        lines.append(f"{key}: {access}" + (f" ({reason})" if reason else ""))
    for key, enabled in state.advertised.items():
        lines.append(f"{key}: {'advertised' if enabled else 'not advertised'}")
    return lines
