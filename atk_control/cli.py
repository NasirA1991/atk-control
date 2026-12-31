"""Headless CLI: atkctl."""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import capabilities, config, devices
from .controller import (
    BUTTON_ACTION_ORDER,
    Controller,
    V2Controller,
    controller_for,
    probe_range_for_report,
)
from .game_profiles import (
    GameProfileStore,
    names_for_device,
    profile_choice_label,
)
from .logging_setup import configure as configure_logging
from .protocol import (
    DeviceNotFound,
    PermissionDenied,
    ProtocolError,
    discover,
    discover_all,
)
from .state import MouseState, read_only_reason

logger = logging.getLogger(__name__)


def _local_profile_names(controller, state) -> tuple[str, ...] | None:
    """Resolve automatically matched local names without writing any data."""
    try:
        store = GameProfileStore.load()
        return names_for_device(store, state, getattr(controller, "info", None))
    except Exception:
        logger.debug("local profile names unavailable", exc_info=True)
        return None


def _state_dict(state: MouseState) -> dict:
    data = dataclasses.asdict(state)
    if data.get("rf_id"):
        data["rf_id"] = data["rf_id"][:2] + "••••••"
    return data


class _PersistingController:
    """Delegate to Controller and flush onboard storage after each write."""

    # Keep this facade in step with the controller's write map.  Selecting a
    # profile is a bank switch, not a setting, so it does not need a commit.
    WRITE_METHODS = (
        set(capabilities.WRITE_FEATURE)
        - {"commit_settings", "set_profile"}
        - set(capabilities.NO_PROFILE_COMMIT)
    )

    def __init__(self, inner: Controller | V2Controller) -> None:
        self._inner = inner

    def __getattr__(self, name):
        value = getattr(self._inner, name)
        if name in self.WRITE_METHODS:
            def persist(*args, **kwargs):
                if getattr(self._inner, "read_only", False):
                    raise ProtocolError(
                        "this mouse is read-only until its transport is verified"
                    )
                result = value(*args, **kwargs)
                self._inner.commit_settings()
                return result
            return persist
        return value


def _open(path: str | None = None, debug: bool = False) -> Controller | V2Controller:
    candidates = discover()
    if path:
        candidates = [c for c in candidates if c.path == path]
        if not candidates:
            raise ProtocolError(f"{path} is not an ATK/VXE configuration interface")
    errors: list[str] = []
    denied: list[str] = []
    for info in candidates:
        controller = controller_for(info, debug=debug)
        try:
            controller.open()
        except PermissionDenied as exc:
            denied.append(str(exc))
            continue
        except (ProtocolError, OSError) as exc:
            receiver = devices.receiver_for(info.product_id, info.product_name)
            if info.is_receiver:
                link = receiver.name if receiver else info.product_name
                detail = str(exc)
                if "paired mouse" in detail.lower():
                    errors.append(
                        f"Receiver {link} is connected, but the paired mouse is asleep "
                        "or out of range. Move the mouse to wake it."
                    )
                else:
                    errors.append(f"Receiver {link}: {detail}")
            else:
                errors.append(f"{info.product_name}: {exc}")
            continue
        return _PersistingController(controller)  # type: ignore[return-value]
    if denied:
        raise PermissionDenied(denied[0])
    if errors:
        raise ProtocolError(errors[0])
    raise DeviceNotFound(
        "No supported ATK/VXE mouse or receiver found. "
        "Run `atkctl scan --all` to inspect unrecognised HID interfaces."
    )


def _print_scan(all_devices: bool = False) -> int:
    candidates = discover_all() if all_devices else discover()
    if not candidates:
        if all_devices:
            print("No ATK/VXE HID interfaces found.")
        else:
            print("No supported ATK/VXE configuration interface found. "
                  "Run `atkctl scan --all` to list unrecognised interfaces.")
        return 1
    for info in candidates:
        access = "read/write" if info.accessible else "no permission"
        kind = "receiver" if info.is_receiver else "HID"
        if info.supported and info.protocol == "v2":
            status = "supported (0xFF05)"
        elif info.supported:
            status = "supported"
        else:
            status = f"unsupported: {info.unsupported_reason}"
        print(f"{info.path}  {info.vendor_id:04x}:{info.product_id:04x}  "
              f"{kind:8}  {info.product_name}  [{access}]  {status}")
    return 0


