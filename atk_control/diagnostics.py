"""Read-only, sanitized diagnostics for adding ATK/VXE mouse support."""

from __future__ import annotations

import datetime as dt
import os
import platform
import stat
import tempfile
from pathlib import Path

from . import capabilities, config
from .state import MouseState


def _safe(value) -> str:
    if value is None:
        return "unknown"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _node_name(path: str | None) -> str:
    return Path(path).name if path else "unknown"


def _interface_lines() -> list[str]:
    """List configuration interfaces without exposing serials or USB paths."""
    from .protocol import discover

    try:
        devices = discover()
    except Exception:
        return ["- none detected"]
    if not devices:
        return ["- none detected"]
    lines = []
    for info in devices:
        kind = "receiver" if info.is_receiver else "mouse"
        access = "read/write" if info.accessible else "no permission"
        rev = f" rev {info.bcd_device}" if info.bcd_device else ""
        lines.append(
            f"- `{_node_name(info.path)}` — {info.vendor_id:04x}:{info.product_id:04x}"
            f" — {info.product_name}{rev} — {kind} — {access}"
        )
    return lines


def _raw_lines(raw_registers: dict[int, bytes | None]) -> list[str]:
    lines = []
    for address in sorted(raw_registers):
        data = raw_registers[address]
        if data:
            lines.append(f"`0x{address:04x}`  {data.hex(' ')}")
        else:
            lines.append(f"`0x{address:04x}`  <read failed>")
    return lines


def _protocol_label(protocol: str) -> str:
    if protocol == "v2":
        return "0xFF05 (64-byte report 8)"
    if protocol == "v1":
        return "0xFF02 (16-byte report 8)"
    return "unknown"


def _distribution_name() -> str:
    try:
        release = platform.freedesktop_os_release()
    except (OSError, AttributeError):
        return "unknown"
    return str(release.get("PRETTY_NAME") or "unknown")


def _candidate_lines(interfaces) -> list[str]:
    if not interfaces:
        return [
            "- No ATK/VXE hidraw interfaces were found. Check that the mouse or "
            "receiver is connected and visible as a USB device."
        ]
    lines = []
    for info in interfaces:
        kind = "receiver" if info.is_receiver else "HID interface"
        access = "read/write" if info.accessible else "no permission"
        if info.supported and info.protocol == "v2":
            status = "supported (0xFF05)"
        elif info.supported:
            status = "supported"
        else:
            status = f"unsupported: {info.unsupported_reason}"
        lines.append(
            f"- `{_node_name(info.path)}` — {info.vendor_id:04x}:{info.product_id:04x}"
            f" — {info.product_name or 'unnamed interface'} — {kind} — {access}"
            f" — **{status}**"
        )
        lines.append(f"  - Interface: `{info.interface or 'unknown'}`")
        lines.append(
            f"  - USB device revision: {info.bcd_device or 'unknown'}; "
            f"hidraw node: `{_node_name(info.path)}`"
        )
        if info.usage_pages:
            pages = ", ".join(f"0x{page:04x}" for page in info.usage_pages)
            lines.append(f"  - Vendor usage pages: {pages}")
        if info.report_ids:
            ids = ", ".join(str(report_id) for report_id in info.report_ids)
            lines.append(f"  - Report IDs: {ids}")
        if info.descriptor:
            descriptor = info.descriptor[:4096]
            suffix = " (truncated to 4096 bytes)" if len(info.descriptor) > len(descriptor) else ""
            lines.append(
                f"  - Report descriptor ({len(info.descriptor)} bytes{suffix}):"
            )
            lines.append("")
            lines.append("    ```")
            lines.append(f"    {descriptor.hex()}")
            lines.append("    ```")
        else:
            lines.append("  - Report descriptor: unavailable")
    return lines


def discovery_report_text(
    reason: str | None = None,
    interfaces=None,
) -> str:
    """Build a report when no supported configuration interface can be opened."""
    from .protocol import discover_all

    if interfaces is None:
        try:
            interfaces = discover_all()
        except Exception:
            interfaces = []
    lines: list[str] = []
    lines.append("# ATK Control discovery report")
    lines.append("")
    lines.append(
        f"Generated: {dt.datetime.now().astimezone().isoformat(timespec='seconds')}"
    )
    lines.append(f"ATK Control: {config.VERSION}")
    lines.append("")
    lines.append("## Why this report exists")
    lines.append("")
    lines.append(
        "ATK Control could not open a supported configuration interface. This "
        "report lists the raw ATK/VXE HID interfaces so a maintainer can identify "
        "the protocol used by this device and add support."
    )
    if reason:
        lines.append("")
        lines.append(f"Detection result: {reason}")
    lines.append("")
    lines.append("## System")
    lines.append("")
    lines.append(f"- OS: {platform.platform()}")
    lines.append(f"- Kernel: {platform.release()}")
    lines.append(f"- Distribution: {_distribution_name()}")
    lines.append("")
    lines.append("## ATK/VXE HID interfaces")
    lines.append("")
    lines.extend(_candidate_lines(interfaces))
    lines.append("")
    lines.append("## What maintainers need")
    lines.append("")
    lines.append(
        "The report descriptor, vendor usage page, report IDs and USB IDs above "
        "are the minimum needed to identify an unrecognised protocol. The "
        "maintainer may ask for a USB capture or a read-only register dump after "
        "reviewing this report."
    )
    lines.append("")
    lines.append("## Privacy")
    lines.append("")
    lines.append(
        "This report is generated locally. It does not include the host name, "
        "USB serial number, RF identifier, user file paths, or device serials. "
        "The HID report descriptor is generic hardware metadata; review the file "
        "before attaching it to a public issue."
    )
    lines.append("")
    lines.append(f"Support request: {config.SUPPORT_URL}")
    lines.append("")
    return "\n".join(lines)


