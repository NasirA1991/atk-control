"""Protocol codec tests against frames captured from the vendor driver."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from atk_control import protocol


class ReceiverPairingTests(unittest.TestCase):
    def test_mad_fixed_rf_requires_verified_layout_and_checksum(self):
        transport = protocol.CompxTransport("/unused")
        def decode(token=b"\xaa\xbb\xcc", *, length=1, online=1, reserved=0, corrupt=False):
            body = bytes([3, 0, 0, 0, length, online]) + token + bytes(5) + bytes([reserved])
            frame = body + bytes([protocol.checksum(body) ^ int(corrupt)])
            transport._simple_command = lambda command: frame
            return transport.receiver_online()["rf_id"]

        self.assertEqual(decode(), "")
        transport.fixed_status_rf = True
        self.assertEqual(decode(), "CC BB AA")
        self.assertEqual(decode(online=0), "")
        self.assertEqual(decode(length=2), "")
        self.assertEqual(decode(length=3), "")
        self.assertEqual(decode(corrupt=True), "")
        self.assertEqual(decode(reserved=1), "")
        self.assertEqual(decode(bytes(3)), "")
        self.assertEqual(decode(b"\xff" * 3), "")

    def test_status_padding_cannot_become_an_identity(self):
        for length, expected in ((1, ""), (3, ""), (4, "CC BB AA")):
            reply = bytes([3, 0, 0, 0, length, 1, 0xAA, 0xBB, 0xCC])
            transport = SimpleNamespace(_simple_command=lambda _, frame=reply: frame)
            status = protocol.CompxTransport.receiver_online(transport)
            self.assertTrue(status["online"])
            self.assertEqual(status["rf_id"], expected)

    def test_zero_or_oversized_status_declarations_are_not_evidence(self):
        for length in (0, 11, 255):
            reply = bytes([3, 0, 0, 0, length, 1, 0xAA, 0xBB, 0xCC])
            transport = SimpleNamespace(_simple_command=lambda _, frame=reply: frame)
            self.assertIsNone(protocol.CompxTransport.receiver_online(transport))

    def test_trailing_frame_bytes_are_not_pairing_identity(self):
        frame = bytes([3, 0, 0, 0, 10, 1, 0xAA, 0xBB, 0xCC, 0, 0, 0, 0, 0, 0, 0])
        transport = SimpleNamespace(_simple_command=lambda _, frame=frame: frame)
        status = protocol.CompxTransport.receiver_online(transport)
        self.assertEqual(status["rf_id"], "CC BB AA")


class ChecksumTests(unittest.TestCase):
    def test_battery_query_from_capture(self) -> None:
        wire = bytes.fromhex("08 04 00 00 00 00 00 00 00 00 00 00 00 00 00 00 49")
        self.assertEqual(bytes([protocol.REPORT_ID]) + protocol.build_frame(protocol.CMD_BATTERY), wire)

    def test_read_eeprom_request_from_capture(self) -> None:
        wire = bytes.fromhex("08 08 00 00 0c 04 00 00 00 00 00 00 00 00 00 00 35")
        self.assertEqual(
            bytes([protocol.REPORT_ID]) + protocol.build_read(0x000C, 4),
            wire,
        )

    def test_identity_reply_from_capture(self) -> None:
        wire = bytes.fromhex("08 10 00 00 00 02 02 53 00 00 00 00 00 00 00 00 e6")
        payload = protocol.decode_report(wire)
        self.assertIsNotNone(payload)
        assert payload is not None
        self.assertEqual(payload[0], protocol.CMD_CID_MID)
        self.assertEqual(payload[4], 2)
        self.assertEqual((payload[5], payload[6]), (2, 83))

    def test_bad_checksum_is_rejected(self) -> None:
        wire = bytearray.fromhex("08 10 00 00 00 02 02 53 00 00 00 00 00 00 00 00 e6")
        wire[-1] ^= 0xFF
        self.assertIsNone(protocol.decode_report(bytes(wire)))

    def test_write_with_ten_data_bytes(self) -> None:
        frame = protocol.build_write(0x00A9, bytes(range(10)))
        self.assertEqual(len(frame), protocol.PAYLOAD_SIZE)
        self.assertEqual(protocol.checksum(frame[:15]), frame[15])


class UltraLongRangeReplyTests(unittest.TestCase):
    @staticmethod
    def reply(value=0, length=1, command=protocol.CMD_FAR_DISTANCE, status=0):
        payload = bytearray(protocol.PAYLOAD_SIZE)
        payload[0] = command
        payload[1] = status
        payload[4] = length
        payload[5] = value
        payload[15] = protocol.checksum(bytes(payload[:15]))
        return bytes(payload)

    def test_explicit_zero_and_one_are_accepted(self) -> None:
        for value, length in ((0, 1), (0, 10), (1, 1), (1, 10)):
            with self.subTest(value=value, length=length):
                self.assertEqual(protocol.far_distance_from_reply(
                    self.reply(value, length)
                ), (bool(value), length))

    def test_missing_length_is_not_off(self) -> None:
        with self.assertRaises(protocol.ProtocolError):
            protocol.far_distance_from_reply(self.reply(value=0, length=0))

    def test_length_and_value_are_validated(self) -> None:
        for kwargs in (
            {"length": 11},
            {"value": 2},
            {"value": 255},
            {"command": protocol.CMD_BATTERY},
            {"status": 1},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(protocol.ProtocolError):
                protocol.far_distance_from_reply(self.reply(**kwargs))

    def test_short_reply_is_rejected(self) -> None:
        with self.assertRaises(protocol.ProtocolError):
            protocol.far_distance_from_reply(b"\x17\x00")

    def test_setter_frame_matches_vendor_layout(self) -> None:
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                frame = protocol.build_far_distance(enabled)
                self.assertEqual(len(frame), protocol.PAYLOAD_SIZE)
                self.assertEqual(frame[0], protocol.CMD_SET_FAR_DISTANCE)
                self.assertEqual(frame[1:4], b"\x00\x00\x00")
                self.assertEqual(frame[4], protocol.MAX_EEPROM_CHUNK)
                self.assertEqual(frame[5], int(enabled))
                self.assertEqual(frame[6:15], bytes(9))
                self.assertEqual(protocol.checksum(frame[:15]), frame[15])


class DpiTests(unittest.TestCase):
    def test_step50_roundtrip(self) -> None:
        for dpi in (100, 400, 800, 1200, 3200, 1600, 30000):
            packed = protocol.pack_dpi_stage(dpi, dpi, "step50")
            self.assertEqual(protocol.unpack_dpi_stage(packed, "step50"), (dpi, dpi))

    def test_master_stage_is_little_endian_with_independent_doubling(self) -> None:
        for flags, expected in ((0, (400, 800)), (1, (800, 800)),
                                (16, (400, 1600)), (17, (800, 1600)), (2, None)):
            payload = bytes.fromhex("8f 01 1f 03") + bytes([flags])
            row = payload + bytes([(0x55 - sum(payload)) & 255])
            self.assertEqual(protocol.unpack_master_dpi_stage(row), expected)
            self.assertIsNone(protocol.unpack_master_dpi_stage(row[:-1]))
            self.assertIsNone(protocol.unpack_master_dpi_stage(row + b"\x00"))
            self.assertIsNone(protocol.unpack_master_dpi_stage(bytes([0]) + row[1:]))

    def test_known_800_stage(self) -> None:
        self.assertEqual(
            protocol.pack_dpi_stage(800, 800, "step50").hex(" "),
            "0f 0f 00 37",
        )

    def test_ultra_roundtrip(self) -> None:
        for dpi in (10, 400, 9990, 10000, 10050, 16000, 30000, 30100, 42000):
            packed = protocol.pack_dpi_stage(dpi, dpi, "ultra")
            decoded = protocol.unpack_dpi_stage(packed, "ultra")
            self.assertIsNotNone(decoded, dpi)
            assert decoded is not None
            self.assertEqual(decoded[0], dpi)

    def test_options_follow_vendor_grid(self) -> None:
        options = protocol.dpi_values(100, 30000, "step50")
        self.assertIn(100, options)
        self.assertIn(30000, options)
        self.assertNotIn(105, options)
        self.assertIn(10050, options)


class SnapDpiTests(unittest.TestCase):
    ULTRA = protocol.dpi_values(10, 42000, "ultra")
    STEP50 = protocol.dpi_values(50, 42000, "step50")

    def test_arrow_up_above_10k_reaches_the_next_value(self) -> None:
        # Spin step is 10 on ultra sensors, but the grid is 50 above 10,000.
        self.assertEqual(protocol.snap_dpi(12010, 12000, self.ULTRA, 10), 12050)
        self.assertEqual(protocol.snap_dpi(10010, 10000, self.ULTRA, 10), 10050)

    def test_arrow_down_above_10k_reaches_the_previous_value(self) -> None:
        self.assertEqual(protocol.snap_dpi(12040, 12050, self.ULTRA, 10), 12000)
        self.assertEqual(protocol.snap_dpi(10040, 10050, self.ULTRA, 10), 10000)

    def test_arrow_above_30k_on_step50_sensor(self) -> None:
        # Step 50, but the grid is 100 above 30,000.
        self.assertEqual(protocol.snap_dpi(30050, 30000, self.STEP50, 50), 30100)
        self.assertEqual(protocol.snap_dpi(30050, 30100, self.STEP50, 50), 30000)

    def test_typed_value_goes_to_nearest(self) -> None:
        self.assertEqual(protocol.snap_dpi(12301, 800, self.ULTRA, 10), 12300)
        self.assertEqual(protocol.snap_dpi(12340, None, self.ULTRA, 10), 12350)

    def test_on_grid_values_are_unchanged(self) -> None:
        self.assertEqual(protocol.snap_dpi(1610, 1600, self.ULTRA, 10), 1610)
        self.assertEqual(protocol.snap_dpi(12050, 12000, self.ULTRA, 10), 12050)

    def test_ends_of_the_range(self) -> None:
        self.assertEqual(protocol.snap_dpi(42010, 42000, self.ULTRA, 10), 42000)
        self.assertEqual(protocol.snap_dpi(0, 10, self.ULTRA, 10), 10)

    def test_every_arrow_press_lands_on_the_grid(self) -> None:
        for options, step in ((self.ULTRA, 10), (self.STEP50, 50)):
            value = options[0]
            while value < options[-1]:
                nxt = protocol.snap_dpi(value + step, value, options, step)
                self.assertIn(nxt, options)
                self.assertGreater(nxt, value)
                value = nxt
            while value > options[0]:
                nxt = protocol.snap_dpi(value - step, value, options, step)
                self.assertIn(nxt, options)
                self.assertLess(nxt, value)
                value = nxt


class ColourTests(unittest.TestCase):
    def test_rgb_roundtrip(self) -> None:
        packed = protocol.pack_rgb("#ff6b3d")
        self.assertIsNotNone(packed)
        assert packed is not None
        self.assertEqual(protocol.unpack_rgb(packed), "#ff6b3d")

    def test_invalid_colour(self) -> None:
        self.assertIsNone(protocol.pack_rgb("orange"))


class BcdTests(unittest.TestCase):
    def test_bcd(self) -> None:
        self.assertEqual(protocol.format_bcd("0112"), "1.12")
        self.assertEqual(protocol.format_bcd(""), "")

    def test_pairs(self) -> None:
        pair = protocol.pack_pair(0x1B)
        self.assertEqual(protocol.decode_pair(pair[0], pair[1]), 0x1B)
        self.assertIsNone(protocol.decode_pair(1, 2))


class V2FrameTests(unittest.TestCase):
    def test_frame_layout_and_checksum(self) -> None:
        frame = protocol.build_v2_frame(1, 3, 1, b"\x04", target=protocol.V2_TARGET_MOUSE)
        self.assertEqual(len(frame), 64)
        self.assertEqual(frame[0], 8)
        self.assertEqual(frame[2], protocol.V2_MARKER)
        self.assertEqual(frame[3], 3)
        self.assertEqual(frame[5], protocol.V2_TARGET_MOUSE)
        self.assertEqual(frame[6], 1)
        self.assertEqual(frame[7], 1)
        self.assertEqual(frame[8], 4)
        self.assertEqual(frame[1], sum(frame[2:]) & 0xFF)

    def test_decode_reply(self) -> None:
        raw = bytes((8, protocol.V2_MARKER, 0, 7, 1, 1, 1, 4)) + bytes(57)
        self.assertEqual(protocol.decode_v2_reply(raw, 1), b"\x04")
        self.assertIsNone(protocol.decode_v2_reply(raw, 2))

    def test_error_reply_raises(self) -> None:
        raw = bytes((8, protocol.V2_MARKER, 255, 0, 1, 1, 0)) + bytes(58)
        with self.assertRaises(protocol.ProtocolError):
            protocol.decode_v2_reply(raw, 1)

    def test_unsolicited_event_is_not_a_reply(self) -> None:
        # The status byte 0x73 marks a device event, not a command answer.
        raw = bytes((8, protocol.V2_MARKER, protocol.V2_EVENT_STATUS, 0, 1, 1, 1, 9)) + bytes(57)
        self.assertIsNone(protocol.decode_v2_reply(raw, 1))


class _RecordingV2(protocol.V2Transport):
    def __init__(self):
        super().__init__("/dev/null", wireless=True)
        self.calls = []

    def _command(self, command, param_length, command_length, data=b"", target=None):
        if target is None:
            target = protocol.V2_TARGET_MOUSE
        self.calls.append((command, param_length, command_length, data, target))
        if command == protocol.V2_CMD_READ_MEMORY:
            count = data[2]
            # The reply echoes the requested address and length, then the data.
            return data[0:2] + bytes((count,)) + bytes((data[0] + i) & 0xFF for i in range(count))
        if command == protocol.V2_CMD_READ_CONFIG:
            config = bytearray(18)
            config[2] = 4
            return bytes(config)
        return b""


class V2TransportCommandTests(unittest.TestCase):
    def test_read_memory_chunks_and_target(self) -> None:
        transport = _RecordingV2()
        data = transport.read_memory(1, 12)
        self.assertEqual(len(data), 12)
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(transport.calls[0][3], b"\x01\x00\x0a")
        self.assertEqual(transport.calls[1][3], b"\x0b\x00\x02")
        self.assertTrue(all(call[4] == protocol.V2_TARGET_MOUSE for call in transport.calls))

    def test_setters_build_expected_payloads(self) -> None:
        transport = _RecordingV2()
        transport.set_rate(8000)
        self.assertEqual(transport.calls[-2][0], protocol.V2_CMD_SET_RATE)
        self.assertEqual(transport.calls[-2][3], b"\x04")
        transport.set_dpi(0, 1600, 1600, "#ff0000", True)
        self.assertEqual(
            transport.calls[-1][3],
            bytes((0, 0x40, 0x06, 0x40, 0x06, 0, 0, 0xFF, 0, 1)),
        )
        transport.set_profile(1)
        self.assertEqual(transport.calls[-1][3], b"\x00")
        transport.set_button(2, (1, 0, 2, 0))
        self.assertEqual(transport.calls[-1][3], bytes((2, 1, 0, 2, 0)))
        transport.set_lighting(2, 170, 15)
        self.assertEqual(transport.calls[-1][3], bytes((2, 170, 15)))


class _StaleMemoryV2(protocol.V2Transport):
    """Replies carry the address of an earlier chunk."""

    def __init__(self) -> None:
        super().__init__("/dev/null", wireless=True)

    def _command(self, command, param_length, command_length, data=b"", target=None):
        return b"\x09\x00" + bytes((data[2],)) + bytes(data[2])


class V2MemoryReplyTests(unittest.TestCase):
    def test_stale_memory_reply_is_rejected(self) -> None:
        transport = _StaleMemoryV2()
        with self.assertRaises(protocol.ProtocolError):
            transport.read_memory(1, 12)


class _BatteryV2(protocol.V2Transport):
    def __init__(self, battery: bytes, charging: bytes) -> None:
        super().__init__("/dev/null", wireless=True)
        self._battery = battery
        self._charging = charging

    def _command(self, command, param_length, command_length, data=b"", target=None):
        if command == protocol.V2_BATTERY_CMD:
            return self._battery
        if command == protocol.V2_CMD_READ_CHARGING:
            return self._charging
        return b""


class V2BatteryTests(unittest.TestCase):
    def test_voltage_is_read_from_the_battery_reply(self) -> None:
        # R1 NK evidence: 52 c6 0f = 82 %, 4038 mV.
        transport = _BatteryV2(bytes((82, 0xC6, 0x0F)), b"\x00")
        self.assertEqual(
            transport.read_battery(),
            {"percent": 82, "charging": False, "millivolts": 4038},
        )

    def test_implausible_voltage_is_dropped(self) -> None:
        transport = _BatteryV2(bytes((82, 0x00, 0x00)), b"\x3b")
        battery = transport.read_battery()
        self.assertIsNone(battery["millivolts"])
        self.assertTrue(battery["charging"])

    def test_short_battery_reply_has_no_voltage(self) -> None:
        transport = _BatteryV2(bytes((76,)), b"\x00")
        self.assertIsNone(transport.read_battery()["millivolts"])


class DiscoveryTests(unittest.TestCase):
    def _interface(self, root: Path, name: str, descriptor: bytes,
                   vendor: int = 0x373B, product: int = 0x1216,
                   unique_id: str = "") -> Path:
        device = root / name / "device"
        device.mkdir(parents=True)
        (device / "uevent").write_text(
            f"HID_ID=0003:{vendor:08X}:{product:08X}\n"
            "HID_NAME=ATK A9 Plus 2.0\n"
            + (f"HID_UNIQ={unique_id}\n" if unique_id else ""),
            encoding="utf-8",
        )
        (device / "report_descriptor").write_bytes(descriptor)
        (device / "bcdDevice").write_text("0110\n", encoding="ascii")
        return device

    def test_v2_ff05_interface_is_supported_for_telemetry(self) -> None:
        descriptor = bytes.fromhex("0605ff09028508953f7508")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._interface(root, "hidraw-a9", descriptor, 0x373B, 0x11DC)
            found = protocol.discover_all(base=root)
        self.assertEqual(len(found), 1)
        info = found[0]
        self.assertTrue(info.supported)
        self.assertEqual(info.protocol, "v2")
        self.assertEqual(info.unsupported_reason, "")
        self.assertEqual(info.usage_pages, (0xFF05,))
        self.assertEqual(info.report_ids, (8,))
        self.assertIn("373b:11dc", f"{info.vendor_id:04x}:{info.product_id:04x}")

    def test_hid_unique_identifier_is_kept_for_local_enrollment(self) -> None:
        descriptor = bytes.fromhex("0602ff09028508951075088102")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._interface(
                root, "hidraw-unique", descriptor, 0x373B, 0x1040,
                unique_id="LOCAL-ONLY-IDENTIFIER",
            )
            found = protocol.discover_all(base=root)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].unique_id, "LOCAL-ONLY-IDENTIFIER")

    def test_incomplete_ff05_interface_is_explained(self) -> None:
        descriptor = bytes.fromhex("0605ff0902850895407508")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._interface(root, "hidraw-a9", descriptor)
            found = protocol.discover_all(base=root)
        self.assertEqual(len(found), 1)
        self.assertFalse(found[0].supported)
        self.assertIn("63-byte", found[0].unsupported_reason)

    def test_supported_ff02_interface_remains_supported(self) -> None:
        descriptor = bytes.fromhex("0602ff09028508951075088102")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._interface(root, "hidraw-mad", descriptor, 0x373B, 0x1040)
            found = protocol.discover_all(base=root)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].supported)
        self.assertEqual(found[0].unsupported_reason, "")

    def test_missing_descriptor_is_explained(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._interface(root, "hidraw-empty", b"")
            found = protocol.discover_all(base=root)
        self.assertEqual(len(found), 1)
        self.assertFalse(found[0].supported)
        self.assertEqual(found[0].unsupported_reason, "no readable report descriptor")

    def test_descriptor_parser_does_not_crash_on_truncated_data(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._interface(root, "hidraw-short", b"\x06\x05")
            found = protocol.discover_all(base=root)
        self.assertEqual(len(found), 1)
        self.assertFalse(found[0].supported)


if __name__ == "__main__":
    unittest.main()
