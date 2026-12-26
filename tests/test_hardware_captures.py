"""Synthetic regressions from OpenMouse mouse-protocol da38edb (docs/PROTOCOL.md)."""

from __future__ import annotations

import unittest

from test_capabilities import session

from atk_control import devices, protocol
from atk_control.protocol import ProtocolError


def _v1_session(identity, vendor_id, product_id, product_name):
    ctl = session("v1", identity)
    ctl.info.vendor_id = vendor_id
    ctl.info.product_id = product_id
    ctl.info.product_name = product_name
    return ctl


def _v2_session(identity, product_id, product_name):
    ctl = session("v2", identity)
    ctl.info.product_id = product_id
    ctl.info.product_name = product_name
    return ctl


def _put(memory, address, data):
    memory[address:address + len(data)] = data


ATK_ZERO_CONFIG = bytes.fromhex(
    "00 00 06 00 00 00 01 01 01 08 07 04 00 00 00 00 00"
)
ATK_ZERO_DPI = bytes.fromhex(
    "00 08 "
    "20 03 20 03 00 00 ff 00 "
    "90 01 90 01 00 00 ff 00 "
    "00 00 00 00 90 01 90 00 "
    "00 00 00 00 ff 00 ff 00 "
    + "00 " * 32
)

R1_NK_CONFIG = bytes.fromhex(
    "00 00 01 00 00 01 01 00 00 2c 01 04 00 00 00 00 00 00"
)
R1_NK_DPI = bytes.fromhex(
    "02 08 90 01 90 01 00 00 ff 00 20 03 20 03 00 ff 00 00 "
    "40 06 40 06 ff 00 00 00 4e 0c 80 0c ff 00 ff 00 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
    "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00"
)


class AtkZeroCaptureTests(unittest.TestCase):
    def _controller(self):
        ctl = _v2_session((1, 1), 0x1154, "ATK ZERO")
        ctl.transport.config = bytearray(ATK_ZERO_CONFIG)
        ctl.transport.dpi = bytearray(ATK_ZERO_DPI)
        ctl.transport.sensor = 0
        ctl.transport.light = bytes((0, 0, 0))
        return ctl

    def test_config_and_two_stage_dpi_capture(self):
        ctl = self._controller()
        state = ctl.read_full()
        self.assertEqual(state.model_name, "ATK ZERO")
        self.assertEqual(state.sensor, "PAW3950Ultra")
        self.assertEqual(state.support, devices.SUPPORT_RECOGNISED)
        self.assertTrue(state.read_only)
        self.assertEqual(state.profile, 1)
        self.assertEqual(state.polling_rate, 2000)
        self.assertEqual(state.lod_code, 1)
        self.assertEqual(state.lod_mm, 0.7)
        self.assertTrue(state.motion_sync)
        self.assertTrue(state.straight_line)
        self.assertTrue(state.ripple_control)
        self.assertEqual(state.sleep_seconds, 1800)
        self.assertEqual(state.debounce_ms, 4)
        self.assertEqual(state.stages, [(800, 800), (400, 400)])
        self.assertEqual(state.stage_count, 2)
        self.assertEqual(state.active_stage, 0)
        self.assertEqual(state.dpi, 800)
        self.assertEqual(state.stage_colors, ["#ff0000", "#ff0000"])
        self.assertEqual(state.feature_access["lift_off"], "read-only")

    def test_truncated_config_leaves_config_fields_unset(self):
        ctl = self._controller()
        ctl.transport.config = bytearray(ATK_ZERO_CONFIG[:16])
        state = ctl.read_full()
        self.assertIsNone(state.profile)
        self.assertIsNone(state.lod_code)
        self.assertIsNone(state.lod_mm)
        self.assertFalse(state.polling_observed)
        self.assertEqual(state.stages, [(800, 800), (400, 400)])

    def test_truncated_dpi_table_is_not_published(self):
        ctl = self._controller()
        ctl.transport.dpi = bytearray(ATK_ZERO_DPI[:20])
        state = ctl.read_full()
        self.assertEqual(state.stages, [])
        self.assertFalse(state.stages_observed)
        self.assertEqual(state.feature_access["dpi"], "unavailable")
        self.assertIsNotNone(state.profile)


    def test_short_config_is_not_accepted_on_existing_profiles(self):
        ctl = _v2_session((2, 8), 0x124C, "VXE R1 NK")
        ctl.transport.config = bytearray(R1_NK_CONFIG[:17])
        state = ctl.read_full()
        self.assertIsNone(state.profile)
        self.assertFalse(state.polling_observed)
        self.assertIsNone(state.lod_mm)

    def test_zero_scale_is_read_only_and_bounded(self):
        ctl = self._controller()
        for code in range(1, 13):
            ctl.transport.config[5] = code - 1
            state = ctl.read_full()
            expected = (code + 6) / 10 if code <= 11 else None
            self.assertEqual(state.lod_mm, expected)
            self.assertEqual(ctl.caps.lift_off_mm(code), expected)
            self.assertFalse(state.can_write("lift_off"))


class VxeR1ProCaptureTests(unittest.TestCase):
    def test_four_kilohertz_capture_facts(self):
        ctl = _v1_session(
            (2, 8), 0x3554, 0xF505, "VGN/VXE 4K Dongle"
        )
        ctl.transport.read_firmware = lambda attempts=1: "1.20"
        ctl.transport.read_battery = lambda: {
            "percent": 20, "charging": False, "millivolts": None,
        }
        memory = ctl.transport.mem
        _put(memory, protocol.ADDR_SYSTEM,
             bytes.fromhex("01 54 04 51 03 52 00 55 00 55"))
        _put(memory, 0x000C, bytes.fromhex("07 07 00 47 0f 0f 00 37"))
        _put(memory, 0x0014, bytes.fromhex("3f 3f 00 d7 17 17 00 27"))
        _put(memory, protocol.ADDR_LIFT_OFF, bytes.fromhex("01 54"))
        _put(memory, protocol.ADDR_ADVANCED,
             bytes.fromhex("04 51 00 55 06 4f 00 55 00 55"))
        _put(memory, protocol.ADDR_SENSOR_MODE,
             bytes.fromhex("00 55 06 4f 01 54"))
        _put(memory, protocol.ADDR_ANGLE, b"\xff" * 4)
        _put(memory, 0x004C, bytes.fromhex("02 53 80 d5 05 50 00 55"))

        state = ctl.read_full()
        self.assertEqual(state.model_name, "VXE R1 Pro")
        self.assertEqual(state.sensor, "PAW3395")
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertEqual(ctl.caps.link_ceiling, 4000)
        self.assertEqual(
            state.stages,
            [(400, 400), (800, 800), (3200, 3200), (1200, 1200)],
        )
        self.assertEqual(state.active_stage, 3)
        self.assertEqual(state.dpi, 1200)
        self.assertEqual(state.stage_count, 4)
        self.assertEqual(state.polling_rate, 1000)
        self.assertEqual(state.lod_code, 1)
        self.assertEqual(state.lod_mm, 1.0)
        self.assertEqual(state.debounce_ms, 4)
        self.assertFalse(state.motion_sync)
        self.assertEqual(state.sleep_seconds, 60)
        self.assertFalse(state.straight_line)
        self.assertFalse(state.ripple_control)
        self.assertEqual(state.sensor_mode, 1)
        self.assertFalse(state.supports_angle)
        self.assertEqual(state.led_mode, 0)
        self.assertEqual(state.battery, 20)
        self.assertFalse(state.charging)
        self.assertEqual(state.firmware, "1.20")


