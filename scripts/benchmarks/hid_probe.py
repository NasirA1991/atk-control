#!/usr/bin/env python3
"""Deterministic, read-only HID polling measurements using a fake transport.

No physical HID device is opened by this probe.  It exercises the production
Controller, DeviceWorker and discovery paths so call counts and scheduling can
be measured without touching real mouse settings or racing another app.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT))

from atk_control import controller, protocol  # noqa: E402
from atk_control.protocol import DeviceInfo, pack_pair, pack_rgb  # noqa: E402
from atk_control.worker import DeviceWorker  # noqa: E402


def put(mem: bytearray, address: int, data: bytes) -> None:
    mem[address : address + len(data)] = data


class FakeTransport:
    """Small in-memory MAD R+ register file used by the HID probe."""

    def __init__(self) -> None:
        self.mem = bytearray(0x2000)
        self.writes: list[tuple[int, bytes]] = []
        self.profile = 1
        self.closed = False
        self.opened = False
        self.calls: Counter[str] = Counter()
        self._fill()

    def _fill(self) -> None:
        put(
            self.mem,
            0x0000,
            pack_pair(0x40) + pack_pair(4) + pack_pair(2) + b"\x00\x00\x00\x00",
        )
        for index, dpi in enumerate((400, 800, 1600, 3200)):
            put(
                self.mem,
                0x000C + index * 4,
                protocol.pack_dpi_stage(dpi, dpi, "step50"),
            )
        colours = ("#4cd7d0", "#8ee36b", "#ff8a4c", "#ffd166")
        for index, colour in enumerate(colours):
            group = 0x002C + (index // 2) * 8
            record = pack_rgb(colour)
            assert record
            put(self.mem, group + (index % 2) * 4, record)
        put(
            self.mem,
            0x004C,
            pack_pair(1) + pack_pair(0x80) + pack_pair(3) + pack_pair(1),
        )
        put(
            self.mem,
            0x00A9,
            pack_pair(2) + pack_pair(1) + pack_pair(30) + pack_pair(0) + pack_pair(1),
        )
        put(self.mem, 0x00BD, pack_pair(0) + pack_pair(0))
        put(self.mem, 0x00B5, bytes((1, 0x54, 6, 0x4F, 1, 0x54)))
        put(self.mem, 0x000A, pack_pair(1))
        buttons = (
            (1, 1, 0),
            (1, 2, 0),
            (1, 4, 0),
            (1, 8, 0),
            (1, 16, 0),
            (2, 1, 0),
        )
        for index, (key_class, value1, value2) in enumerate(buttons):
            check = (0x55 - key_class - value1 - value2) & 0xFF
            put(self.mem, 0x0060 + index * 4, bytes((key_class, value1, value2, check)))

    def open(self) -> None:
        self.opened = True
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def read_eeprom(self, address: int, length: int) -> bytes:
        self.calls["read_eeprom"] += 1
        return bytes(self.mem[address : address + length])

    def write_eeprom(self, address: int, data: bytes) -> None:
        self.calls["write_eeprom"] += 1
        self.writes.append((address, bytes(data)))
        self.mem[address : address + len(data)] = data

    def read_battery(self):
        self.calls["read_battery"] += 1
        return {"percent": 76, "charging": False, "millivolts": 3980}

    def read_identity(self):
        self.calls["read_identity"] += 1
        return 2, 54

    def read_firmware(self, attempts=1):
        self.calls["read_firmware"] += 1
        return "3.00"

    def read_profile(self):
        self.calls["read_profile"] += 1
        return self.profile

    def set_profile(self, profile: int):
        self.calls["set_profile"] += 1
        self.profile = profile

    def receiver_online(self):
        self.calls["receiver_online"] += 1
        return {"online": True, "status": 1, "rf_id": "not-a-real-id"}


def make_info(path: str) -> DeviceInfo:
    return DeviceInfo(
        path=path,
        vendor_id=0x373B,
        product_id=0x1040,
        product_name="Compx MAD 8K DONGLE",
        bcd_device="0112",
        accessible=True,
    )


def make_controller(path: str) -> tuple[controller.Controller, FakeTransport]:
    ctl = controller.Controller(make_info(path))
    fake = FakeTransport()
    ctl.transport = fake
    return ctl, fake


def call_counts(fake: FakeTransport, before: Counter[str]) -> dict[str, int]:
    return dict(fake.calls - before)


def read_cost(path: str) -> dict[str, object]:
    ctl, fake = make_controller(path)
    ctl.read_full()
    full_before = Counter()
    full = call_counts(fake, full_before)
    # Reset call counters but retain the established controller state.
    fake.calls.clear()
    live_samples = []
    for _ in range(5):
        before = Counter(fake.calls)
        ctl.read_live()
        live_samples.append(call_counts(fake, before))
    fake.calls.clear()
    writes = len(fake.writes)
    return {
        "read_full": full,
        "read_live": {
            "calls_per_poll": live_samples[0],
            "samples": live_samples,
        },
        "writes_observed": writes,
        "transport_calls_total": sum(full.values())
        + sum(sum(sample.values()) for sample in live_samples),
    }


DEVICE: DeviceInfo


def worker_run(
    *,
    foreground: bool,
    seconds: float,
    device_present: bool = True,
) -> dict[str, object]:
    global DEVICE
    fake = FakeTransport()
    ctl = controller.Controller(DEVICE)
    ctl.transport = fake
    discover_calls: Counter[str] = Counter()
    exists_calls = 0
    real_exists = os.path.exists

    def exists_wrapper(path):
        nonlocal exists_calls
        if str(path) == DEVICE.path:
            exists_calls += 1
        return real_exists(path)

    def discover():
        discover_calls["discover"] += 1
        return [DEVICE] if device_present else []

    def controller_for(_info):
        return ctl

    state_events = 0
    link_events = 0

    def on_state(_state, _changed):
        nonlocal state_events
        state_events += 1

    def on_link(_connected, _error):
        nonlocal link_events
        link_events += 1

    cpu_before = time.process_time()
    worker = DeviceWorker(
        on_state,
        on_link,
        live_seconds=3.0,
        full_seconds=30.0,
    )
    with patch("atk_control.worker.discover", discover), patch(
        "atk_control.worker.controller_for", controller_for
    ), patch("atk_control.worker.os.path.exists", exists_wrapper):
        worker.set_foreground(foreground)
        worker.start()
        if device_present:
            deadline = time.monotonic() + 10.0
            while not worker.connected and time.monotonic() < deadline:
                time.sleep(0.02)
        start = time.monotonic()
        time.sleep(max(0.0, seconds))
        elapsed = time.monotonic() - start
        connected = worker.connected
        worker.stop()
    cpu_after = time.process_time()
    return {
        "device_present": device_present,
        "foreground": foreground,
        "elapsed_s": elapsed,
        "connected": connected,
        "discover_calls": discover_calls["discover"],
        "device_path_exists_calls": exists_calls,
        "link_events": link_events,
        "state_events": state_events,
        "transport_calls": dict(fake.calls),
        "writes_observed": len(fake.writes),
        "worker_process_cpu_s": cpu_after - cpu_before,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--visible-seconds", type=float, default=35.0)
    parser.add_argument("--hidden-seconds", type=float, default=35.0)
    parser.add_argument("--no-device-seconds", type=float, default=15.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    global DEVICE
    args = parse_args(argv)
    with tempfile.NamedTemporaryFile(prefix="atk-bench-fake-hidraw-", delete=False) as handle:
        fake_path = handle.name
    DEVICE = make_info(fake_path)
    try:
        payload: dict[str, object] = {
            "suite": "hid",
            "device": "in-memory MAD R+ profile (no physical HID access)",
            "read_cost": read_cost(fake_path),
            "worker_visible": worker_run(
                foreground=True, seconds=args.visible_seconds
            ),
            "worker_hidden": worker_run(
                foreground=False, seconds=args.hidden_seconds
            ),
            "worker_no_device_visible": worker_run(
                foreground=True,
                seconds=args.no_device_seconds,
                device_present=False,
            ),
            "notes": {
                "writes": "The fake transport records every write; successful read paths must show zero.",
                "physical": "Physical read-only device runs are opt-in separately; this probe never opens a real device.",
            },
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    finally:
        try:
            os.unlink(fake_path)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