def report_text(state: MouseState, device_path: str | None = None,
                caps=None, raw_registers: dict[int, bytes | None] | None = None) -> str:
    """Build a Markdown report suitable for a public issue.

    The full RF identifier is replaced by a short prefix, the host name is not
    included, and only the selected hidraw node name is recorded.
    """
    lines: list[str] = []
    lines.append("# ATK Control device report")
    lines.append("")
    lines.append(f"Generated: {dt.datetime.now().astimezone().isoformat(timespec='seconds')}")
    lines.append(f"ATK Control: {config.VERSION}")
    lines.append("")
    lines.append("## System")
    lines.append("")
    lines.append(f"- OS: {platform.platform()}")
    lines.append(f"- Kernel: {platform.release()}")
    lines.append(f"- Distribution: {_distribution_name()}")
    lines.append("")
    lines.append("## Configuration interfaces")
    lines.append("")
    lines.extend(_interface_lines())
    lines.append("")
    if device_path:
        lines.append(f"- Selected node: `{_node_name(device_path)}`")
        lines.append("")
    lines.append("## Device")
    lines.append("")
    lines.append(f"- Model: {state.model_name or state.usb_name}")
    lines.append(f"- Brand: {state.brand}")
    lines.append(f"- Sensor: {state.sensor}")
    lines.append(f"- USB ID: {state.vendor_id:04x}:{state.product_id:04x}")
    lines.append(f"- USB device revision: {state.usb_bcd or 'unknown'}")
    lines.append(f"- Configuration protocol: {_protocol_label(state.protocol)}")
    lines.append(f"- Firmware: {state.firmware or 'not reported'}")
    if state.support:
        lines.append(f"- Support level: {state.support}")
    if state.via_receiver and state.dongle_firmware:
        lines.append(f"- Receiver firmware: {state.dongle_firmware}")
    lines.append(f"- CID/MID: {state.identity}")
    if state.fixed_reply_seen:
        lines.append("- NearLink fixed reply format observed: yes")
    if state.identity_issue:
        lines.append(f"- Identity check: {state.identity_issue}")
    lines.append(f"- Connection: {state.link_label}")
    lines.append(f"- Read-only mode: {_safe(state.read_only)}")
    if state.via_receiver:
        receiver = (
            f"{state.receiver_name} (0x{state.receiver_pid:04x})"
            if state.receiver_pid else "unknown"
        )
        rf_prefix = (state.rf_id or "").strip()[:2]
        if len(rf_prefix) != 2 or any(c not in "0123456789abcdefABCDEF" for c in rf_prefix):
            rf_prefix = ""
        lines.append(f"- Receiver: {receiver}")
        lines.append(f"- Receiver RF id: {rf_prefix + ' ••••••' if rf_prefix else 'unknown'}")
        lines.append(f"- Receiver online: {_safe(state.receiver_online)}")
    lines.append("")
    lines.append("## Telemetry")
    lines.append("")
    lines.append(f"- Battery: {_safe(state.battery)}%")
    lines.append(f"- Charging: {_safe(state.charging)}")
    lines.append(f"- Voltage: {state.voltage_mv} mV" if state.voltage_mv else "- Voltage: unknown")
    if not state.telemetry_only:
        lines.append(f"- Active DPI: {state.dpi} x {state.dpi_y}")
        lines.append(f"- DPI stages: {', '.join(f'{x}x{y}' for x, y in state.stages)}")
        lines.append(f"- Active stage: {state.active_stage + 1} of {state.stage_count}")
        lines.append(f"- Polling: {state.polling_rate} Hz")
        if caps is not None:
            lines.append(f"- Link ceiling: {caps.link_ceiling} Hz")
            lines.append(f"- DPI range: {caps.sensor.min_dpi}-{caps.sensor.max_dpi} ({caps.sensor.name})")
            lines.append(f"- Polling choices: {', '.join(str(v) for v in caps.polling_rates)} Hz")
    if state.feature_access:
        lines.extend(["", "## Feature access", ""])
        lines.extend(f"- {line}" for line in capabilities.summary(state))
        lines.extend(f"- HUB {flag}: {value}" for flag, value in state.vendor_flags.items())
    lines.append("")
    lines.append("## Settings read from the mouse")
    lines.append("")
    rows = [
        ("Lift-off code", state.lod_code),
        ("Lift-off distance", f"{state.lod_mm:.1f} mm" if state.lod_mm else None),
        ("Debounce", f"{state.debounce_ms} ms" if state.debounce_ms is not None else None),
        ("Wheel guard (experimental, ms)", state.wheel_guard_ms),
        ("Fast trigger (left, right)", state.fast_trigger),
        ("DPI toggle (experimental)", state.dpi_toggle_enabled),
        (
            "Ultra Long Range Mode",
            "on" if state.ultra_long_range is True else
            "off" if state.ultra_long_range is False else None,
        ),
        ("Ultra Long Range reply length", state.ultra_long_range_reply_length),
        ("Motion Sync", state.motion_sync),
        ("Ripple control", state.ripple_control),
        ("Straight-line correction", state.straight_line),
        ("Sleep timer", f"{state.sleep_seconds} s" if state.sleep_seconds else None),
        (
            "Sensor rotation",
            f"{state.angle_degrees} deg, {'on' if state.angle_enabled else 'off'}"
            if state.angle_degrees is not None else None,
        ),
        ("Performance mode", state.performance_mode),
        ("LED mode", state.led_mode),
        ("LED brightness", state.led_brightness),
        ("LED speed", state.led_speed),
        ("Profile", state.profile),
        ("Supports angle", state.supports_angle),
        ("Supports lighting", state.supports_lighting),
        ("Supports stage colours", state.supports_stage_colors),
    ]
    for label, value in rows:
        lines.append(f"- {label}: {_safe(value)}")
    lines.append("")
    if state.buttons:
        lines.append("## Buttons (read-only)")
        lines.append("")
        for button in state.buttons:
            lines.append(f"- {button.name}: {button.action}  (`{button.raw}`)")
        lines.append("")
    lines.append("## Raw configuration registers")
    lines.append("")
    if raw_registers is None:
        lines.append(
            "Omitted by default. Enable **Include raw registers** before saving, "
            "or pass `--raw`, if the maintainers ask for raw bytes. Raw bytes are "
            "undocumented device data and should be reviewed before sharing."
        )
    else:
        lines.append("Read-only dump of the vendor register window used by the app.")
        lines.append(
            "These are undocumented device bytes; review them before attaching "
            "the report to a public issue."
        )
        lines.append("")
        lines.extend(_raw_lines(raw_registers))
    lines.append("")
    lines.append("## Privacy")
    lines.append("")
    lines.append("This report is generated locally. The full RF identifier, host name,")
    lines.append("USB serial number and user file paths are not included. Raw registers")
    lines.append("are opt-in and are omitted from the default report. Review the report")
    lines.append("before attaching it to a public issue.")
    lines.append("")
    lines.append(f"Support request: {config.SUPPORT_URL}")
    lines.append("")
    return "\n".join(lines)