def _write_discovery(args, reason: str) -> int:
    diag = _diagnostics()
    interfaces = discover_all()
    text = diag.discovery_report_text(reason=reason, interfaces=interfaces)
    automatic = args.command == "support" and not args.output
    if automatic:
        args.output = diag.discovery_filename()
    if args.output:
        try:
            path = diag.write_discovery_report(
                args.output,
                reason=reason,
                interfaces=interfaces,
                unique=automatic,
            )
        except OSError as exc:
            print(
                f"atkctl: could not write discovery report to {args.output}: {exc}",
                file=sys.stderr,
            )
            return 1
        print(f"Discovery report saved to {path}")
        print("Attach it to the device-support issue so maintainers can identify the protocol.")
    else:
        print(text)
    print(f"\nSupport request: {config.SUPPORT_URL}")
    return 0


def _caps_text(caps: devices.Capabilities) -> str:
    lines = [
        f"Model:          {caps.name}",
        f"Brand:          {caps.brand}",
        f"Sensor:         {caps.sensor.name} ({caps.sensor.family})",
        f"DPI range:      {caps.sensor.min_dpi}-{caps.sensor.max_dpi}",
        f"Polling rates:  {', '.join(str(v) for v in caps.polling_rates)} Hz",
        f"Link ceiling:   {caps.link_ceiling} Hz",
        f"Receiver:       {caps.receiver.name if caps.receiver else 'wired/direct'}",
    ]
    return "\n".join(lines)


def _print_discovery(state: MouseState) -> None:
    if state.ultra_long_range is not None:
        print(f"Ultra Long Range Mode: {_onoff(state.ultra_long_range)}")
    if state.wheel_guard_ms is not None:
        guard = f"{state.wheel_guard_ms} ms" if state.wheel_guard_ms else "off"
        print(f"Wheel guard: {guard} (experimental readback)")
    if state.dpi_toggle_enabled is not None:
        print(f"DPI toggle : {_onoff(state.dpi_toggle_enabled)} (experimental readback)")
    if state.fast_trigger is not None:
        left, right = state.fast_trigger
        print(f"Fast trigger: left {_onoff(left)}, right {_onoff(right)} (experimental readback)")


