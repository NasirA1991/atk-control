"""Synthetic data and display formatting. Permission decisions stay in the app."""

from dataclasses import replace

from atk_control import capabilities, devices
from atk_control.worker import DemoWorker


def sample(a9=False):
    state = replace(DemoWorker._demo_state(), profile=1, polling_rate=1000)
    if a9:
        state = replace(
            state,
            protocol="v2",
            cid=2,
            mid=34,
            firmware="1.0.20",
            receiver_name="1K receiver",
            product_id=0x1216,
            receiver_pid=0x1216,
            usb_name="1K receiver",
            sensor_mode=None,
            led_mode=None,
            angle_enabled=None,
            angle_degrees=None,
            stage_colors=[],
            lod_code=6,
        )
    table = devices.V2_MODEL_BY_CIDMID if a9 else devices.MODEL_BY_CIDMID
    model = table[state.cid, state.mid]
    state.model_name, state.sensor = model.name, model.sensor
    capabilities.identify(state, model)
    caps = capabilities.resolve(state, model, devices.receiver_for(state.receiver_pid))
    return state, caps


def preview_rows(state, caps, index):
    """Project example values for the compact summary, never for dispatch."""
    if not state.can_write("profile"):
        return {}
    values = {}
    if state.can_write("dpi"):
        values["dpi"] = f"{(800, 1600, 1200)[index]:,} DPI"
    if state.can_write("polling"):
        hz = (4000, 2000, 1000)[index]
        if hz not in caps.polling_rates:
            hz = state.polling_rate
        if hz in caps.polling_rates:
            values["polling"] = f"{hz:,} Hz"
    if state.can_write("buttons") and all(b.readable for b in state.buttons):
        values["buttons"] = (
            "Side button 1 → Middle click",
            "Standard assignments",
            "Side button 2 → Back",
        )[index]
    if state.can_write("sensor_mode"):
        values["sensor_mode"] = ("Competitive", "Basic", "Basic")[index]
    if state.can_write("lift_off"):
        values["lift_off"] = f"{state.lod_mm:g} mm lift-off"
    debounce = (2, 4, 8)[index]
    if state.can_write("debounce") and debounce in caps.debounce_options:
        values["debounce"] = f"{debounce} ms debounce"
    if state.can_write("motion_sync"):
        values["motion_sync"] = "Motion Sync off" if index == 0 else "Motion Sync on"
    if state.can_write("lighting"):
        values["lighting"] = ("Off", "Steady", "Off")[index]
    return values
