"""On-demand, display-only settings records. No transport or restore operations."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from . import config, diagnostics
from .game_preview import preview_rows, snapshot_from_state, validate_snapshot
from .state import MouseState


def settings_ready(state: MouseState) -> bool:
    return bool(not state.telemetry_only and state.receiver_online is not False
                and state.stages_observed and state.polling_observed
                and state.profile in (1, 2, 3, 4))


def snapshot_path(state: MouseState, enrollment: str | None) -> Path:
    # Without a confirmed local enrollment the UI explicitly identifies the
    # shared model/connection slot. Never persist a pairing ID or serial.
    key = (enrollment, state.vendor_id, state.protocol, state.cid, state.mid,
           None if enrollment else state.product_id, state.profile)
    name = hashlib.sha256(json.dumps(key).encode()).hexdigest()
    return config.config_dir() / "settings-snapshots" / f"{name}.json"


def save_snapshot(path: Path, state: MouseState) -> dict:
    if not settings_ready(state):
        raise ValueError("A current profile, DPI and polling rate are required.")
    record = validate_snapshot(snapshot_from_state(state), slot=state.profile)
    diagnostics._write_export(path, json.dumps(record, ensure_ascii=False), unique=False)
    return record


def load_snapshot(path: Path, state: MouseState) -> dict | None:
    try:
        with path.open("rb") as stream:
            data = stream.read(65537)
    except FileNotFoundError:
        return None
    if len(data) > 65536:
        raise ValueError("Snapshot exceeds the size limit.")
    record = validate_snapshot(json.loads(data), slot=state.profile)
    if record["protocol"] != state.protocol:
        raise ValueError("Snapshot protocol mismatch.")
    return record


def distance(x: int, y: int) -> str:
    return f"{x:,}" if x == y else f"{x:,} × {y:,}"


def fields(record: dict) -> dict[str, str]:
    v = record["values"]
    result = {"Firmware": record["firmware"] or "—"}
    if "dpi" in v:
        result["DPI"] = distance(v["dpi"], v.get("dpi_y", v["dpi"]))
    if "polling_rate" in v:
        result["Polling rate"] = f'{v["polling_rate"]:,} Hz'
    for key, name in (("motion_sync", "Motion Sync"), ("ripple_control", "Ripple control"),
                      ("straight_line", "Straight-line correction"), ("performance_mode", "Performance mode"),
                      ("angle_enabled", "Rotation enabled")):
        if key in v:
            result[name] = "On" if v[key] else "Off"
    for key, name, unit in (("debounce_ms", "Debounce", " ms"), ("lod_mm", "Lift-off", " mm"),
                            ("sleep_seconds", "Sleep", " s"), ("angle_degrees", "Rotation", "°")):
        if key in v:
            result[name] = f"{v[key]:g}{unit}"
    if "lod_code" in v and "lod_mm" not in v:
        result["Lift-off"] = f'Level {v["lod_code"]}'
    if "sensor_mode" in v:
        result["Sensor mode"] = dict(preview_rows({"sensor_mode": v["sensor_mode"]}))["Sensor"]
    if "active_stage" in v:
        result["Active stage"] = str(v["active_stage"] + 1)
    for index, (x, y) in enumerate(v.get("stages", []), 1):
        result[f"Stage {index}"] = distance(x, y)
    for index, colour in enumerate(v.get("stage_colors", []), 1):
        result[f"Stage {index} colour"] = colour
    for button in v.get("buttons", []):
        result[button["name"] + " button"] = button["action"] if button["readable"] else "—"
    for name, value in preview_rows({k: val for k, val in v.items() if k.startswith("led_")}):
        if name == "Power and lighting":
            result["Lighting"] = value
    return result


def saved_at(record: dict) -> str:
    return time.strftime("%d %b %Y · %H:%M", time.localtime(record["captured_at"]))


def export_text(model: str, record: dict) -> str:
    lines = [f'{model} · Profile {record["profile"]}', f"Saved {saved_at(record)}", ""]
    lines.extend(f"{key:<26} {value}" for key, value in fields(record).items())
    return "\n".join(lines) + "\n"


def verification(state: MouseState) -> list[tuple[str, str | None]]:
    identified = state.cid is not None and state.mid is not None and state.support not in ("", "unknown")
    return [
        ("Mouse identified", state.connected_name if identified else None),
        ("Firmware", state.firmware or None),
        ("Battery", f"{state.battery}%" if state.battery is not None else None),
        ("DPI", distance(state.dpi, state.dpi_y) if state.stages_observed and not state.telemetry_only else None),
        ("Polling setting", f"{state.polling_rate:,} Hz" if state.polling_observed else None),
        ("Onboard profile", str(state.profile) if state.profile in (1, 2, 3, 4) else None),
        ("Receiver", "Connected" if state.via_receiver and state.receiver_online is not False else None),
        ("USB cable", "Connected" if state.wired and not state.via_receiver else None),
    ]