def _status(controller: Controller | V2Controller, as_json: bool) -> int:
    state = controller.read_full()
    caps = controller.caps
    if as_json:
        payload = _state_dict(state)
        payload["connection"] = state.link_label
        payload["link_ceiling"] = caps.link_ceiling
        payload["supported_polling_rates"] = caps.polling_rates
        payload["dpi_min"] = caps.sensor.min_dpi
        payload["dpi_max"] = caps.sensor.max_dpi
        if state.telemetry_only:
            for key in ("dpi", "dpi_y", "dpi_min", "dpi_max", "active_stage", "stage_count",
                        "link_ceiling", "polling_rate"):
                payload[key] = None
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    display = state.model_name
    if state.brand and not display.lower().startswith(state.brand.lower()):
        display = f"{state.brand} {display}"
    print(f"Mouse      : {display}")
    usb_kind = "receiver" if state.via_receiver else "cable"
    print(f"USB        : {state.vendor_id:04x}:{state.product_id:04x} ({usb_kind})")
    print(f"Link       : {state.link_label}")
    print(f"Battery    : {state.battery if state.battery is not None else '?'}%"
          + (" charging" if state.charging else ""))
    if state.profile is not None:
        names = _local_profile_names(controller, state)
        label = (
            profile_choice_label(names, state.profile)
            if names
            else f"Profile {state.profile}"
        )
        print(f"Profile    : {label}")
    if state.voltage_mv:
        print(f"Voltage    : {state.voltage_mv} mV")
    firmware = state.firmware or (
        "not forwarded by the receiver" if state.via_receiver else "unknown"
    )
    print(f"Firmware   : {firmware}")
    if state.dongle_firmware:
        print(f"Dongle fw  : {state.dongle_firmware}")
    support = state.support
    if not support and state.experimental:
        # Older state snapshots carry only the boolean.
        support = "recognised"
    if state.read_only or state.telemetry_only:
        print(f"Support    : {read_only_reason(state)}")
    elif support == "recognised":
        print("Support    : recognised / read-only (no hardware report yet)")
    elif support == "experimental":
        print("Support    : experimental (writable, not verified control-by-control)")
    elif support == "verified":
        print("Support    : verified (tested on this model, evidence recorded)")
    if not state.dpi_writable and not state.read_only:
        print("DPI writes : disabled", state.feature_reasons.get("dpi", ""))
    _print_discovery(state)
    if state.telemetry_only:
        print("Settings   : unavailable (read-only discovery)")
        return 0
    print(f"DPI        : {state.dpi} x {state.dpi_y}  (stage {state.active_stage + 1}/{state.stage_count})")
    print(f"Polling    : {state.polling_rate} Hz")
    print(f"Motion sync: {_onoff(state.motion_sync)}")
    print(f"Ripple     : {_onoff(state.ripple_control)}")
    if state.sensor_mode is not None:
        print(f"Sensor mode: {_sensor_mode_label(state.sensor_mode)}")
    if state.lod_mm is not None:
        print(f"Lift-off   : {state.lod_mm:.1f} mm")
    elif state.lod_code is not None:
        # The 0xFF05 firmware stores a vendor level, not millimetres, and the
        # level-to-distance table is only known for some models.
        print(f"Lift-off   : level {state.lod_code} (unmapped)")
    else:
        print("Lift-off   : unknown")
    print(f"Debounce   : {state.debounce_ms} ms" if state.debounce_ms is not None else "Debounce   : unknown")
    print(f"Sleep      : {state.sleep_seconds} s" if state.sleep_seconds else "Sleep      : unknown")
    return 0


def _battery_dict(state: MouseState) -> dict:
    return {
        "model": state.connected_name,
        "battery": state.battery,
        "charging": state.charging,
        "voltage_mv": state.voltage_mv,
        "polling_rate": None if state.telemetry_only else state.polling_rate,
    }


def _battery_text(state: MouseState) -> str:
    if state.battery is None:
        text = "Battery: unknown"
    else:
        text = f"Battery: {state.battery}%"
        if state.charging:
            text += " (charging)"
    if state.voltage_mv:
        text += f"  {state.voltage_mv} mV"
    return text


def _battery(controller: Controller | V2Controller, as_json: bool) -> int:
    state = controller.read_live()
    if as_json:
        print(json.dumps(_battery_dict(state), ensure_ascii=False))
    else:
        print(_battery_text(state))
    return 0


def _watch(controller: Controller | V2Controller, interval: float, count: int | None,
           as_json: bool) -> int:
    seen = 0
    while count is None or seen < count:
        state = controller.read_live()
        if as_json:
            payload = _battery_dict(state)
            payload["timestamp"] = datetime.now().astimezone().isoformat(timespec="seconds")
            print(json.dumps(payload, ensure_ascii=False))
        else:
            stamp = datetime.now().strftime("%H:%M:%S")
            battery = "?" if state.battery is None else f"{state.battery}%"
            charging = "+" if state.charging else ""
            rate = "" if state.telemetry_only else f"  {state.polling_rate:>4} Hz"
            print(f"[{stamp}] {state.connected_name:<18} {battery + charging:>5}{rate}")
        seen += 1
        if count is not None and seen >= count:
            break
        time.sleep(interval)
    return 0