def default_filename() -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    return f"atk-control-report-{stamp}.md"


def discovery_filename() -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    return f"atk-control-discovery-{stamp}.md"


def write_discovery_report(path: str | Path, reason: str | None = None,
                           interfaces=None, *, unique: bool = False) -> Path:
    target = Path(path).expanduser()
    text = discovery_report_text(reason=reason, interfaces=interfaces)
    return _write_export(target, text, unique=unique)


def write_report(path: str | Path, state: MouseState,
                 device_path: str | None = None, caps=None,
                 raw_registers: dict[int, bytes | None] | None = None,
                 *, unique: bool = False) -> Path:
    target = Path(path).expanduser()
    text = report_text(state, device_path, caps, raw_registers)
    return _write_export(target, text, unique=unique)


def _write_export(target: Path, text: str, *, unique: bool) -> Path:
    """Write a report without exposing a partially written destination.

    Automatic names are reserved with an exclusive hard link and retried with
    a numeric suffix.  Explicit destinations replace the file atomically.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    if unique:
        temporary = _write_temporary(target, text, 0o600)
        try:
            candidate = target
            suffix = 2
            while True:
                try:
                    os.link(temporary, candidate)
                    _fsync_directory(target.parent)
                    return candidate
                except FileExistsError:
                    candidate = target.with_name(
                        f"{target.stem}-{suffix}{target.suffix}"
                    )
                    suffix += 1
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    mode = 0o600
    try:
        info = target.stat()
        if stat.S_ISREG(info.st_mode):
            mode = stat.S_IMODE(info.st_mode)
    except OSError:
        pass
    temporary = _write_temporary(target, text, mode)
    try:
        os.replace(temporary, target)
        _fsync_directory(target.parent)
        return target
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def _write_temporary(target: Path, text: str, mode: int) -> str:
    fd, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
    )
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        if fd != -1:
            os.close(fd)
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return temporary


def _fsync_directory(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass
