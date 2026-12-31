"""Controller tests against an in-memory COMPX register file."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from atk_control import controller, devices, protocol
from atk_control.game_profiles import identity_from_device
from atk_control.protocol import DeviceInfo, PermissionDenied, pack_pair, pack_rgb
from atk_control.state import MouseState


def put(mem: bytearray, addr: int, data: bytes) -> None:
    mem[addr:addr + len(data)] = data


class FakeTransport:
    def __init__(self) -> None:
        self.mem = bytearray(0x2000)
        self.writes: list[tuple[int, bytes]] = []
        self.profile = 1
        self.closed = False
        self.ultra_long_range = False
        self.far_distance_reads = 0
        self.far_distance_writes = []
        self._fill()

    def _fill(self) -> None:
        put(self.mem, 0x0000, pack_pair(0x40) + pack_pair(4) + pack_pair(2) + b"\x00\x00\x00\x00")
        for index, dpi in enumerate((400, 800, 1600, 3200)):
            put(self.mem, 0x000C + index * 4, protocol.pack_dpi_stage(dpi, dpi, "step50"))
        colours = ("#4cd7d0", "#8ee36b", "#ff8a4c", "#ffd166")
        for index, colour in enumerate(colours):
            group = 0x002C + (index // 2) * 8
            if not self.mem[group:group + 4]:
                put(self.mem, group, b"\x00\x00\x00\x00" * 2)
            record = pack_rgb(colour)
            assert record
            put(self.mem, group + (index % 2) * 4, record)
        put(self.mem, 0x004C, pack_pair(1) + pack_pair(0x80) + pack_pair(3) + pack_pair(1))
        put(self.mem, 0x00A9, pack_pair(2) + pack_pair(1) + pack_pair(30) + pack_pair(0) + pack_pair(1))
        put(self.mem, 0x00BD, pack_pair(0) + pack_pair(0))
        put(self.mem, 0x00B5, bytes((1, 0x54, 6, 0x4F, 1, 0x54)))
        put(self.mem, 0x000A, pack_pair(1))
        buttons = (
            (1, 1, 0), (1, 2, 0),
            (1, 4, 0), (1, 8, 0),
            (1, 16, 0), (2, 1, 0),
        )
        for index, (key_class, value1, value2) in enumerate(buttons):
            check = (0x55 - key_class - value1 - value2) & 0xFF
            put(self.mem, 0x0060 + index * 4, bytes((key_class, value1, value2, check)))

    def close(self) -> None:
        self.closed = True

    def read_eeprom(self, addr: int, length: int) -> bytes:
        return bytes(self.mem[addr:addr + length])

    def write_eeprom(self, addr: int, data: bytes) -> None:
        self.writes.append((addr, bytes(data)))
        self.mem[addr:addr + len(data)] = data

    def read_battery(self):
        return {"percent": 76, "charging": False, "millivolts": 3980}

    def read_identity(self):
        return 2, 54

    def read_firmware(self, attempts=1):
        return "3.00"  # MAD R+ rotation minimum in HUB 3.2.37

    def read_far_distance(self):
        self.far_distance_reads += 1
        return self.ultra_long_range, 1

    def set_far_distance(self, enabled: bool) -> None:
        self.far_distance_writes.append(bool(enabled))
        self.ultra_long_range = bool(enabled)

    def read_profile(self):
        return self.profile

    def set_profile(self, profile: int):
        self.profile = profile

    def receiver_online(self):
        return {"online": True, "status": 1, "rf_id": "A4 19 7C"}


class _ProfileCommitFailure(FakeTransport):
    def __init__(self) -> None:
        super().__init__()
        self.profile_calls: list[int] = []

    def set_profile(self, profile: int):
        self.profile_calls.append(profile)
        if len(self.profile_calls) == 2:
            raise protocol.ProtocolError("link dropped during commit")
        self.profile = profile


class _ExperimentalIdentity(FakeTransport):
    def read_identity(self):
        return 2, 36


class _UnverifiedIdentity(FakeTransport):
    def read_identity(self):
        return 9, 9


class _ButtonFailure(FakeTransport):
    fail_writes = False

    def write_eeprom(self, addr: int, data: bytes) -> None:
        if self.fail_writes and addr >= 0x0060 and addr < 0x0078:
            self.fail_writes = False
            raise protocol.ProtocolError("simulated button write failure")
        super().write_eeprom(addr, data)


class _ColorReadFailure(FakeTransport):
    def read_eeprom(self, addr: int, length: int) -> bytes:
        if addr == 0x003C:
            raise protocol.ProtocolError("colour group unavailable")
        return super().read_eeprom(addr, length)


class _PollingChangesMidway(FakeTransport):
    """Polling changes to 1000 Hz on the mouse after the first DPI write."""

    def write_eeprom(self, addr: int, data: bytes) -> None:
        super().write_eeprom(addr, data)
        if 0x000C <= addr < 0x002C:
            self.mem[0:2] = pack_pair(0x01)


class _BadBattery(FakeTransport):
    def read_battery(self):
        return {"percent": 255, "charging": False, "millivolts": 3980}


class _WrongBrightness(FakeTransport):
    def write_eeprom(self, addr, data):
        super().write_eeprom(addr, data)
        if addr == 0x004C:
            self.mem[0x004E:0x0050] = pack_pair(0x10)


class _DeniedBattery(FakeTransport):
    def read_battery(self):
        raise PermissionDenied("denied")


class _LaggingActiveAfterStageRemoval(FakeTransport):
    """System reads report the old active stage for a few replies."""

    def __init__(self) -> None:
        super().__init__()
        self.lag = 0
        self._masked_active: bytes | None = None

    def write_eeprom(self, addr: int, data: bytes) -> None:
        if addr == 0x0002 and len(data) >= 4 and self.lag > 0:
            self._masked_active = bytes(self.mem[4:6])
        super().write_eeprom(addr, data)

    def read_eeprom(self, addr: int, length: int) -> bytes:
        data = bytearray(super().read_eeprom(addr, length))
        if (
            addr == 0
            and length >= 6
            and self.lag > 0
            and self._masked_active is not None
        ):
            data[4:6] = self._masked_active
            self.lag -= 1
        return bytes(data)


class _FirstDPIWriteIgnored(FakeTransport):
    """Drop the first write to one stage, modeling a firmware settle window."""

    def __init__(self, address: int) -> None:
        super().__init__()
        self.address = address
        self.ignore = True

    def write_eeprom(self, addr: int, data: bytes) -> None:
        if self.ignore and addr == self.address:
            self.ignore = False
            return
        super().write_eeprom(addr, data)


class ControllerTests(unittest.TestCase):
    def test_reported_system_rows(self) -> None:
        # Only the system block from issues #11, #19 and #29, respectively.
        for cid, mid, firmware, row, guard, toggle in (
            (1, 3, "3.03", "20 35 04 51 02 53 00 55 00 55", 0, None),
            (1, 62, "1.21", "40 15 05 50 01 54 00 55 00 55", 0, False),
            (2, 32, "3.15", "01 54 01 54 00 55 00 55 00 55", None, None),
        ):
            with self.subTest(cid=cid, mid=mid):
                self.fake.read_identity = lambda: (cid, mid)
                self.fake.read_firmware = lambda attempts=1: firmware
                self.fake.mem[:10] = bytes.fromhex(row)
                # F1 reports five stages. The base fake only provides four.
                self.fake.mem[0x1C:0x20] = protocol.pack_dpi_stage(1600, 1600, "ultra")
                state = self.ctl.read_full()
                self.assertEqual((state.wheel_guard_ms, state.dpi_toggle_enabled), (guard, toggle))
        self.assertFalse(self.fake.writes)

    def test_read_only_system_extras_by_identity(self) -> None:
        for cid, mid, delay, toggle in (
            (1, 3, 30, None), (1, 37, 30, None), (1, 62, 30, True),
            (2, 54, None, None), (1, 26, None, None), (1, 250, None, None),
        ):
            with self.subTest(cid=cid, mid=mid):
                self.fake.read_identity = lambda: (cid, mid)
                self.fake.mem[6:10] = pack_pair(3) + pack_pair(0x81)
                state = self.ctl.read_full()
                self.assertEqual((state.wheel_guard_ms, state.dpi_toggle_enabled), (delay, toggle))
        self.assertFalse(self.fake.writes)

    def test_system_extras_distinguish_off_from_unavailable(self) -> None:
        self.fake.read_identity = lambda: (1, 62)
        self.fake.mem[6:10] = pack_pair(0) + pack_pair(3)
        state = self.ctl.read_full()
        self.assertEqual(state.wheel_guard_ms, 0)
        self.assertIs(state.dpi_toggle_enabled, False)
        self.fake.mem[6:10] = bytes(4)
        state = self.ctl.read_live()
        self.assertIsNone(state.wheel_guard_ms)
        self.assertIsNone(state.dpi_toggle_enabled)
        self.ctl._read_system_extras(state, b"")
        self.assertIsNone(state.wheel_guard_ms)
        self.assertFalse(self.fake.writes)

    def test_read_live_clears_extras_when_the_system_read_fails(self) -> None:
        self.fake.read_identity = lambda: (1, 62)
        self.fake.mem[6:10] = pack_pair(3) + pack_pair(0x81)
        self.ctl.read_full()
        with patch.object(self.ctl, "_read_optional", return_value=None):
            state = self.ctl.read_live()
        self.assertIsNone(state.wheel_guard_ms)
        self.assertIsNone(state.dpi_toggle_enabled)
        self.assertFalse(self.fake.writes)

    def test_rotation_requires_model_and_valid_row(self) -> None:
        for mid, row in ((67, pack_pair(0) + pack_pair(0)), (54, bytes(4))):
            self.fake.read_identity = lambda: (2, mid)
            self.fake.mem[0xBD:0xC1] = row
            state = self.ctl.read_full()
            self.assertFalse(state.supports_angle)
            self.assertFalse(self.ctl.caps.angle)
            with self.assertRaises(protocol.ProtocolError):
                self.ctl.set_angle(5, True)
        self.assertFalse(self.fake.writes)

    def setUp(self) -> None:
        info = DeviceInfo(
            path="/dev/hidraw-test",
            vendor_id=0x373B,
            product_id=0x1040,
            product_name="Compx MAD 8K DONGLE",
            bcd_device="0112",
        )
        self.ctl = controller.Controller(info)
        self.fake = FakeTransport()
        self.ctl.transport = self.fake
        self.state = self.ctl.read_full()

    def test_controller_uses_vendor_lock_scope(self) -> None:
        info = DeviceInfo(
            path="/dev/hidraw-test",
            vendor_id=0x373B,
            product_id=0x1040,
            product_name="MAD 8K",
            bcd_device="0112",
        )
        self.assertEqual(
            controller.Controller(info).transport.lock_scope,
            "vendor-373b",
        )

    def test_full_read(self) -> None:
        state = self.state
        self.assertEqual(state.model_name, "MAD R +")
        self.assertEqual(state.sensor, "PAW3395")
        self.assertEqual(state.firmware, "3.00")
        self.assertEqual(state.identity, "2, 54")
        self.assertTrue(state.via_receiver)
        self.assertEqual(state.receiver_name, "MAD 8K Dongle")
        self.assertEqual(state.battery, 76)
        self.assertFalse(state.charging)
        self.assertEqual(state.voltage_mv, 3980)
        self.assertEqual(state.polling_rate, 8000)
        self.assertEqual(state.dpi, 1600)
        self.assertEqual(state.stage_count, 4)
        self.assertEqual(state.active_stage, 2)
        self.assertEqual(state.stage_colors, ["#4cd7d0", "#8ee36b", "#ff8a4c", "#ffd166"])
        self.assertEqual(state.lod_mm, 1.0)
        self.assertEqual(state.debounce_ms, 2)
        self.assertTrue(state.motion_sync)
        self.assertEqual(state.sleep_seconds, 300)
        self.assertTrue(state.ripple_control)
        self.assertFalse(state.straight_line)
        self.assertTrue(state.supports_angle)
        self.assertTrue(state.supports_lighting)
        self.assertTrue(state.supports_performance_mode)
        self.assertEqual(state.sensor_mode, 1)
        self.assertEqual(state.profile, 2)
        self.assertEqual(len(state.buttons), 5)
        self.assertEqual(state.buttons[0].action, "Left click")

    def test_stage_colour_groups_are_read_once(self) -> None:
        base = protocol.ADDR_STAGE_COLOR_BASE
        with patch.object(self.fake, "read_eeprom", wraps=self.fake.read_eeprom) as read:
            self.ctl.read_full()
        groups = [
            call.args[0] for call in read.call_args_list
            if call.args[0] in (base, base + 8)
        ]
        self.assertEqual(groups, [base, base + 8])

    def test_corrupt_button_record_preserves_slots_and_addresses(self) -> None:
        # Middle is slot 2.  Its bad checksum must not hide Back/Forward or
        # shift their write addresses.
        put(self.fake.mem, 0x0068, b"\x01\x20\x00\x00")
        state = self.ctl.read_full()
        self.assertEqual(len(state.buttons), 5)
        self.assertFalse(state.buttons[2].readable)
        self.assertEqual(state.buttons[2].action, "Unreadable")
        self.assertEqual(state.buttons[3].action_id, "back")
        with self.assertRaises(protocol.ProtocolError):
            self.ctl.set_button_action(2, "back")
        self.assertEqual(self.ctl.set_button_action(3, "forward"), "Forward")
        self.assertIn((0x006C, controller.pack_button_record(1, 16, 0)), self.fake.writes)
        self.assertNotIn((0x0068, controller.pack_button_record(1, 16, 0)), self.fake.writes)

    def test_invalid_battery_reading_is_discarded(self) -> None:
        bad = _BadBattery()
        ctl = controller.Controller(self.ctl.info)
        ctl.transport = bad
        state = ctl.read_full()
        self.assertIsNone(state.battery)
        self.assertIsNone(state.charging)
        self.assertEqual(state.voltage_mv, 3980)

    def test_polling_and_dpi_writes(self) -> None:
        self.assertEqual(self.ctl.set_polling(4000), 4000)
        self.assertEqual(self.ctl.state.polling_rate, 4000)
        self.assertEqual(self.fake.writes[-1], (0x0000, pack_pair(0x20)))
        x, y = self.ctl.set_stage_dpi(2, 800, 800)
        self.assertEqual((x, y), (800, 800))
        self.assertEqual(self.ctl.state.stages[2], (800, 800))
        self.assertEqual(self.ctl.set_active_stage(1), 1)
        self.assertEqual(self.ctl.state.dpi, 800)

    def test_sensor_settings(self) -> None:
        self.assertEqual(self.ctl.set_lift_off_code(2), 2)
        self.assertEqual(self.ctl.state.lod_mm, 2.0)
        self.assertEqual(self.ctl.set_debounce(4), 4)
        self.assertFalse(self.ctl.set_motion_sync(False))
        self.assertEqual(self.ctl.set_sleep(120), 120)
        self.assertTrue(self.ctl.set_straight_line(True))
        self.assertFalse(self.ctl.set_ripple(False))
        self.assertEqual(self.ctl.set_angle(-15, True), (-15, True))

    def test_unverified_model_rejects_button_and_max_writes(self) -> None:
        info = DeviceInfo(
            path="/dev/hidraw-test",
            vendor_id=0x9999,
            product_id=0x9999,
            product_name="Unknown mouse",
            bcd_device="0000",
        )
        ctl = controller.Controller(info)
        ctl.transport = _UnverifiedIdentity()
        ctl.read_full()
        self.assertFalse(ctl.state.supports_button_remap)
        self.assertFalse(ctl.state.supports_sensor_max)
        self.assertTrue(ctl.read_only)
        # A direct caller must not be able to write to an unidentified model;
        # the guard lives in the controller, not only in the worker and CLI.
        for write in (
            lambda: ctl.set_button_action(4, "back"),
            lambda: ctl.set_sensor_mode(2),
            lambda: ctl.set_sensor_mode(1),
            lambda: ctl.set_polling(500),
            lambda: ctl.set_led_mode(1, 1, 1),
        ):
            with self.assertRaises(protocol.ProtocolError):
                write()

    def test_button_reset_restores_original_on_partial_failure(self) -> None:
        fake = _ButtonFailure()
        self.ctl.transport = fake
        original = [fake.read_eeprom(0x0060 + i * 4, 4) for i in range(5)]
        fake.fail_writes = True
        with self.assertRaises(protocol.ProtocolError):
            self.ctl.reset_buttons()
        self.assertEqual(
            [fake.read_eeprom(0x0060 + i * 4, 4) for i in range(5)], original
        )
        self.assertEqual(self.ctl.state.buttons[0].action_id, "left")

    def test_sensor_mode_and_buttons(self) -> None:
        self.assertEqual(self.ctl.set_sensor_mode(2), 2)
        self.assertEqual(self.ctl.state.sensor_mode, 2)
        self.assertTrue(self.ctl.state.performance_mode)
        self.assertEqual(self.ctl.set_button_action(4, "back"), "Back")
        self.assertEqual(self.ctl.state.buttons[4].action_id, "back")
        self.ctl.reset_buttons()
        self.assertEqual(self.ctl.state.buttons[4].action_id, "forward")

    def test_stage_count_aborts_before_writes_when_colour_group_is_unreadable(self) -> None:
        self.ctl.transport = _ColorReadFailure()
        before = bytes(self.ctl.transport.mem)
        with self.assertRaises(protocol.ProtocolError):
            self.ctl.add_stage()
        self.assertEqual(self.ctl.transport.writes, [])
        self.assertEqual(bytes(self.ctl.transport.mem), before)

    def test_stage_count(self) -> None:
        group = 0x002C + (4 // 2) * 8
        put(self.fake.mem, group + 4, b"\x11\x22\x33\x00")
        self.assertEqual(self.ctl.add_stage(), 5)
        self.assertEqual(self.ctl.state.stage_count, 5)
        self.assertEqual(self.ctl.state.stages[-1], (3200, 3200))
        self.assertEqual(self.fake.read_eeprom(group + 4, 4), b"\x11\x22\x33\x00")
        self.assertEqual(self.ctl.remove_last_stage(), 4)
        self.assertEqual(self.ctl.state.stage_count, 4)

    def test_removing_the_only_left_click_needs_force(self) -> None:
        writes_before = list(self.fake.writes)
        for action in ("disabled", "right", "dpi_cycle"):
            with self.assertRaises(controller.LeftClickLockout):
                self.ctl.set_button_action(0, action)
        self.assertEqual(self.fake.writes, writes_before)
        self.assertEqual(self.ctl.state.buttons[0].action_id, "left")
        self.assertEqual(self.ctl.set_button_action(0, "right", force=True), "Right click")
        self.assertEqual(self.ctl.state.buttons[0].action_id, "right")

    def test_left_click_may_move_once_another_button_has_it(self) -> None:
        self.assertEqual(self.ctl.set_button_action(4, "left"), "Left click")
        self.assertEqual(self.ctl.set_button_action(0, "back"), "Back")
        # Button 5 is now the only Left click, so it is protected in turn.
        with self.assertRaises(controller.LeftClickLockout):
            self.ctl.set_button_action(4, "forward")

    def test_lockout_guard_ignores_maps_that_already_lack_left_click(self) -> None:
        self.ctl.set_button_action(0, "middle", force=True)
        # No Left click anywhere: other edits are not blocked by the guard.
        self.assertEqual(self.ctl.set_button_action(2, "back"), "Back")

    def test_stage_count_writes_leave_polling_alone(self) -> None:
        # The mouse (or another tool) switches polling to 1000 Hz while
        # add_stage() is busy writing the new DPI record.  The stage-count
        # write must not put the old polling value back.
        fake = _PollingChangesMidway()
        self.ctl.transport = fake
        self.assertEqual(self.ctl.add_stage(), 5)
        self.assertEqual(bytes(fake.mem[0:2]), pack_pair(0x01))
        self.assertEqual(self.ctl.remove_last_stage(), 4)
        self.assertEqual(bytes(fake.mem[0:2]), pack_pair(0x01))
        system_writes = [(addr, data) for addr, data in fake.writes if addr < 0x000A]
        self.assertTrue(system_writes)
        for addr, _data in system_writes:
            self.assertGreaterEqual(addr, 0x0002, "a stage-count write touched polling")

    def test_remove_last_stage_retries_a_lagging_active_stage(self) -> None:
        self.ctl.set_active_stage(3)
        fake = _LaggingActiveAfterStageRemoval()
        self.ctl.transport = fake
        self.ctl.read_full()
        self.ctl.set_active_stage(3)
        fake.lag = 2
        self.assertEqual(self.ctl.remove_last_stage(), 3)
        self.assertEqual(self.ctl.state.active_stage, 2)

        fake.lag = 99
        with self.assertRaisesRegex(
            protocol.ProtocolError, "active DPI stage"
        ):
            self.ctl.remove_last_stage()

    def test_active_stage_dpi_retries_a_settling_write(self) -> None:
        fake = _FirstDPIWriteIgnored(controller.ADDR_DPI_BASE + 2 * 4)
        self.ctl.transport = fake
        self.ctl.read_full()
        self.assertEqual(self.ctl.set_active_stage_dpi(1000, 1000), (1000, 1000))

    def test_active_stage_dpi_reads_the_current_hardware_stage(self) -> None:
        self.assertEqual(self.ctl.state.active_stage, 2)
        put(self.fake.mem, 0x0004, pack_pair(1))
        self.assertEqual(self.ctl.set_active_stage_dpi(1000, 1000), (1000, 1000))
        self.assertEqual(self.ctl.state.active_stage, 1)
        self.assertEqual(self.ctl.state.dpi, 1000)
        self.assertEqual(self.ctl.state.stages[1], (1000, 1000))

    def test_remove_last_stage_moves_active_stage_in_range(self) -> None:
        self.ctl.set_active_stage(3)
        self.assertEqual(self.ctl.remove_last_stage(), 3)
        system = self.fake.read_eeprom(0x0000, 6)
        self.assertEqual(protocol.decode_pair(system[2], system[3]), 3)
        self.assertEqual(protocol.decode_pair(system[4], system[5]), 2)
        self.assertEqual(self.ctl.state.active_stage, 2)

    def test_commit_settings_round_trips_profile(self) -> None:
        self.ctl.transport.profile = 0  # the mouse is on profile 1
        self.ctl.state.profile = 3  # stale cache, must not be trusted
        self.ctl.commit_settings()
        self.assertEqual(self.ctl.transport.profile, 0)
        self.assertEqual(self.ctl.state.profile, 1)

    def test_commit_keeps_the_profile_the_mouse_reports(self) -> None:
        # The profile button moved the mouse to profile 2 after the last full
        # read.  Committing must return to 2, not to the cached 1.
        self.ctl.state.profile = 1
        self.ctl.transport.profile = 1
        self.ctl.commit_settings()
        self.assertEqual(self.ctl.transport.profile, 1)
        self.assertEqual(self.ctl.state.profile, 2)

    def test_identity_loss_keeps_the_known_model(self) -> None:
        first = self.ctl.read_full()
        self.assertEqual(first.model_name, "MAD R +")
        self.assertFalse(first.read_only)

        def failing_identity(attempts: int = 3):
            raise protocol.ProtocolError("the mouse is asleep")

        self.ctl.transport.read_identity = failing_identity
        with self.assertRaises(protocol.ProtocolError):
            self.ctl.read_full()
        # The model and its DPI family survive a dropped poll: downgrading to
        # an unknown model here misread ultra-encoded DPI by a factor of five.
        self.assertIsNotNone(self.ctl.model)
        assert self.ctl.model is not None
        self.assertEqual(self.ctl.model.name, "MAD R +")
        self.assertFalse(self.ctl.read_only)

    def test_receiver_online_is_not_retried_forever(self) -> None:
        receiver = FakeTransport()
        receiver.receiver_online = lambda: None
        self.ctl.transport = receiver
        self.ctl.info.product_id = 0x1040
        self.ctl.info.product_name = "MAD 8K DONGLE"
        calls = {"n": 0}

        def failing():
            calls["n"] += 1
            return None

        receiver.receiver_online = failing
        for _ in range(6):
            self.ctl.read_live()
        self.assertLessEqual(calls["n"], 3)

    def test_commit_settings_attempts_profile_restore_after_failure(self) -> None:
        fake = _ProfileCommitFailure()
        self.ctl.transport = fake
        fake.profile = 0  # profile 1 on the mouse
        self.ctl.state.profile = 1
        with self.assertRaises(protocol.ProtocolError):
            self.ctl.commit_settings()
        self.assertEqual(fake.profile_calls, [1, 0, 0])

    def test_lighting_and_profile(self) -> None:
        mode, brightness, speed = self.ctl.set_led_mode(2, 2, 2)
        self.assertEqual((mode, brightness, speed), (2, 2, 2))
        self.assertEqual(self.ctl.set_performance_mode(False), False)
        self.assertEqual(self.ctl.set_stage_color(1, "#112233"), "#112233")
        self.assertEqual(self.ctl.set_stage_color(1, "112233"), "#112233")
        self.assertEqual(self.ctl.set_stage_color(1, "AABBCC"), "#aabbcc")
        self.assertEqual(self.ctl.set_profile(3), 3)

    def test_led_brightness_mismatch_is_rejected(self) -> None:
        self.ctl.transport = _WrongBrightness()
        with self.assertRaises(protocol.ProtocolError):
            self.ctl.set_led_mode(1, 2, 1)

    def test_led_off_ignores_brightness_and_speed(self) -> None:
        self.assertEqual(self.ctl.set_led_mode(0, 2, 1)[0], 0)

    def test_permission_denied_is_not_swallowed(self) -> None:
        self.ctl.transport = _DeniedBattery()
        with self.assertRaises(PermissionDenied):
            self.ctl.read_live()

    def test_read_live(self) -> None:
        live = self.ctl.read_live()
        self.assertIsInstance(live, MouseState)
        self.assertEqual(live.battery, 76)
        self.assertEqual(live.polling_rate, 8000)

    def test_raw_register_dump(self) -> None:
        raw = self.ctl.collect_raw_registers(0x0000, 0x0020)
        self.assertIn(0x0000, raw)
        self.assertIsNotNone(raw[0x0000])
        assert raw[0x0000] is not None
        self.assertEqual(len(raw[0x0000]), 10)

    def test_bad_dpi_value_is_rejected(self) -> None:
        with self.assertRaises(protocol.ProtocolError):
            self.ctl.set_stage_dpi(0, 12345, 12345)


    def test_experimental_catalog_model_is_read_only(self) -> None:
        info = DeviceInfo(
            path="/dev/hidraw-test",
            vendor_id=0x373B,
            product_id=0x1014,
            product_name="ATK F1 Pro",
            bcd_device="0112",
        )
        ctl = controller.Controller(info)
        ctl.transport = _ExperimentalIdentity()
        state = ctl.read_full()
        self.assertEqual(state.model_name, "ATK F1 Pro")
        self.assertTrue(state.experimental)
        self.assertTrue(state.read_only)
        self.assertTrue(ctl.read_only)


if __name__ == "__main__":
    unittest.main()


class _FakeV2Transport:
    def __init__(self):
        self.opened = False
        self.closed = False
        self.battery = {"percent": 64, "charging": True, "millivolts": None}
        self.config = bytearray(18)
        self.config[2] = 0
        self.config[5] = 0
        self.config[6] = 0
        self.config[7] = 0
        self.config[8] = 0
        self.config[9:11] = (120).to_bytes(2, "little")
        self.config[11] = 0
        self.dpi = bytearray(66)
        self.dpi[0] = 0
        self.dpi[1] = 4
        for index, (x, y, color) in enumerate((
            (1600, 1600, "#ff0000"), (3200, 3200, "#00ff00"),
            (6400, 6400, "#0000ff"), (12800, 12800, "#ffffff"),
        )):
            self._put_stage(index, x, y, color)
        self.sensor = 0
        self.light = bytes((2, 170, 15))
        self.buttons = bytearray(30)
        for index, action in enumerate((
            (1, 0, 0, 0), (1, 0, 1, 0), (1, 0, 2, 0),
            (1, 0, 3, 0), (1, 0, 4, 0), (10, 0, 0, 0),
        )):
            self.buttons[index * 5:index * 5 + 5] = bytes(action) + b"\0"
        self.identity = (2, 1)

    def _put_stage(self, index, x, y, color):
        offset = 2 + index * 8
        self.dpi[offset:offset + 2] = x.to_bytes(2, "little")
        self.dpi[offset + 2:offset + 4] = y.to_bytes(2, "little")
        r, g, b = bytes.fromhex(color.lstrip("#"))
        self.dpi[offset + 4:offset + 7] = bytes((b, g, r))

    def open(self):
        self.opened = True

    def close(self):
        self.closed = True

    def read_identity(self):
        return self.identity

    def read_version(self):
        return "1.03"

    def read_config(self):
        return bytes(self.config)

    def read_dpi(self):
        return bytes(self.dpi)

    def read_sensor_mode(self):
        return self.sensor

    def read_lighting(self):
        return self.light

    def read_buttons(self):
        return bytes(self.buttons)

    def read_battery(self):
        if isinstance(self.battery, Exception):
            raise self.battery
        return dict(self.battery)

    def read_online(self):
        return True

    def read_dongle_version(self):
        return "1.0.19"

    def read_memory(self, address, length):
        if address == 1 and length == 1:
            return bytes((self.dpi[0],))
        return bytes(length)

    def set_rate(self, hertz):
        code = protocol.V2_RATE_TO_CODE[hertz]
        self.config[2] = code
        return hertz

    def set_dpi(self, stage, x, y, color, active):
        self._put_stage(stage, x, y, color)
        if active:
            self.dpi[0] = stage

    def set_lod(self, level):
        self.config[5] = level - 1

    def set_motion_sync(self, enabled):
        self.config[6] = int(enabled)

    def set_angle_snap(self, enabled):
        self.config[7] = int(enabled)

    def set_ripple(self, enabled):
        self.config[8] = int(enabled)

    def set_debounce(self, milliseconds):
        self.config[11] = milliseconds

    def set_sleep(self, seconds):
        self.config[9:11] = seconds.to_bytes(2, "little")

    def set_sensor_mode(self, code):
        self.sensor = code

    def set_lighting(self, mode, brightness, speed):
        self.light = bytes((mode, brightness, speed))

    def set_profile(self, index):
        self.config[0] = index - 1

    def set_button(self, index, action):
        self.buttons[index * 5:index * 5 + 5] = bytes(action) + b"\0"

    def reset(self):
        self.buttons = bytearray(30)


class _LaggingActiveTransport(_FakeV2Transport):
    """Firmware returns the old active-stage byte for two reads after a write."""

    def __init__(self) -> None:
        super().__init__()
        self._pending_active: int | None = None
        self._active_lag = 0

    def set_dpi(self, stage, x, y, color, active):
        super().set_dpi(stage, x, y, color, active)
        self._pending_active = stage if active else None
        self._active_lag = 2

    def read_dpi(self):
        raw = bytearray(super().read_dpi())
        if self._pending_active is not None and self._active_lag > 0:
            self._active_lag -= 1
            raw[0] = 0
            return bytes(raw)
        self._pending_active = None
        return bytes(raw)


class _FirstV2DPIWriteIgnored(_FakeV2Transport):
    """Ignore the first DPI write, as after a stage-change settle window."""

    def __init__(self) -> None:
        super().__init__()
        self.ignore = True

    def set_dpi(self, stage, x, y, color, active):
        if self.ignore:
            self.ignore = False
            return
        super().set_dpi(stage, x, y, color, active)


class V2ControllerTests(unittest.TestCase):
    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-test", 0x373B, 0x11DC,
            "MADLIONS NK mouse 8K NANO dongle", "0003", "0201",
            True, b"", "v2", True,
        )
        session = controller.V2Controller(info)
        session.transport = _FakeV2Transport()
        return session

    def test_angle_snap_does_not_enable_sensor_rotation(self):
        session = self._controller()
        session.open()
        self.assertTrue(session.set_straight_line(True))
        self.assertTrue(session.state.straight_line)
        self.assertIsNone(session.state.angle_enabled)

    def test_wired_high_rate_name_does_not_select_wireless_transport(self):
        for rate in ("4K", "8K"):
            info = DeviceInfo("/fake", 0x373B, 0x124D, f"Mouse {rate}", protocol="v2",
                              unique_id="WIRED-1")
            self.assertFalse(info.is_receiver)
            self.assertFalse(controller.V2Controller(info).transport.wireless)
            identity = identity_from_device(MouseState(wired=True), info)
            self.assertTrue(identity.has_strong)
            self.assertEqual(identity.link, "wired")

    def test_full_reads_settings(self) -> None:
        session = self._controller()
        state = session.open()
        self.assertTrue(session.transport.opened)
        self.assertFalse(state.telemetry_only)
        self.assertFalse(state.read_only)
        self.assertEqual(state.model_name, "ATK Dragonfly A9 Pro Max 2.0")
        self.assertEqual(state.sensor, "PAW3395Ultra")
        self.assertEqual(state.firmware, "1.03")
        self.assertEqual(state.dongle_firmware, "1.0.19")
        self.assertEqual(state.dpi, 1600)
        self.assertEqual(state.stage_count, 4)
        self.assertEqual(state.polling_rate, 1000)
        self.assertEqual(state.profile, 1)
        self.assertEqual(state.lod_code, 1)
        self.assertEqual(state.sleep_seconds, 120)
        self.assertEqual(len(state.buttons), 6)
        self.assertEqual(state.buttons[2].action_id, "middle")
        self.assertTrue(state.supports_button_remap)
        self.assertTrue(state.supports_lighting)
        self.assertFalse(state.supports_angle)
        self.assertFalse(state.supports_stage_count)
        self.assertGreaterEqual(state.battery, 0)

    def test_read_live_updates_battery_and_config(self) -> None:
        session = self._controller()
        session.read_full()
        session.transport.battery = {"percent": 55, "charging": False, "millivolts": None}
        session.transport.config[2] = protocol.V2_RATE_TO_CODE[8000]
        state = session.read_live()
        self.assertEqual(state.battery, 55)
        self.assertFalse(state.charging)
        self.assertEqual(state.polling_rate, 8000)

    def test_active_stage_dpi_retries_a_settling_write(self) -> None:
        session = self._controller()
        session.transport = _FirstV2DPIWriteIgnored()
        session.read_full()
        self.assertEqual(session.set_active_stage_dpi(2000, 2000), (2000, 2000))

    def test_active_stage_dpi_reads_the_current_hardware_stage(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.state.active_stage, 0)
        # The mouse now reports stage 2 as active while the cached state still
        # says stage 1.  The operation must target the fresh device index.
        session.transport.dpi[0] = 1
        self.assertEqual(session.set_active_stage_dpi(2000, 2000), (2000, 2000))
        self.assertEqual(session.state.active_stage, 1)
        self.assertEqual(session.state.dpi, 2000)
        self.assertEqual(session.state.stages[1], (2000, 2000))

    def test_polling_write(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_polling(8000), 8000)
        self.assertEqual(session.state.polling_rate, 8000)

    def test_button_reset_recovers_from_an_oserror(self) -> None:
        session = self._controller()
        session.read_full()

        class _FailingReset(_FakeV2Transport):
            fail = True

            def set_button(self, index, action):
                if self.fail and index == 2:
                    self.fail = False
                    raise OSError("simulated I/O error")
                super().set_button(index, action)

        failing = _FailingReset()
        session.transport = failing
        session.read_full()
        original = [button.action_id for button in session.state.buttons]
        with self.assertRaises(protocol.ProtocolError):
            session.reset_buttons()
        self.assertEqual(
            [button.action_id for button in session.state.buttons],
            original,
        )

    def test_debounce_rejects_values_that_do_not_fit_one_byte(self) -> None:
        session = self._controller()
        session.read_full()
        with self.assertRaises(ValueError):
            session.transport.set_debounce(256)

    def test_dpi_write_and_active_stage(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_stage_dpi(1, 3200, 3200), (3200, 3200))
        self.assertEqual(session.set_active_stage(1), 1)
        self.assertEqual(session.state.active_stage, 1)
        self.assertEqual(session.state.dpi, 3200)

    def test_active_stage_waits_for_the_firmware_to_apply(self) -> None:
        session = self._controller()
        session.transport = _LaggingActiveTransport()
        session.read_full()
        self.assertEqual(session.set_active_stage(1), 1)
        self.assertEqual(session.state.active_stage, 1)

    def test_button_remap_and_reset(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_button_action(2, "back"), "Back")
        self.assertEqual(session.state.buttons[2].action_id, "back")
        session.reset_buttons()
        self.assertEqual(session.state.buttons[2].action_id, "middle")

    def test_v2_removing_the_only_left_click_needs_force(self) -> None:
        session = self._controller()
        session.read_full()
        with self.assertRaises(controller.LeftClickLockout):
            session.set_button_action(0, "disabled")
        self.assertEqual(session.state.buttons[0].action_id, "left")
        self.assertEqual(session.set_button_action(0, "disabled", force=True), "Disabled")

    def test_lighting_and_profile(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_led_mode(1, 2, 1)[0], 1)
        self.assertEqual(session.set_led_mode(0, 0, 0)[0], 0)
        self.assertEqual(session.set_led_mode(0, 2, 1)[0], 0)
        self.assertEqual(session.set_profile(3), 3)
        self.assertEqual(session.state.profile, 3)

    def test_v2_capability_gates(self) -> None:
        session = self._controller()
        session.transport.identity = (2, 22)
        session.open()
        with self.assertRaises(protocol.ProtocolError):
            session.set_sensor_mode(2)

        session = self._controller()
        session.transport.identity = (2, 34)
        session.open()
        with self.assertRaises(protocol.ProtocolError):
            session.set_sensor_mode(1)
        with self.assertRaises(protocol.ProtocolError):
            session.set_led_mode(1, 1, 1)

    def test_v2_identity_loss_keeps_known_model(self) -> None:
        session = self._controller()
        session.transport.identity = (2, 22)
        session.open()
        self.assertEqual(session.state.support, "verified")

        def fail_identity():
            raise protocol.ProtocolError("identity unavailable")

        session.transport.read_identity = fail_identity
        with self.assertRaises(protocol.ProtocolError):
            session.read_full()
        self.assertIsNotNone(session.model)
        self.assertEqual(session.model.name, "VXE R1 SE+ (HyperCore 26K)")

    def test_v2_read_live_updates_receiver_online(self) -> None:
        session = self._controller()
        session.open()
        session.transport.read_online = lambda: False
        self.assertFalse(session.read_live().receiver_online)

    def test_v2_permission_denied_is_not_swallowed(self) -> None:
        session = self._controller()
        session.open()
        def denied():
            raise PermissionDenied("denied")

        session.transport.read_battery = denied
        with self.assertRaises(PermissionDenied):
            session.read_live()

    def test_v2_lighting_mismatch_is_rejected(self) -> None:
        session = self._controller()
        session.open()
        session.transport.light = bytes((2, 85, 15))
        session.transport.set_lighting = lambda *_args: None
        with self.assertRaises(protocol.ProtocolError):
            session.set_led_mode(1, 2, 1)

    def test_online_status_reports_failure(self) -> None:
        session = self._controller()
        session.transport.read_online = lambda: False
        self.assertFalse(session.online_status())
        session.transport.read_online = lambda: True
        self.assertTrue(session.online_status())

    def test_wired_link_has_no_dongle_firmware(self) -> None:
        info = DeviceInfo(
            "/dev/hidraw-cable", 0x373B, 0x1264,
            "ATK ATK A9 PRO MAX 2.0 NK", "0301", "0100",
            True, b"", "v2", True,
        )
        session = controller.V2Controller(info)
        transport = _FakeV2Transport()

        def unexpected():
            raise AssertionError("command 0x88 must not run on a wired link")

        transport.read_dongle_version = unexpected
        session.transport = transport
        state = session.read_full()
        self.assertEqual(state.dongle_firmware, "")

    def test_unknown_v2_is_read_only(self) -> None:
        session = self._controller()
        session.transport.identity = (9, 9)
        state = session.read_full()
        self.assertTrue(state.read_only)
        self.assertTrue(state.telemetry_only)
        self.assertFalse(state.dpi_writable)
        self.assertFalse(state.supports_button_remap)

    def test_recognized_v2_catalog_entry_is_read_only(self) -> None:
        session = self._controller()
        session.transport.identity = (2, 19)
        state = session.read_full()
        self.assertEqual(state.model_name, "VXE R2 SE NK")
        self.assertEqual(state.sensor, "PAW3315")
        self.assertEqual(state.support, devices.SUPPORT_RECOGNISED)
        self.assertTrue(state.read_only)
        self.assertTrue(state.experimental)
        self.assertFalse(state.telemetry_only)
        self.assertFalse(state.dpi_writable)
        self.assertFalse(state.supports_button_remap)

    def test_missing_identity_does_not_fall_back_to_usb_id(self) -> None:
        session = self._controller()

        def no_identity():
            raise protocol.ProtocolError("identity unavailable")

        session.transport.read_identity = no_identity
        state = session.read_full()
        self.assertTrue(state.read_only)
        self.assertTrue(state.telemetry_only)

    def test_factory_picks_v2(self) -> None:
        info = DeviceInfo("/dev/hidraw-test", 0x373B, 0x11DC, "NK dongle")
        info.protocol = "v2"
        self.assertIsInstance(controller.controller_for(info), controller.V2Controller)
        info.protocol = "v1"
        self.assertIsInstance(controller.controller_for(info), controller.Controller)


class _R1NKTransport(_FakeV2Transport):
    """VXE R1 NK: eight DPI slots, unused ones at 0, buttons as class 0."""

    def __init__(self) -> None:
        super().__init__()
        self.identity = (2, 8)
        self.dpi = bytearray(66)
        self.dpi[0] = 2
        self.dpi[1] = 8
        for index, dpi in enumerate((400, 800, 1600, 3200)):
            self._put_stage(index, dpi, dpi, "#ffffff")
        self.buttons = bytearray(30)
        self.light = b"\x00\x00\x00"

    def set_button(self, index, action):
        # The firmware stores a slot's own default as class 0.
        default = controller.V2_BUTTON_ACTIONS[controller.DEFAULT_BUTTON_ACTIONS[index]]
        record = bytes(5) if tuple(action) == default else bytes(action) + b"\0"
        self.buttons[index * 5:index * 5 + 5] = record


class R1NKControllerTests(unittest.TestCase):
    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-nk", 0x373B, 0x1216,
            "ATK NK mouse NANO dongle", "0800", "0100",
            True, b"", "v2", True,
        )
        session = controller.V2Controller(info)
        session.transport = _R1NKTransport()
        return session

    def test_unused_dpi_slots_are_trimmed(self) -> None:
        state = self._controller().read_full()
        self.assertEqual(state.model_name, "VXE R1 NK")
        self.assertEqual(state.sensor, "PAW3395SE")
        self.assertFalse(state.read_only)
        self.assertEqual(state.stage_count, 4)
        self.assertEqual(
            state.stages, [(400, 400), (800, 800), (1600, 1600), (3200, 3200)]
        )
        self.assertEqual(state.active_stage, 2)
        self.assertEqual(state.dpi, 1600)

    def test_factory_default_buttons_are_named(self) -> None:
        state = self._controller().read_full()
        self.assertEqual(
            [button.action_id for button in state.buttons],
            ["left", "right", "middle", "back", "forward", "dpi_cycle"],
        )
        self.assertTrue(all(button.readable for button in state.buttons))

    def test_writing_a_slot_default_verifies(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_button_action(2, "middle"), "Middle click")
        self.assertEqual(session.state.buttons[2].action_id, "middle")

    def test_remap_to_a_different_action_verifies(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_button_action(3, "dpi_up"), "DPI up")
        self.assertEqual(session.state.buttons[3].action_id, "dpi_up")
        self.assertEqual(session.state.buttons[2].action_id, "middle")

    def test_unsupported_controls_are_reported_off(self) -> None:
        state = self._controller().read_full()
        self.assertFalse(state.supports_angle)
        self.assertFalse(state.supports_lighting)
        self.assertFalse(state.supports_stage_colors)
        self.assertFalse(state.supports_performance_mode)
        self.assertTrue(state.supports_button_remap)


class _R1SNKTransport(_R1NKTransport):
    """VXE R1 S NK uses the same 0xFF05 settings layout as the R1 NK."""

    def __init__(self) -> None:
        super().__init__()
        self.identity = (2, 9)


class R1SNKControllerTests(unittest.TestCase):
    def _controller(self, product_id: int = 0x1216,
                    product_name: str = "ATK NK mouse NANO dongle"):
        info = DeviceInfo(
            "/dev/hidraw-r1snk", 0x373B, product_id,
            product_name, "0800", "0100",
            True, b"", "v2", True,
        )
        session = controller.V2Controller(info)
        session.transport = _R1SNKTransport()
        return session

    def test_verified_identity_and_supported_features(self) -> None:
        session = self._controller()
        state = session.read_full()
        self.assertEqual(state.model_name, "VXE R1 S NK")
        self.assertEqual(state.sensor, "PAW3311")
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertFalse(state.read_only)
        self.assertEqual(state.stage_count, 4)
        self.assertTrue(state.supports_button_remap)
        self.assertFalse(state.supports_lighting)
        self.assertFalse(state.supports_angle)
        self.assertFalse(state.supports_stage_colors)
        self.assertFalse(state.supports_performance_mode)
        self.assertEqual(session.caps.debounce_options, [1, 2, 4, 8, 15, 20])

    def test_writes_read_back_on_receiver_and_cable(self) -> None:
        for product_id, product_name in (
            (0x1216, "ATK NK mouse NANO dongle"),
            (0x124D, "ATK VXE R1 S NK"),
        ):
            with self.subTest(product_id=product_id):
                session = self._controller(product_id, product_name)
                session.read_full()
                self.assertEqual(session.set_polling(500), 500)
                self.assertEqual(session.state.polling_rate, 500)
                self.assertEqual(
                    session.set_button_action(2, "middle"), "Middle click"
                )
                self.assertEqual(session.state.buttons[2].action_id, "middle")

    def test_fixed_reply_gate_requires_reviewed_usb_ids(self) -> None:
        for product_id, product_name in (
            (0x1216, "ATK NK mouse NANO dongle"),
            (0x124D, "ATK VXE R1 S NK"),
        ):
            with self.subTest(product_id=product_id):
                session = self._controller(product_id, product_name)
                session.transport.fixed_reply_seen = True
                session.read_full()
                self.assertIsNotNone(session.model)

        session = self._controller(0x124C, "ATK NK mouse NANO dongle")
        session.transport.fixed_reply_seen = True
        state = session.read_full()
        self.assertIsNone(session.model)
        self.assertEqual(state.support, devices.SUPPORT_RECOGNISED)
        self.assertTrue(state.read_only)


class _A9Plus3Transport(_FakeV2Transport):
    """ATK A9 Plus 3.0: 0xFF05, no lighting/angle/performance, class-0 buttons."""

    def __init__(self) -> None:
        super().__init__()
        self.identity = (2, 34)
        self.config[2] = protocol.V2_RATE_TO_CODE[1000]
        self.config[5] = 5
        self.config[6] = 1
        self.config[8] = 0
        self.config[9:11] = (30).to_bytes(2, "little")
        self.config[11] = 8
        self.dpi = bytearray(66)
        self.dpi[0] = 1
        self.dpi[1] = 8
        for index, dpi in enumerate((400, 800, 1600, 3200)):
            self._put_stage(index, dpi, dpi, "#ffffff")
        self.buttons = bytearray(30)
        self.light = b"\x00\x00\x00"


class A9Plus3ControllerTests(unittest.TestCase):
    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-a9plus3", 0x373B, 0x1216,
            "ATK NK mouse NANO dongle", "0800", "0100",
            True, b"", "v2", True,
        )
        session = controller.V2Controller(info)
        session.transport = _A9Plus3Transport()
        return session

    def test_partial_support_from_the_report(self) -> None:
        state = self._controller().read_full()
        self.assertEqual(state.model_name, "ATK A9 Plus 3.0")
        self.assertEqual(state.sensor, "PAW3950Ultra")
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertFalse(state.read_only)
        self.assertFalse(state.telemetry_only)
        self.assertTrue(state.dpi_writable)
        self.assertTrue(state.supports_button_remap)
        self.assertFalse(state.supports_lighting)
        self.assertFalse(state.supports_stage_colors)
        self.assertFalse(state.supports_performance_mode)
        self.assertEqual(state.lod_code, 6)
        self.assertTrue(state.motion_sync)
        self.assertEqual(state.debounce_ms, 8)
        self.assertEqual(state.sleep_seconds, 30)
        self.assertEqual(
            [button.action_id for button in state.buttons],
            ["left", "right", "middle", "back", "forward", "dpi_cycle"],
        )

    def test_polling_and_button_writes_are_verified(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_polling(500), 500)
        self.assertEqual(session.set_button_action(2, "back"), "Back")
        self.assertEqual(session.state.buttons[2].action_id, "back")

    def test_dpi_writes_use_the_identified_sensor(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_stage_dpi(1, 1600, 1600), (1600, 1600))
        self.assertEqual(session.set_active_stage(1), 1)
        with self.assertRaises(protocol.ProtocolError):
            session.set_stage_color(0, "#112233")
        with self.assertRaises(protocol.ProtocolError):
            session.set_debounce(0)


class _R1SEHyperCoreTransport(_FakeV2Transport):
    """VXE R1 SE+ HyperCore 26K: 0xFF05, 1K link, class-0 buttons."""

    def __init__(self) -> None:
        super().__init__()
        self.identity = (2, 22)
        self.config[2] = protocol.V2_RATE_TO_CODE[1000]
        self.config[5] = 0
        self.config[6] = 1
        self.config[8] = 0
        self.config[9:11] = (30).to_bytes(2, "little")
        self.config[11] = 4
        self.dpi = bytearray(66)
        self.dpi[0] = 3
        self.dpi[1] = 8
        for index, dpi in enumerate((400, 800, 1600, 2400)):
            self._put_stage(index, dpi, dpi, "#ffffff")
        self.buttons = bytearray(30)
        self.light = b"\x00\x00\x00"
        self.sensor = 4

    def read_version(self):
        return "1.0.20"

    def read_dongle_version(self):
        return "1.0.20"


class R1SEHyperCoreTests(unittest.TestCase):
    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-r1se-hypercore", 0x373B, 0x133F,
            "MADLIONS Wireless mouse -1k dongle", "0800", "0100",
            True, b"", "v2", True,
        )
        session = controller.V2Controller(info)
        session.transport = _R1SEHyperCoreTransport()
        return session

    def test_hypercore_identity_and_dpi_are_writable(self) -> None:
        session = self._controller()
        state = session.read_full()
        self.assertEqual(state.model_name, "VXE R1 SE+ (HyperCore 26K)")
        self.assertEqual(state.sensor, "CORE26K")
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertFalse(state.read_only)
        self.assertTrue(state.dpi_writable)
        self.assertEqual(state.stage_count, 4)
        self.assertEqual(
            state.stages,
            [(400, 400), (800, 800), (1600, 1600), (2400, 2400)],
        )
        self.assertEqual(state.active_stage, 3)
        self.assertEqual(state.dpi, 2400)
        self.assertEqual(state.polling_rate, 1000)
        self.assertTrue(state.supports_button_remap)
        self.assertTrue(state.supports_performance_mode)
        self.assertFalse(state.supports_angle)
        self.assertFalse(state.supports_lighting)
        self.assertFalse(state.supports_stage_colors)
        self.assertEqual(
            [button.action_id for button in state.buttons],
            ["left", "right", "middle", "back", "forward", "dpi_cycle"],
        )
        self.assertEqual(session.caps.link_ceiling, 1000)

    def test_writes_are_verified(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_stage_dpi(0, 800, 800), (800, 800))
        self.assertEqual(session.set_polling(500), 500)
        self.assertEqual(session.set_sensor_mode(1), 1)
        self.assertEqual(session.set_button_action(2, "back"), "Back")
        self.assertEqual(session.set_debounce(8), 8)
        with self.assertRaises(protocol.ProtocolError):
            session.set_debounce(0)


class _A9UltimateIdentity(FakeTransport):
    def read_identity(self):
        return 1, 3


class A9UltimateTests(unittest.TestCase):
    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-ultimate", 0x373B, 0x11B6,
            "Compx ATK A9 Ultimate", "0303", "0303",
            True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = _A9UltimateIdentity()
        return session

    def test_identity_enables_settings(self) -> None:
        state = self._controller().read_full()
        self.assertEqual(state.model_name, "ATK A9 Ultimate")
        self.assertEqual((state.cid, state.mid), (1, 3))
        self.assertEqual(state.sensor, "PAW3950Ultra")
        self.assertFalse(state.read_only)
        self.assertTrue(state.supports_button_remap)
        self.assertTrue(state.supports_lighting)

    def test_stage_records_decode_with_the_ultra_encoding(self) -> None:
        # The report's raw stages were 0x27/0x4f/0x9f/0x3f-0x44: 400-3200 DPI
        # under the ultra encoding, not the 2000-16000 the step-50 table gives.
        transport = _A9UltimateIdentity()
        for index, dpi in enumerate((400, 800, 1600, 3200)):
            put(transport.mem, 0x000C + index * 4,
                protocol.pack_dpi_stage(dpi, dpi, "ultra"))
        session = self._controller()
        session.transport = transport
        state = session.read_full()
        self.assertEqual(state.stages, [(400, 400), (800, 800), (1600, 1600), (3200, 3200)])
        self.assertEqual(state.dpi, 1600)

    def test_add_stage_does_not_create_a_phantom_stage_colour(self) -> None:
        session = self._controller()
        session.read_full()
        session.caps.stage_colors = False
        before = list(session.state.stage_colors)
        self.assertEqual(session.add_stage(), 5)
        self.assertEqual(session.state.stage_colors, before)

    def test_cable_keeps_its_reported_polling_rate(self) -> None:
        session = self._controller()
        state = session.read_full()
        self.assertEqual(state.polling_rate, 8000)
        self.assertEqual(session.caps.link_ceiling, 8000)
        self.assertIn(4000, session.caps.polling_rates)
        self.assertEqual(session.set_polling(4000), 4000)


class _A9UltraMax2Transport(FakeTransport):
    def __init__(self) -> None:
        super().__init__()
        put(self.mem, 0x0000, bytes.fromhex("01 54 04 51 01 54 00 55 00 55"))
        for index, record in enumerate((
            "27 27 00 07", "4f 4f 00 b7", "9f 9f 00 17", "3f 3f 44 93",
        )):
            put(self.mem, 0x000C + index * 4, bytes.fromhex(record))
        put(self.mem, 0x000A, bytes.fromhex("06 4f"))
        put(self.mem, 0x00A9, bytes.fromhex("08 4d 01 54 06 4f 00 55 00 55"))
        put(self.mem, 0x00B5, bytes.fromhex("00 55 06 4f 00 55"))

    def read_identity(self):
        return 1, 37

    def read_firmware(self, attempts=1):
        return "3.03"


class A9UltraMax2Tests(unittest.TestCase):
    def test_receiver_report_decodes_with_the_ultra_sensor(self) -> None:
        info = DeviceInfo(
            "/dev/hidraw-a9-ultra-max", 0x373B, 0x11FE,
            "Compx Wireless mouse 8k NANO dongle-L", "0301", "0301",
            True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = _A9UltraMax2Transport()
        state = session.read_full()
        self.assertEqual(state.model_name, "ATK A9 Ultra Max 2.0 Tri-Mode")
        self.assertEqual(state.sensor, "PAW3950Ultra")
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertEqual(state.stages, [(400, 400), (800, 800), (1600, 1600), (3200, 3200)])
        self.assertEqual(state.dpi, 800)
        self.assertEqual(state.polling_rate, 1000)
        self.assertEqual(state.lod_code, 6)
        self.assertEqual(state.debounce_ms, 8)
        self.assertEqual(session.caps.link_ceiling, 8000)
        self.assertFalse(session.caps.dpi_lighting)
        self.assertFalse(session.caps.stage_colors)
        self.assertFalse(state.supports_lighting)
        self.assertFalse(state.supports_stage_colors)
        with self.assertRaises(protocol.ProtocolError):
            session.set_debounce(0)
        with self.assertRaises(protocol.ProtocolError):
            session.set_led_mode(1, 1, 1)
        self.assertEqual(session.transport.writes, [])


class _A9NBUltraTransport(FakeTransport):
    def __init__(self) -> None:
        super().__init__()
        put(self.mem, 0x0000, pack_pair(0x01) + pack_pair(4) + pack_pair(2))
        for index, dpi in enumerate((400, 800, 1600, 3200)):
            put(self.mem, 0x000C + index * 4,
                protocol.pack_dpi_stage(dpi, dpi, "ultra"))
        # The report has no performance mode; clear the shared sensor-mode row.
        put(self.mem, 0x00B5, b"\x00" * 6)

    def read_identity(self):
        return 2, 115

    def read_firmware(self, attempts=1):
        return "2.10"


class A9NBUltraTests(unittest.TestCase):
    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-a9nb", 0x373B, 0x11F4,
            "Compx Wireless mouse-8K TOWER dongle", "0210", "0210",
            True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = _A9NBUltraTransport()
        return session

    def test_ultra_identity_decodes_dpi_and_enables_settings(self) -> None:
        session = self._controller()
        state = session.read_full()
        self.assertEqual(state.model_name, "ATK A9 NB Ultra")
        self.assertEqual(state.sensor, "PAW3950Ultra")
        self.assertEqual(state.support, devices.SUPPORT_EXPERIMENTAL)
        self.assertFalse(state.read_only)
        self.assertTrue(state.dpi_writable)
        self.assertEqual(state.stages, [(400, 400), (800, 800), (1600, 1600), (3200, 3200)])
        self.assertEqual(state.dpi, 1600)
        self.assertEqual(state.polling_rate, 1000)
        self.assertTrue(state.supports_button_remap)
        self.assertTrue(state.supports_angle)
        self.assertTrue(state.supports_lighting)
        self.assertTrue(state.supports_stage_colors)
        self.assertFalse(state.supports_performance_mode)
        self.assertEqual(session.caps.link_ceiling, 8000)

    def test_reversible_writes_use_the_ultra_codec(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_stage_dpi(1, 800, 800), (800, 800))
        self.assertEqual(session.set_polling(4000), 4000)
        self.assertEqual(session.set_stage_color(0, "#112233"), "#112233")
        self.assertEqual(session.set_button_action(2, "back"), "Back")


class DpiWriteGateTests(unittest.TestCase):
    """An unidentified sensor means an unverified DPI codec."""

    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-gate", 0x373B, 0x11B6,
            "Compx ATK A9 Ultimate", "0303", "0303",
            True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = _A9UltimateIdentity()
        session.read_full()
        # Pretend the sensor is still unknown, as it was when the model shipped.
        session.model = devices.Model(1, 3, "ATK A9 Ultimate", "ATK", "Unknown sensor", 8000)
        session.read_only = False
        return session

    def test_dpi_writes_are_refused(self) -> None:
        session = self._controller()
        with self.assertRaises(protocol.ProtocolError):
            session.set_stage_dpi(0, 1600, 1600)
        with self.assertRaises(protocol.ProtocolError):
            session.set_stage_color(0, "#112233")
        with self.assertRaises(protocol.ProtocolError):
            session.add_stage()

    def test_other_writes_still_work(self) -> None:
        session = self._controller()
        self.assertEqual(session.set_polling(1000), 1000)
        self.assertEqual(session.set_debounce(4), 4)

    def test_an_identified_sensor_writes_dpi(self) -> None:
        session = self._controller()
        session.model = devices.MODEL_BY_CIDMID[(1, 3)]
        self.assertEqual(session.set_stage_dpi(0, 1600, 1600), (1600, 1600))


class _R1SEPlusIdentity(FakeTransport):
    def __init__(self, mid: int = 31) -> None:
        super().__init__()
        self.mid = mid

    def read_identity(self):
        return 2, self.mid


class R1SEPlusTests(unittest.TestCase):
    def _controller(self, mid: int = 31):
        info = DeviceInfo(
            "/dev/hidraw-seplus", 0x373B, 0x1085,
            "CX Wireless mouse -1k dongle", "0110", "0315",
            True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = _R1SEPlusIdentity(mid)
        return session

    def test_identity_is_writable(self) -> None:
        state = self._controller().read_full()
        self.assertEqual(state.model_name, "VXE R1 SE+")
        self.assertEqual((state.cid, state.mid), (2, 31))
        self.assertEqual(state.sensor, "PAW3395SE")
        self.assertFalse(state.read_only)
        self.assertFalse(state.experimental)
        self.assertTrue(state.supports_button_remap)
        self.assertTrue(state.supports_angle)
        self.assertTrue(state.supports_lighting)

    def test_second_identity_is_writable(self) -> None:
        state = self._controller(mid=32).read_full()
        self.assertEqual(state.model_name, "VXE R1 SE+")
        self.assertEqual((state.cid, state.mid), (2, 32))
        self.assertEqual(state.sensor, "PAW3395SE")
        self.assertFalse(state.read_only)
        self.assertTrue(state.supports_button_remap)

    def test_polling_is_capped_by_the_one_kilohertz_receiver(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.caps.link_ceiling, 1000)
        self.assertEqual(session.set_polling(500), 500)
        with self.assertRaises(protocol.ProtocolError):
            session.set_polling(4000)

    def test_dpi_write_uses_the_paw3395se_table(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_stage_dpi(0, 1600, 1600), (1600, 1600))
        with self.assertRaises(protocol.ProtocolError):
            session.set_stage_dpi(0, 20000, 20000)


class _F1V3Transport(FakeTransport):
    def read_identity(self):
        return 1, 62

    def read_firmware(self, attempts=1):
        return "1.21"


class F1V3ControllerTests(unittest.TestCase):
    def _controller(self):
        info = DeviceInfo(
            "/dev/hidraw-f1v3", 0x373B, 0x1278,
            "Compx Wireless mouse 8k dongle-L", "0501", "0121",
            True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = _F1V3Transport()
        return session

    def test_identity_enables_dpi(self) -> None:
        session = self._controller()
        state = session.read_full()
        self.assertEqual(state.model_name, "ATK F1 V3 Ultimate+")
        self.assertEqual(state.sensor, "PAW3955")
        self.assertEqual(state.support, devices.SUPPORT_EXPERIMENTAL)
        self.assertFalse(state.read_only)
        self.assertTrue(state.dpi_writable)
        self.assertTrue(state.supports_button_remap)
        self.assertTrue(state.supports_angle)
        self.assertTrue(state.supports_lighting)
        self.assertTrue(state.supports_performance_mode)
        self.assertTrue(session.caps.stage_colors)
        self.assertEqual(state.stages, [(400, 400), (800, 800), (1600, 1600), (3200, 3200)])
        self.assertEqual(session.caps.link_ceiling, 8000)
        self.assertIn(8000, session.caps.polling_rates)

    def test_non_dpi_writes_are_available(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_polling(4000), 4000)
        self.assertEqual(session.set_lift_off_code(2), 2)
        self.assertEqual(session.set_debounce(4), 4)
        self.assertEqual(session.set_led_mode(1, 1, 1)[0], 1)
        self.assertEqual(session.set_button_action(2, "back"), "Back")
        self.assertEqual(session.set_angle(5, True), (5, True))

    def test_dpi_and_stage_colour_writes_are_verified(self) -> None:
        session = self._controller()
        session.read_full()
        self.assertEqual(session.set_stage_dpi(0, 800, 800), (800, 800))
        self.assertEqual(session.set_stage_color(0, "#112233"), "#112233")
        self.assertEqual(session.set_active_stage(1), 1)


class VxeR1ProV1Tests(unittest.TestCase):
    def _controller(self):
        class Transport(FakeTransport):
            def read_identity(self):
                return 2, 8

            def read_firmware(self, attempts=1):
                return "1.0.20"

        transport = Transport()
        put(transport.mem, 0x0000, pack_pair(0x20) + pack_pair(4) + pack_pair(2) + b"\0" * 4)
        info = DeviceInfo(
            "/dev/hidraw-r1pro", 0x3554, 0xF505, "VGN/VXE 4K Dongle",
            "0501", "0109", True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = transport
        return session

    def test_verified_identity_and_four_kilohertz_ceiling(self) -> None:
        session = self._controller()
        state = session.read_full()
        self.assertEqual(state.model_name, "VXE R1 Pro")
        self.assertEqual(state.sensor, "PAW3395")
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertEqual(session.caps.link_ceiling, 4000)
        self.assertEqual(session.caps.polling_rates, [125, 250, 500, 1000, 2000, 4000])
        self.assertTrue(state.dpi_writable)
        self.assertTrue(state.supports_button_remap)
        self.assertEqual(session.set_polling(4000), 4000)


class VxeR1NkV1Tests(unittest.TestCase):
    def _controller(self):
        class Transport(FakeTransport):
            def read_identity(self):
                return 2, 67

            def read_firmware(self, attempts=1):
                return "1.27"

        transport = Transport()
        put(transport.mem, 0x0000, pack_pair(0x01) + pack_pair(4) + pack_pair(1) + b"\0" * 4)
        for index, dpi in enumerate((250, 950, 3100, 4750)):
            put(transport.mem, 0x000C + index * 4,
                protocol.pack_dpi_stage(dpi, dpi, "step50"))
        info = DeviceInfo(
            "/dev/hidraw-r1nk", 0x373B, 0x10C9, "ATK NearLink Dongle",
            "0119", "0100", True, b"", "v1", True,
        )
        session = controller.Controller(info)
        session.transport = transport
        return session

    def test_verified_nearlink_identity_and_one_kilohertz_ceiling(self) -> None:
        session = self._controller()
        state = session.read_full()
        self.assertEqual(state.model_name, "VXE R1 NK")
        self.assertEqual(state.sensor, "PAW3395SE")
        self.assertEqual(state.support, devices.SUPPORT_VERIFIED)
        self.assertEqual(state.stages, [(250, 250), (950, 950), (3100, 3100), (4750, 4750)])
        self.assertEqual(session.caps.link_ceiling, 1000)
        self.assertEqual(len(state.buttons), 6)
        self.assertFalse(state.supports_angle)
        self.assertTrue(state.supports_lighting)
        self.assertTrue(state.supports_stage_colors)
        self.assertEqual(session.set_polling(500), 500)


if __name__ == "__main__":
    unittest.main()


class ReadOnlyWriteGuardTests(unittest.TestCase):
    def test_every_v1_write_method_rejects_a_read_only_model(self) -> None:
        ctl = controller.Controller(
            DeviceInfo("/dev/hidraw-ro", 0x373B, 0x1040, "MAD 8K", "0215")
        )
        ctl.read_only = True
        for name in controller._WRITE_METHODS:
            with self.subTest(method=name):
                with self.assertRaises(protocol.ProtocolError):
                    getattr(ctl, name)()

    def test_v2_active_stage_write_rejects_a_read_only_model(self) -> None:
        session = V2ControllerTests()._controller()
        session.read_full()
        session.read_only = True
        with self.assertRaises(protocol.ProtocolError):
            session.set_active_stage_dpi(1600, 1600)