def _detect_games(args) -> int:
    """Observe local Steam title activity.  No mouse or launcher is opened."""
    if config.in_flatpak():
        print("atkctl: Steam launch detection is unavailable inside Flatpak.", file=sys.stderr)
        return 1
    import signal

    import gi

    gi.require_version("GLib", "2.0")
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLib, GLibUnix

    from .game_detection import (
        TITLE_CONNECTING,
        TITLE_DISCONNECTED,
        TITLE_OFF,
        TITLE_UNAVAILABLE,
        TITLE_UNKNOWN,
        TITLE_WATCHING,
        SteamScopeObserver,
        TitleDetectionController,
        TitleDetectionRule,
        TitleLink,
        detectable_title,
    )
    from .game_steam_log import SteamProcessLogObserver

    store = GameProfileStore.load()
    if not store.writable and store.error:
        print(f"atkctl: {store.error}", file=sys.stderr)
        return 1
    records = {game.id: game for game in store.game_records()}
    linked_slots: dict[str, int] = {}
    for summary in store.summaries():
        for game_id, slot in store.links(summary.id).items():
            linked_slots.setdefault(game_id, slot)
    selected = records.values() if args.all else (
        records[game_id] for game_id in linked_slots if game_id in records
    )
    links: list[TitleLink] = []
    titles: dict[str, list[str]] = {}
    for game in selected:
        if not detectable_title(game.provider, game.provider_id):
            continue
        links.append(
            TitleLink(
                game.provider,
                game.provider_id,
                game.title,
                linked_slots.get(game.id, 1),
            )
        )
        bucket = titles.setdefault(game.provider_id, [])
        if game.title not in bucket:
            bucket.append(game.title)
    if not links:
        scope = "Steam games in the local library" if args.all else "linked Steam games"
        print(
            f"atkctl: no {scope} were found. Add or link a Steam title first "
            "in Game Profiles, or use --all.",
            file=sys.stderr,
        )
        return 1

    def log_factory(callback, wanted):
        return SteamProcessLogObserver(
            callback,
            path=args.log,
            wanted_app_ids=wanted,
        )

    def scope_factory(callback, wanted):
        return SteamScopeObserver(callback, wanted_app_ids=wanted)

    factories: tuple[Callable[..., Any], ...]
    if args.log is not None or args.source == "log":
        factories = (log_factory,)
    elif args.source == "scopes":
        factories = (scope_factory,)
    else:
        factories = (log_factory, scope_factory)

    rule = TitleDetectionRule(
        enabled=True,
        enrollment_id="cli",
        links=tuple(links),
    )
    previous: dict[str, Any] = {
        "state": TITLE_OFF,
        "running": frozenset(),
        "reason": "",
        "source": "",
    }

    def label_for(app_id: str) -> str:
        names = titles.get(app_id, [])
        return ", ".join(names) if names else f"Steam AppID {app_id}"

    def on_change(view) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        current = (
            frozenset(view.running)
            if view.state == TITLE_WATCHING
            else frozenset()
        )
        if view.state == TITLE_WATCHING:
            if previous["state"] != TITLE_WATCHING:
                source = view.source or "Steam"
                print(f"[{stamp}] watching via {source}", flush=True)
                for app_id in sorted(current):
                    print(
                        f"[{stamp}] already running: {label_for(app_id)} ({app_id})",
                        flush=True,
                    )
            else:
                for app_id in sorted(current - previous["running"]):
                    print(
                        f"[{stamp}] started: {label_for(app_id)} ({app_id})",
                        flush=True,
                    )
                for app_id in sorted(previous["running"] - current):
                    print(
                        f"[{stamp}] ended: {label_for(app_id)} ({app_id})",
                        flush=True,
                    )
        elif (
            view.state != previous["state"]
            or view.reason != previous["reason"]
            or view.source != previous["source"]
        ):
            names = {
                TITLE_CONNECTING: "connecting",
                TITLE_UNAVAILABLE: "unavailable",
                TITLE_UNKNOWN: "unknown",
                TITLE_DISCONNECTED: "disconnected",
                TITLE_OFF: "off",
            }
            label = names.get(view.state, view.state)
            detail = f": {view.reason}" if view.reason else ""
            print(f"[{stamp}] {label}{detail}", flush=True)
        previous["state"] = view.state
        previous["running"] = current
        previous["reason"] = view.reason
        previous["source"] = view.source

    loop = GLib.MainLoop()
    sources: list[int] = []

    def stop(*_args) -> bool:
        loop.quit()
        return False

    for signum in (signal.SIGINT, signal.SIGTERM):
        sources.append(
            GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signum, stop)
        )
    if args.duration > 0:
        sources.append(GLib.timeout_add(int(args.duration * 1000), stop))

    controller = TitleDetectionController(
        rule_provider=lambda: rule,
        on_change=on_change,
        observer_factories=factories,
    )
    print(
        f"atkctl: observing {len(links)} Steam title(s); no mouse is opened. "
        "Press Ctrl+C to stop.",
        file=sys.stderr,
        flush=True,
    )
    controller.set_link(True)
    controller.refresh_rule()
    try:
        loop.run()
    finally:
        controller.close()
        for source in sources:
            try:
                pending = GLib.MainContext.default().find_source_by_id(source)
                if pending is not None:
                    pending.destroy()
            except (GLib.Error, TypeError, ValueError):
                pass
    return 0


