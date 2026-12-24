"""Pure profile snapshot validation and display formatting.

The snapshot is a cache of the last observed active bank.  It is never used to
write settings.  Field-level scope (per profile, shared or unverified) has not
been established for the supported models, so the UI must keep the unverified
storage-scope warning until owner hardware tests exist.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from typing import Any, Iterable, Mapping, Sequence

from .controller import DEFAULT_BUTTON_ACTIONS
from .state import MouseState

SNAPSHOT_VERSION = 1
PROFILE_SCOPE_NOTE = (
    "Some settings may be shared across profiles. This preview shows the last values the mouse reported."
)

_SENSOR_MODE_LABELS = {
    0: "Basic",
    1: "Competitive",
    2: "Competitive MAX",
    3: "Competitive MAX 13K (read-only)",
}
_LED_MODE_LABELS = {0: "Off", 1: "Steady", 2: "Breathing"}
_LED_BRIGHTNESS_LABELS = {0: "Low", 1: "Medium", 2: "High"}
_LED_SPEED_LABELS = {0: "Slow", 1: "Medium", 2: "Fast"}

_BOOL_VALUES = {
    "motion_sync",
    "ripple_control",
    "straight_line",
    "angle_enabled",
    "performance_mode",
}
_INT_VALUES = {
    "dpi",
    "dpi_y",
    "active_stage",
    "stage_count",
    "polling_rate",
    "lod_code",
    "debounce_ms",
    "sleep_seconds",
    "sensor_mode",
    "led_mode",
    "led_brightness",
    "led_speed",
}
_INT_LIMITS = {
    "dpi": (1, 1_000_000),
    "dpi_y": (1, 1_000_000),
    "active_stage": (0, 7),
    "stage_count": (1, 8),
    "polling_rate": (1, 1_000_000),
    "lod_code": (0, 255),
    "debounce_ms": (0, 250),
    "sleep_seconds": (0, 86_400),
    "sensor_mode": (0, 15),
    "led_mode": (0, 2),
    "led_brightness": (0, 2),
    "led_speed": (0, 2),
}


def _valid_text(value: object, limit: int) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= limit
        and not any(ord(char) < 0x20 or ord(char) == 0x7F for char in value)
    )


def _normalize_int(value: object, minimum: int, maximum: int) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < minimum
        or value > maximum
    ):
        raise ValueError("Profile snapshot contains an invalid integer.")
    return value


def _normalize_bool(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("Profile snapshot contains an invalid flag.")
    return value


def _normalize_float(value: object) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError("Profile snapshot contains an invalid number.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Profile snapshot contains a non-finite number.")
    return number


def _normalize_buttons(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError("Profile snapshot contains invalid buttons.")
    result: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("Profile snapshot contains invalid buttons.")
        name = item.get("name")
        action = item.get("action")
        action_id = item.get("action_id", "")
        readable = item.get("readable", True)
        if not _valid_text(name, 80) or not _valid_text(action, 120):
            raise ValueError("Profile snapshot contains invalid buttons.")
        if not _valid_text(action_id, 40):
            raise ValueError("Profile snapshot contains invalid buttons.")
        if not isinstance(readable, bool):
            raise ValueError("Profile snapshot contains invalid buttons.")
        result.append({
            "name": name,
            "action": action,
            "action_id": action_id,
            "readable": readable,
        })
    return result


def _normalize_values(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Profile snapshot values are invalid.")
    values: dict[str, Any] = {}
    for key in _INT_VALUES:
        if key in raw and raw[key] is not None:
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError("Profile snapshot contains an invalid integer.")
            minimum, maximum = _INT_LIMITS[key]
            values[key] = _normalize_int(value, minimum, maximum)
    for key in _BOOL_VALUES:
        if key in raw and raw[key] is not None:
            values[key] = _normalize_bool(raw[key])
    if "lod_mm" in raw and raw["lod_mm"] is not None:
        values["lod_mm"] = _normalize_float(raw["lod_mm"])
    if "angle_degrees" in raw and raw["angle_degrees"] is not None:
        values["angle_degrees"] = _normalize_float(raw["angle_degrees"])
    if "stages" in raw and raw["stages"] is not None:
        stages = raw["stages"]
        if not isinstance(stages, list) or len(stages) > 8:
            raise ValueError("Profile snapshot contains invalid DPI stages.")
        normalized_stages: list[list[int]] = []
        for stage in stages:
            if not isinstance(stage, (list, tuple)) or len(stage) != 2:
                raise ValueError("Profile snapshot contains invalid DPI stages.")
            normalized_stages.append([
                _normalize_int(stage[0], 1, 1_000_000),
                _normalize_int(stage[1], 1, 1_000_000),
            ])
        values["stages"] = normalized_stages
    if "stage_colors" in raw and raw["stage_colors"] is not None:
        colors = raw["stage_colors"]
        if not isinstance(colors, list) or len(colors) > 8:
            raise ValueError("Profile snapshot contains invalid stage colours.")
        normalized_colors: list[str] = []
        for color in colors:
            if not isinstance(color, str) or len(color) not in (7, 9) or not color.startswith("#"):
                raise ValueError("Profile snapshot contains invalid stage colours.")
            if any(char not in "0123456789abcdefABCDEF" for char in color[1:]):
                raise ValueError("Profile snapshot contains invalid stage colours.")
            normalized_colors.append(color)
        values["stage_colors"] = normalized_colors
    if "buttons" in raw and raw["buttons"] is not None:
        values["buttons"] = _normalize_buttons(raw["buttons"])
    return values


def _value_signature(values: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        values, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def values_from_state(state: MouseState) -> dict[str, Any]:
    """Extract only displayable, previewable settings from a confirmed state."""
    values: dict[str, Any] = {
        "dpi": int(state.dpi),
        "dpi_y": int(state.dpi_y),
        "active_stage": int(state.active_stage),
        "stage_count": int(state.stage_count),
        "polling_rate": int(state.polling_rate),
    }
    if state.stages:
        values["stages"] = [[int(x), int(y)] for x, y in state.stages[:8]]
    if state.stage_colors:
        values["stage_colors"] = [str(color) for color in state.stage_colors[:8]]
    optional_ints = {
        "lod_code": state.lod_code,
        "debounce_ms": state.debounce_ms,
        "sleep_seconds": state.sleep_seconds,
        "sensor_mode": state.sensor_mode,
        "led_mode": state.led_mode,
        "led_brightness": state.led_brightness,
        "led_speed": state.led_speed,
    }
    for key, value in optional_ints.items():
        if value is not None:
            values[key] = int(value)
    if state.lod_mm is not None:
        values["lod_mm"] = float(state.lod_mm)
    optional_bools = {
        "motion_sync": state.motion_sync,
        "ripple_control": state.ripple_control,
        "straight_line": state.straight_line,
        "angle_enabled": state.angle_enabled,
        "performance_mode": state.performance_mode,
    }
    for key, value in optional_bools.items():
        if value is not None:
            values[key] = bool(value)
    if state.angle_degrees is not None:
        values["angle_degrees"] = float(state.angle_degrees)
    if state.buttons:
        values["buttons"] = [
            {
                "name": button.name,
                "action": button.action,
                "action_id": button.action_id,
                "readable": bool(button.readable),
            }
            for button in state.buttons[:8]
        ]
    return values


def snapshot_from_state(state: MouseState, now: float | None = None) -> dict[str, Any]:
    if state.profile not in (1, 2, 3, 4):
        raise ValueError("No valid active profile is available for a snapshot.")
    values = values_from_state(state)
    return {
        "version": SNAPSHOT_VERSION,
        "captured_at": float(time.time() if now is None else now),
        "profile": int(state.profile),
        "firmware": str(state.firmware or ""),
        "receiver_pid": state.receiver_pid,
        "protocol": str(state.protocol or ""),
        "signature": _value_signature(values),
        "values": values,
    }


def validate_snapshot(raw: object, *, slot: int | None = None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Profile snapshot is invalid.")
    if raw.get("version") != SNAPSHOT_VERSION:
        raise ValueError("Profile snapshot version is invalid.")
    captured_at = raw.get("captured_at")
    if (
        not isinstance(captured_at, (int, float))
        or isinstance(captured_at, bool)
        or not math.isfinite(float(captured_at))
        or float(captured_at) < 0
    ):
        raise ValueError("Profile snapshot timestamp is invalid.")
    profile = raw.get("profile")
    if isinstance(profile, bool) or not isinstance(profile, int) or profile not in (1, 2, 3, 4):
        raise ValueError("Profile snapshot profile is invalid.")
    if slot is not None and profile != slot:
        raise ValueError("Profile snapshot does not match its slot.")
    firmware = raw.get("firmware", "")
    if not _valid_text(firmware, 128):
        raise ValueError("Profile snapshot firmware is invalid.")
    receiver_pid = raw.get("receiver_pid")
    if receiver_pid is not None:
        if (
            isinstance(receiver_pid, bool)
            or not isinstance(receiver_pid, int)
            or not 0 <= receiver_pid <= 0xFFFFFFFF
        ):
            raise ValueError("Profile snapshot receiver is invalid.")
    protocol = raw.get("protocol", "")
    if not _valid_text(protocol, 32):
        raise ValueError("Profile snapshot protocol is invalid.")
    values = _normalize_values(raw.get("values"))
    signature = raw.get("signature")
    if not _valid_signature(signature) or signature != _value_signature(values):
        raise ValueError("Profile snapshot signature is invalid.")
    return {
        "version": SNAPSHOT_VERSION,
        "captured_at": float(captured_at),
        "profile": profile,
        "firmware": firmware,
        "receiver_pid": receiver_pid,
        "protocol": protocol,
        "signature": signature,
        "values": values,
    }


def _valid_signature(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdefABCDEF" for char in value)
    )


def snapshot_is_stale(snapshot: Mapping[str, Any], state: MouseState) -> str | None:
    """Return a user-facing reason when a cached snapshot predates the mouse."""
    if snapshot.get("protocol") and state.protocol and snapshot["protocol"] != state.protocol:
        return "Captured with a different protocol."
    if snapshot.get("firmware") and state.firmware and snapshot["firmware"] != state.firmware:
        return "Captured before a firmware change."
    if snapshot.get("receiver_pid") != state.receiver_pid:
        return "Captured with a different receiver or link."
    return None


def format_age(captured_at: float, now: float | None = None) -> str:
    current = time.time() if now is None else now
    age = max(0.0, current - float(captured_at))
    if age < 60:
        return "just now"
    if age < 3600:
        return f"{int(age // 60)} min ago"
    if age < 86400:
        return f"{int(age // 3600)} h ago"
    if age < 7 * 86400:
        return f"{int(age // 86400)} d ago"
    return time.strftime("%Y-%m-%d", time.localtime(float(captured_at)))


def _buttons_summary(buttons: Sequence[Mapping[str, Any]]) -> str:
    readable = [item for item in buttons if item.get("readable", True)]
    if not readable:
        return ""
    custom: list[Mapping[str, Any]] = []
    for index, item in enumerate(readable):
        default = DEFAULT_BUTTON_ACTIONS[index] if index < len(DEFAULT_BUTTON_ACTIONS) else None
        if item.get("action_id") != default:
            custom.append(item)
    if not custom:
        return "Standard assignments"
    first = custom[0]
    answer = f"{first.get('name', 'Button')} → {first.get('action', 'Unknown')}"
    if len(custom) > 1:
        answer += f" (+{len(custom) - 1})"
    return answer


def _join(parts: Iterable[str]) -> str:
    return " · ".join(part for part in parts if part)


def preview_rows(values: Mapping[str, Any]) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    dpi_parts: list[str] = []
    if isinstance(values.get("dpi"), int):
        if isinstance(values.get("dpi_y"), int) and values["dpi_y"] != values["dpi"]:
            dpi_parts.append(f"{values['dpi']:,} × {values['dpi_y']:,} DPI")
        else:
            dpi_parts.append(f"{values['dpi']:,} DPI")
    if isinstance(values.get("polling_rate"), int):
        dpi_parts.append(f"{values['polling_rate']:,} Hz")
    if dpi_parts:
        rows.append(("DPI and report rate", " · ".join(dpi_parts)))
    if values.get("buttons"):
        buttons = _buttons_summary(values["buttons"])
        if buttons:
            rows.append(("Buttons", buttons))
    sensor_parts: list[str] = []
    mode = values.get("sensor_mode")
    if isinstance(mode, int):
        sensor_parts.append(_SENSOR_MODE_LABELS.get(mode, f"mode {mode}"))
    if isinstance(values.get("lod_mm"), (int, float)):
        sensor_parts.append(f"{float(values['lod_mm']):g} mm lift-off")
    elif isinstance(values.get("lod_code"), int):
        sensor_parts.append(f"lift-off level {values['lod_code']}")
    if values.get("performance_mode") is True:
        sensor_parts.append("Performance mode")
    elif values.get("performance_mode") is False:
        sensor_parts.append("Performance mode off")
    if sensor_parts:
        rows.append(("Sensor", _join(sensor_parts)))
    click_parts: list[str] = []
    if isinstance(values.get("debounce_ms"), int):
        click_parts.append(f"{values['debounce_ms']} ms debounce")
    if click_parts:
        rows.append(("Click response", _join(click_parts)))
    motion_parts: list[str] = []
    for key, label in (
        ("motion_sync", "Motion Sync"),
        ("ripple_control", "Ripple control"),
        ("straight_line", "Straight-line correction"),
    ):
        value = values.get(key)
        if isinstance(value, bool):
            motion_parts.append(f"{label} {'on' if value else 'off'}")
    angle = values.get("angle_degrees")
    if isinstance(angle, (int, float)):
        if values.get("angle_enabled"):
            motion_parts.append(f"Rotation {float(angle):g}°")
        else:
            motion_parts.append(f"Rotation off (saved {float(angle):g}°)")
    if motion_parts:
        rows.append(("Motion", _join(motion_parts)))
    lighting_parts: list[str] = []
    mode = values.get("led_mode")
    if isinstance(mode, int):
        label = _LED_MODE_LABELS.get(mode, f"mode {mode}")
        if mode == 0:
            lighting_parts.append("Off")
        else:
            extras: list[str] = []
            brightness = values.get("led_brightness")
            if isinstance(brightness, int):
                extras.append(f"{_LED_BRIGHTNESS_LABELS.get(brightness, str(brightness)).lower()} brightness")
            speed = values.get("led_speed")
            if isinstance(speed, int):
                extras.append(f"{_LED_SPEED_LABELS.get(speed, str(speed)).lower()} speed")
            lighting_parts.append(_join([label, *extras]))
    sleep = values.get("sleep_seconds")
    if isinstance(sleep, int):
        lighting_parts.append("Sleep " + (f"{sleep // 60} min" if sleep and sleep % 60 == 0 else ("Off" if not sleep else f"{sleep} s")))
    if lighting_parts:
        rows.append(("Power and lighting", _join(lighting_parts)))
    return rows


def summary_line(values: Mapping[str, Any]) -> str:
    parts: list[str] = []
    if isinstance(values.get("dpi"), int):
        if isinstance(values.get("dpi_y"), int) and values["dpi_y"] != values["dpi"]:
            parts.append(f"{values['dpi']:,} × {values['dpi_y']:,} DPI")
        else:
            parts.append(f"{values['dpi']:,} DPI")
    if isinstance(values.get("polling_rate"), int):
        parts.append(f"{values['polling_rate']:,} Hz")
    return " · ".join(parts) if parts else "—"


def snapshot_values(snapshot: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not isinstance(snapshot, Mapping):
        return {}
    values = snapshot.get("values")
    return values if isinstance(values, Mapping) else {}


def pretty_age(captured_at: float, now: float | None = None) -> str:
    return format_age(captured_at, now)