class VxeR1NkCaptureTests(unittest.TestCase):
    def test_v2_config_dpi_buttons_and_battery_capture(self):
        ctl = _v2_session((2, 8), 0x124C, "VXE R1 NK")
        ctl.transport.config = bytearray(R1_NK_CONFIG)
        ctl.transport.dpi = bytearray(R1_NK_DPI)
        ctl.transport.sensor = 0
        ctl.transport.light = bytes.fromhex("00 00 14")
        ctl.transport.buttons = bytearray(30)
        ctl.transport.buttons[25:30] = bytes((10, 0, 0, 0, 0))
        ctl.transport.battery = {
            "percent": 88, "charging": True, "millivolts": None,
        }
        ctl.transport.read_version = lambda: "1.0.12"

        state = ctl.read_full()
        self.assertEqual(state.model_name, "VXE R1 NK")
        self.assertEqual(state.sensor, "PAW3395SE")
        self.assertEqual(state.support, devices.SUPPORT_EXPERIMENTAL)
        self.assertEqual(state.profile, 1)
        self.assertEqual(state.polling_rate, 500)
        self.assertEqual(state.lod_code, 2)
        self.assertEqual(state.lod_mm, 2.0)
        self.assertTrue(state.motion_sync)
        self.assertFalse(state.straight_line)
        self.assertFalse(state.ripple_control)
        self.assertEqual(state.sleep_seconds, 300)
        self.assertEqual(state.debounce_ms, 4)
        self.assertEqual(
            state.stages,
            [
                (400, 400),
                (800, 800),
                (1600, 1600),
                (3150, 3200),
            ],
        )
        self.assertEqual(state.stage_count, 4)
        self.assertEqual(state.active_stage, 2)
        self.assertEqual(state.dpi, 1600)
        self.assertEqual(state.dpi_y, 1600)
        self.assertEqual(
            state.stage_colors,
            ["#ff0000", "#00ff00", "#0000ff", "#ff00ff"],
        )
        self.assertEqual(state.feature_access["xy_dpi"], "read-only")
        self.assertFalse(state.supports_stage_colors)
        self.assertFalse(state.supports_lighting)
        self.assertFalse(state.supports_angle)
        self.assertEqual(state.sensor_mode, 0)
        self.assertFalse(state.supports_performance_mode)
        self.assertEqual(state.led_mode, 0)
        self.assertEqual(state.battery, 88)
        self.assertTrue(state.charging)
        self.assertIsNone(state.voltage_mv)
        self.assertEqual(state.firmware, "1.0.12")
        self.assertEqual(
            [button.action_id for button in state.buttons],
            ["left", "right", "middle", "back", "forward", "dpi_cycle"],
        )


class _CaptureMemoryV2(protocol.V2Transport):
    def __init__(self, memory: bytearray, config: bytes) -> None:
        super().__init__("/dev/null", wireless=True)
        self.memory = memory
        self.config_bytes = config
        self.calls = []

    def _command(self, command, param_length, command_length, data=b"", target=None):
        self.calls.append((command, param_length, command_length, data, target))
        if command == protocol.V2_CMD_READ_MEMORY:
            address = int.from_bytes(data[:2], "little")
            count = data[2]
            chunk = bytes(self.memory[address:address + count])
            return data[:2] + bytes((len(chunk),)) + chunk
        if command == protocol.V2_CMD_READ_CONFIG:
            return self.config_bytes
        raise AssertionError(f"unexpected command 0x{command:02x}")


class V2MemoryCommandTests(unittest.TestCase):
    def test_seventeen_byte_config_is_accepted_and_shorter_is_rejected(self):
        transport = _CaptureMemoryV2(bytearray(0x100), ATK_ZERO_CONFIG)
        self.assertEqual(transport.read_config(), ATK_ZERO_CONFIG)
        short = _CaptureMemoryV2(bytearray(0x100), ATK_ZERO_CONFIG[:16])
        with self.assertRaises(ProtocolError):
            short.read_config()

    def test_r1_nk_full_memory_read_uses_thirteen_byte_commands(self):
        memory = bytearray(0x100)
        _put(memory, 1, R1_NK_DPI)
        transport = _CaptureMemoryV2(memory, R1_NK_CONFIG)
        self.assertEqual(transport.read_dpi(), R1_NK_DPI)
        reads = [
            call for call in transport.calls
            if call[0] == protocol.V2_CMD_READ_MEMORY
        ]
        self.assertEqual(len(reads), 7)
        self.assertEqual(
            [call[3][:2] for call in reads],
            [bytes((address & 0xFF, address >> 8))
             for address in (1, 11, 21, 31, 41, 51, 61)],
        )
        self.assertEqual([call[3][2] for call in reads], [10] * 6 + [6])
        self.assertTrue(all(call[1] == 10 and call[2] == 13 for call in reads))
        self.assertEqual(transport.read_config(), R1_NK_CONFIG)
        self.assertEqual(
            transport.calls[-1][:3],
            (protocol.V2_CMD_READ_CONFIG, 20, 18),
        )

    def test_captured_v2_replies_trim_to_declared_length(self):
        raw = bytes.fromhex(
            "08 72 00 3a 00 1a 01 03 ff ff 00 00 00 01 01 01 08 07 04"
        ) + bytes(45)
        self.assertEqual(len(raw), 64)
        self.assertEqual(protocol.decode_v2_reply(raw, 0x1A), b"\x03")
        self.assertIsNone(protocol.decode_v2_reply(raw[:6], 0x1A))
        self.assertIsNone(protocol.decode_v2_reply(raw, 0x09))