def _sensor_mode_label(mode: int) -> str:
    return {
        0: "Basic",
        1: "Competitive",
        2: "Competitive MAX",
        3: "Competitive MAX 13K (read-only)",
    }.get(mode, f"mode {mode}")


def _onoff(value: bool | None) -> str:
    if value is None:
        return "unknown"
    return "on" if value else "off"


def _parse_onoff(value: str) -> bool:
    text = value.lower()
    if text in ("on", "yes", "true", "1", "enable", "enabled"):
        return True
    if text in ("off", "no", "false", "0", "disable", "disabled"):
        return False
    raise argparse.ArgumentTypeError("expected on or off")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="atkctl",
        description="Configure ATK/VXE gaming mice (MAD R, VXE R1 and relatives).",
    )
    parser.add_argument("--device", help="hidraw node to use, for example /dev/hidraw22")
    parser.add_argument("--debug", action="store_true", help="enable debug logging")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {config.VERSION}",
        help="print the version and exit",
    )
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("status", help="show device status")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("scan", help="list detected ATK/VXE interfaces")
    p.add_argument("--all", action="store_true",
                   help="include interfaces that do not match the supported protocol")
    caps_parser = sub.add_parser("caps", help="show supported features and ranges")
    caps_parser.add_argument("--probe", action="store_true",
                             help="read V1 Ultra Long Range Mode or known V2 advertisements")

    p = sub.add_parser("battery", help="show battery level and charging state")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("watch", help="poll battery and link state until interrupted")
    p.add_argument("--interval", type=float, default=2.0,
                   help="seconds between samples (default: 2)")
    p.add_argument("--count", type=int, help="stop after this many samples")
    p.add_argument("--json", action="store_true", help="one JSON object per sample")

    p = sub.add_parser(
        "detect-games",
        help="observe Steam launch activity without opening a mouse",
    )
    p.add_argument(
        "--source",
        choices=("auto", "log", "scopes"),
        default="auto",
        help="local Steam signal to observe (default: auto)",
    )
    p.add_argument(
        "--log",
        type=Path,
        help="read a specific Steam-format activity log (diagnostics/tests)",
    )
    p.add_argument(
        "--all",
        action="store_true",
        help="include Steam games in the local library that are not linked",
    )
    p.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="stop after this many seconds (default: until interrupted)",
    )

    p = sub.add_parser("polling", help="set the report rate")
    p.add_argument("hz", type=int)

    p = sub.add_parser("dpi", help="set DPI for the active stage")
    p.add_argument("dpi", type=int)
    p.add_argument("--y", type=int, help="separate Y DPI")
    p.add_argument("--stage", type=int, help="1-based DPI stage (default: active)")

    p = sub.add_parser("stage", help="switch the active DPI stage")
    p.add_argument("number", type=int)

    p = sub.add_parser("motion-sync", help="toggle Motion Sync")
    p.add_argument("value", type=_parse_onoff)

    p = sub.add_parser("ultra-long-range", help="toggle Ultra Long Range Mode")
    p.add_argument("value", type=_parse_onoff)

    p = sub.add_parser("ripple", help="toggle ripple control")
    p.add_argument("value", type=_parse_onoff)

    p = sub.add_parser("straight-line", help="toggle straight-line correction")
    p.add_argument("value", type=_parse_onoff)

    p = sub.add_parser("performance", help="toggle competitive performance mode")
    p.add_argument("value", type=_parse_onoff)

    p = sub.add_parser("sensor-mode", help="set sensor sampling mode")
    p.add_argument("mode", choices=["basic", "competitive", "max", "0", "1", "2"])

    p = sub.add_parser("button", help="remap a physical button (1-6)")
    p.add_argument("index", type=int, help="button number from `atkctl status --json`/UI")
    p.add_argument("action", choices=list(BUTTON_ACTION_ORDER))
    p.add_argument(
        "--force", action="store_true",
        help="allow a change that leaves no button on Left click",
    )

    sub.add_parser("buttons-reset", help="restore default mouse button assignments")

    sub.add_parser("add-stage", help="add a DPI stage (copies the last stage)")
    sub.add_parser("remove-stage", help="remove the last DPI stage")

    p = sub.add_parser("lod", help="set lift-off distance in millimetres (model dependent)")
    p.add_argument("value")

    p = sub.add_parser("debounce", help="set button debounce in milliseconds")
    p.add_argument("ms", type=int)

    p = sub.add_parser("sleep", help="set the sleep timer in seconds")
    p.add_argument("seconds", type=int)

    p = sub.add_parser("angle", help="set sensor rotation in degrees")
    p.add_argument("degrees", type=int)
    p.add_argument("--off", action="store_true", help="disable rotation")

    p = sub.add_parser("profile", help="select an onboard profile (1-4)")
    p.add_argument("number", type=int)

    p = sub.add_parser("light", help="set the DPI indicator LED")
    p.add_argument("mode", choices=["off", "steady", "breathing"])
    p.add_argument("--brightness", choices=["low", "medium", "high"], default="medium")
    p.add_argument("--speed", choices=["slow", "medium", "fast"], default="medium")

    p = sub.add_parser("report", help="write a read-only support report")
    p.add_argument("-o", "--output", help="output path (default: stdout)")
    p.add_argument("--raw", action="store_true", help="include raw register bytes (opt-in)")

    p = sub.add_parser("support", help="save a support report and show the issue URL")
    p.add_argument("-o", "--output", help="output path (default: current directory)")
    p.add_argument("--raw", action="store_true", help="include raw register bytes (opt-in)")

    sub.add_parser("version", help="print the version")
    return parser


def _set_and_print(label: str, value) -> int:
    print(f"{label}: {value}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.debug)
    if args.command == "watch":
        if not 0.2 <= args.interval <= 60.0:
            parser.error("--interval must be between 0.2 and 60 seconds")
        if args.count is not None and args.count < 1:
            parser.error("--count must be at least 1")
    if args.command == "dpi" and args.stage is not None and args.stage < 1:
        # --stage is 1-based.  0 used to be falsy and silently edited the
        # active stage instead of failing.
        parser.error("--stage is 1-based and must be at least 1")
    logger.debug("atkctl %s command=%s device=%s", config.VERSION, args.command, args.device)
    if args.command == "version":
        print(f"atkctl {config.VERSION}")
        return 0
    if args.command == "scan":
        return _print_scan(bool(getattr(args, "all", False)))
    if args.command == "detect-games":
        if not math.isfinite(args.duration) or not 0 <= args.duration <= 4294967 or 0 < args.duration < 0.1:
            parser.error("--duration must be 0 or between 0.1 and 4294967 seconds")
        if args.source == "scopes" and args.log is not None:
            parser.error("--log cannot be combined with --source scopes")
        return _detect_games(args)

    controller: Controller | V2Controller | None = None
    try:
        try:
            controller = _open(args.device, debug=args.debug)
        except DeviceNotFound as exc:
            if args.command in ("report", "support"):
                return _write_discovery(args, str(exc))
            raise
        read_only_commands = {
            None, "status", "caps", "battery", "watch", "report", "support",
        }
        if controller is None:
            raise ProtocolError("no controller was opened")
        if args.command in ("report", "support"):
            state = controller.read_full()
            report_target: Controller | V2Controller = getattr(
                controller, "_inner", controller
            )
            state = probe_range_for_report(report_target)
            diag = _diagnostics()
            raw = controller.collect_raw_registers() if getattr(args, "raw", False) else None
            text = diag.report_text(
                state, controller.path, controller.caps, raw_registers=raw
            )
            automatic = args.command == "support" and not args.output
            if automatic:
                args.output = diag.default_filename()
            if args.output:
                try:
                    path = diag.write_report(
                        args.output,
                        state,
                        controller.path,
                        controller.caps,
                        raw_registers=raw,
                        unique=automatic,
                    )
                except OSError as exc:
                    print(
                        f"atkctl: could not write support report to {args.output}: {exc}",
                        file=sys.stderr,
                    )
                    return 1
                privacy = "raw registers included" if raw is not None else "sanitized"
                print(f"Support report saved to {path} ({privacy})")
                print(f"Attach it to: {config.SUPPORT_URL}")
            else:
                print(text)
                print(f"\nSupport request: {config.SUPPORT_URL}")
            return 0
        if controller.state.read_only and args.command not in read_only_commands:
            state = controller.state
            reason = read_only_reason(state)
            if reason is None:
                reason = "This model is read-only."
            if state.telemetry_only:
                action = "Run `atkctl report` and open a device support issue."
            elif state.support == "recognised" or state.experimental:
                action = (
                    "Run `atkctl report` and open a device support issue if you "
                    "can help test it."
                )
            else:
                action = "Run `atkctl report` and open a device support issue."
            print(
                f"atkctl: {reason} {action}",
                file=sys.stderr,
            )
            return 4
        if args.command in (None, "status"):
            return _status(controller, bool(getattr(args, "json", False)))
        if args.command == "caps":
            if args.probe:
                caps_target: Controller | V2Controller = getattr(
                    controller, "_inner", controller
                )
                caps_target.probe_features()
            state = controller.state
            if state.telemetry_only:
                print(f"{state.model_name} · {state.sensor} (read-only)")
            else:
                print(_caps_text(controller.caps))
            print(*capabilities.summary(state), sep="\n")
            _print_discovery(state)
            return 0
        if args.command == "battery":
            return _battery(controller, bool(getattr(args, "json", False)))
        if args.command == "watch":
            return _watch(
                controller,
                float(args.interval),
                args.count,
                bool(getattr(args, "json", False)),
            )
        if args.command == "polling":
            return _set_and_print("Polling", f"{controller.set_polling(args.hz)} Hz")
        if args.command == "ultra-long-range":
            if controller.state.feature_reasons.get("ultra_long_range") in (
                "not probed yet",
                "no valid response",
            ):
                range_target: Controller | V2Controller = getattr(
                    controller, "_inner", controller
                )
                range_target.probe_features()
            return _set_and_print(
                "Ultra Long Range Mode",
                _onoff(controller.set_ultra_long_range(args.value)),
            )
        if args.command == "dpi":
            # 0 is a valid stage index, so test for None rather than truthiness.
            stage = (args.stage - 1) if args.stage is not None else controller.state.active_stage
            x, y = controller.set_stage_dpi(stage, args.dpi, args.y)
            return _set_and_print("DPI", f"{x} x {y}")
        if args.command == "stage":
            return _set_and_print("Active stage", controller.set_active_stage(args.number - 1) + 1)
        if args.command == "motion-sync":
            return _set_and_print("Motion Sync", _onoff(controller.set_motion_sync(args.value)))
        if args.command == "ripple":
            return _set_and_print("Ripple control", _onoff(controller.set_ripple(args.value)))
        if args.command == "straight-line":
            return _set_and_print("Straight-line correction", _onoff(controller.set_straight_line(args.value)))
        if args.command == "performance":
            return _set_and_print("Performance mode", _onoff(controller.set_performance_mode(args.value)))
        if args.command == "sensor-mode":
            values = {"basic": 0, "competitive": 1, "max": 2}
            mode = int(args.mode) if args.mode.isdigit() else values[args.mode]
            return _set_and_print("Sensor mode", _sensor_mode_label(controller.set_sensor_mode(mode)))
        if args.command == "button":
            label = controller.set_button_action(args.index - 1, args.action, force=args.force)
            return _set_and_print("Button", label)
        if args.command == "buttons-reset":
            controller.reset_buttons()
            return _set_and_print("Buttons", "factory mapping restored")
        if args.command == "add-stage":
            return _set_and_print("DPI stages", controller.add_stage())
        if args.command == "remove-stage":
            return _set_and_print("DPI stages", controller.remove_last_stage())
        if args.command == "lod":
            return _set_lod(controller, args.value)
        if args.command == "debounce":
            return _set_and_print("Debounce", f"{controller.set_debounce(args.ms)} ms")
        if args.command == "sleep":
            return _set_and_print("Sleep", f"{controller.set_sleep(args.seconds)} s")
        if args.command == "angle":
            degrees, enabled = controller.set_angle(args.degrees, not args.off)
            return _set_and_print("Sensor rotation", f"{degrees} deg, {_onoff(enabled)}")
        if args.command == "profile":
            number = controller.set_profile(args.number)
            names = _local_profile_names(controller, controller.state)
            label = profile_choice_label(names, number) if names else str(number)
            return _set_and_print("Profile", label)
        if args.command == "light":
            mode = {"off": 0, "steady": 1, "breathing": 2}[args.mode]
            brightness = {"low": 0, "medium": 1, "high": 2}[args.brightness]
            speed = {"slow": 0, "medium": 1, "fast": 2}[args.speed]
            result = controller.set_led_mode(mode, brightness, speed)
            return _set_and_print("DPI LED", f"mode {result[0]}, brightness {result[1]}, speed {result[2]}")
        parser.print_help()
        return 0
    except PermissionDenied as exc:
        print(f"atkctl: {exc}", file=sys.stderr)
        print("Install the udev rule from data/udev/71-atk-control.rules.", file=sys.stderr)
        return 3
    except (ProtocolError, ValueError) as exc:
        print(f"atkctl: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        if controller is not None:
            controller.close()


def _set_lod(controller: Controller | V2Controller, value: str) -> int:
    text = value.lower()
    choices = controller.caps.lift_off_choices
    if text in ("low", "medium", "high"):
        mm = {"low": choices[0][1], "medium": 1.0, "high": choices[-1][1]}[text]
    else:
        try:
            mm = float(text)
        except ValueError:
            raise ProtocolError("lift-off must be a distance in millimetres, for example 1 or 2") from None
    if not math.isfinite(mm):
        raise ProtocolError("lift-off must be a finite distance in millimetres")
    low = min(choice for _code, choice in choices)
    high = max(choice for _code, choice in choices)
    if mm < low or mm > high:
        raise ProtocolError(
            f"lift-off must be between {low:g} and {high:g} mm"
        )
    code, actual = min(choices, key=lambda item: abs(item[1] - mm))
    controller.set_lift_off_code(code)
    return _set_and_print("Lift-off", f"{actual:g} mm")


if __name__ == "__main__":
    raise SystemExit(main())


def __getattr__(name: str) -> Any:
    if name == "diagnostics":
        from . import diagnostics as _diagnostics_mod

        globals()["diagnostics"] = _diagnostics_mod
        return _diagnostics_mod
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _diagnostics():
    return globals().get("diagnostics") or __getattr__("diagnostics")
