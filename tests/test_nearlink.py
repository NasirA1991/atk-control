"""Offline protocol replays for issues #31, #32 and #33."""

import unittest
from unittest.mock import Mock, patch

from test_controller import FakeTransport, _A9Plus3Transport, _R1NKTransport

from atk_control import controller, diagnostics, protocol
from atk_control.protocol import DeviceInfo, ProtocolError
from atk_control.state import read_only_reason


def reply(command, data, *, target=0, status=0, header2=0x3B, trailer=0x3C):
    # Synthetic data in the shared 63-byte body. Tests that cover the #31
    # report override the undisclosed header2/trailer bytes explicitly.
    header = bytes((8, 0x72, status, header2, target, command, len(data)))
    return (header + data).ljust(63, b"\0") + bytes((trailer,))


def bitmouse(pid=0x1216):
    info = DeviceInfo("/fake", 0x373B, pid, "NearLink", protocol="v2")
    ctl = controller.V2Controller(info)
    ctl.transport.drain = Mock()
    ctl.transport._write_report = Mock()
    return ctl


class NearLinkTests(unittest.TestCase):
    def test_target_zero_short_identity_cannot_select_a_codec(self):
        transport = bitmouse().transport
        transport._read_report = Mock(return_value=reply(0x4a, bytes.fromhex("00 02 08")))
        with self.assertRaises(ProtocolError):
            transport.read_identity()

    def test_issue31_reported_target_zero_identity_is_accepted(self):
        # Issue #31, 0.10.1: status 0x00, target 0 (expected 1), declared
        # length 6 and 57 available payload bytes. The report does not
        # disclose header byte 2 or the final body byte. These are synthetic
        # filler values, not hardware observations; they prove that neither
        # the old 3b 00 header pair nor the 3c trailer is required.
        identities = ((2, 8), (2, 34))
        for header2, trailer in ((0x00, 0x00), (0x5A, 0xA5), (0xFF, 0x3C)):
            for identity in identities:
                raw = reply(
                    0x4A, bytes((0, *identity, 0, 0, 0)),
                    target=0, header2=header2, trailer=trailer,
                )
                header = raw[1:]
                self.assertEqual(len(header) - 6, 57)
                self.assertEqual(
                    (header[1], header[3], header[4], header[5]),
                    (0, 0, 0x4A, 6),
                )
                transport = bitmouse().transport
                transport._read_report = Mock(return_value=raw)
                self.assertEqual(transport.read_identity(), identity)
                self.assertTrue(transport.fixed_reply_seen)

    def test_issue31_target_zero_battery_is_readable_without_identity(self):
        # The report did not capture battery replies. Both battery commands
        # are mouse-targeted, so the same 1216 target-zero compatibility must
        # apply even when identification has not run. The 82% example payload
        # comes from the documented R1 NK notes, not from the new report.
        transport = bitmouse().transport

        def read(timeout):
            frame = transport._write_report.call_args.args[0]
            command = frame[6]
            self.assertEqual(frame[5], 1)
            if command == 0x07:
                return reply(
                    0x07, bytes.fromhex("52 c6 0f"), target=0, header2=0x5A,
                    trailer=0x00,
                )
            if command == 0x0F:
                return reply(
                    0x0F, b"\x00", target=0, header2=0x5A, trailer=0x00,
                )
            raise AssertionError(f"unexpected battery command {command:#x}")

        transport._read_report = read
        self.assertEqual(
            transport.read_battery(),
            {"percent": 82, "charging": False, "millivolts": 4038},
        )
        self.assertTrue(transport.fixed_reply_seen)

    def test_issue31_battery_survives_unresolved_identity(self):
        # Synthetic continuation of the 0.10.1 report: target-zero framing is
        # accepted, but the six-byte identity payload still fails its own
        # validation. Battery must remain independent of a recognized model.
        ctl = bitmouse()
        transport = ctl.transport

        def read(timeout):
            frame = transport._write_report.call_args.args[0]
            command = frame[6]
            replies = {
                0x4a: bytes.fromhex("01 02 08 00 00 00"),
                0x1c: bytes((1, 0, 12)),
                0x88: bytes((1, 0, 20)),
                0x81: b"\x01",
                0x07: bytes.fromhex("52 c6 0f"),
                0x0f: b"\x00",
            }
            return reply(
                command, replies[command], target=0, header2=0x5A,
                trailer=0x00,
            )

        transport._read_report = read
        state = ctl.read_full()
        self.assertIsNone(ctl.model)
        self.assertIsNone(state.cid)
        self.assertIn("operation", state.identity_issue)
        self.assertEqual(state.battery, 82)
        self.assertFalse(state.can_write("polling"))

    def test_full_handshake_and_register_reads(self):
        for pid, sample in ((0x1216, _R1NKTransport()), (0x1216, _A9Plus3Transport()),
                            (0x124C, _R1NKTransport()), (0x1337, _A9Plus3Transport())):
            with self.subTest(pid=pid, identity=sample.identity):
                ctl = bitmouse(pid)
                transport = ctl.transport
                memory = bytearray(112)
                memory[1:67] = sample.dpi
                memory[82:112] = sample.buttons
                rows = {
                    0x4a: bytes((0, *sample.identity, 0, 0, 0)),
                    0x1c: bytes((1, 0, 12)), 0x88: bytes((1, 0, 20)),
                    0x81: b"\x01", 0x09: bytes(sample.config),
                    0x07: bytes.fromhex("52 c6 0f"), 0x0f: b"\0",
                }

                def read(timeout):
                    frame = transport._write_report.call_args.args[0]
                    cmd = frame[6]
                    self.assertEqual(frame[5], int(pid == 0x1216 and cmd not in (0x81, 0x88)))
                    if cmd == 0x17:
                        address = int.from_bytes(frame[8:10], "little")
                        return reply(cmd, frame[8:11] + memory[address:address + frame[10]])
                    return reply(cmd, rows[cmd])

                transport._read_report = read
                state = ctl.read_full()
                self.assertEqual((state.cid, state.mid), sample.identity)
                self.assertEqual(state.battery, 82)
                self.assertEqual(state.fixed_reply_seen, pid == 0x1216)
                self.assertTrue(state.can_write("polling"))
                self.assertTrue(state.can_write("dpi"))
                self.assertFalse(state.can_write("angle"))

    def test_target_zero_receiver_family_full_reads_cover_r1_and_a9_plus(self):
        for sample in (_R1NKTransport(), _A9Plus3Transport()):
            with self.subTest(identity=sample.identity):
                ctl = bitmouse()
                transport = ctl.transport
                memory = bytearray(112)
                memory[1:67] = sample.dpi
                memory[82:112] = sample.buttons
                rows = {
                    0x4a: bytes((0, *sample.identity, 0, 0, 0)),
                    0x1c: bytes((1, 0, 12)),
                    0x88: bytes((1, 0, 20)),
                    0x81: b"\x01",
                    0x09: bytes(sample.config),
                    0x07: bytes.fromhex("52 c6 0f"),
                    0x0f: b"\0",
                }

                def read(timeout):
                    frame = transport._write_report.call_args.args[0]
                    command = frame[6]
                    self.assertEqual(
                        frame[5], int(command not in (0x81, 0x88))
                    )
                    if command == 0x17:
                        address = int.from_bytes(frame[8:10], "little")
                        return reply(
                            command,
                            frame[8:11] + memory[address:address + frame[10]],
                            target=0, header2=0x5A, trailer=0x00,
                        )
                    return reply(
                        command, rows[command], target=0, header2=0x5A,
                        trailer=0x00,
                    )

                transport._read_report = read
                state = ctl.read_full()
                self.assertEqual((state.cid, state.mid), sample.identity)
                self.assertEqual(state.firmware, "1.0.12")
                self.assertEqual(state.dongle_firmware, "1.0.20")
                self.assertEqual(state.battery, 82)
                self.assertFalse(state.identity_issue)
                self.assertTrue(state.fixed_reply_seen)
                self.assertTrue(state.can_write("polling"))
                self.assertTrue(state.can_write("dpi"))
                self.assertFalse(state.can_write("angle"))

    def test_fixed_envelope_cannot_select_an_unrelated_writable_codec(self):
        for header2, trailer in ((0x3B, 0x3C), (0x5A, 0x00)):
            with self.subTest(header2=header2, trailer=trailer):
                ctl = bitmouse()
                t = ctl.transport
                t._read_report = Mock(return_value=reply(
                    0x4a, bytes.fromhex("00 02 01 00 00 00"),
                    header2=header2, trailer=trailer,
                ))
                with patch.object(t, "read_version", return_value="1.0.12"), \
                     patch.object(t, "read_dongle_version", return_value="1.0.20"), \
                     patch.object(t, "read_battery", side_effect=ProtocolError()):
                    state = ctl.read_full()
                self.assertTrue(state.telemetry_only and state.read_only)
                self.assertIsNone(ctl.model)
                with self.assertRaises(ProtocolError):
                    ctl.set_polling(500)

    @staticmethod
    def _explicit_v2_buttons():
        raw = bytearray(30)
        for index, action in enumerate(controller.DEFAULT_BUTTON_ACTIONS):
            raw[index * 5:index * 5 + 5] = bytes((*controller.V2_BUTTON_ACTIONS[action], 0))
        return bytes(raw)

    def _late_target_zero_fixture(
        self,
        identity,
        sample,
        *,
        target_zero_command,
        buttons=None,
        read_override=None,
        write_override=None,
    ):
        ctl = bitmouse()
        transport = ctl.transport
        memory = bytearray(112)
        memory[1:67] = sample.dpi
        memory[82:112] = self._explicit_v2_buttons() if buttons is None else buttons
        rows = {
            0x4a: bytes((0, *identity, 0, 0, 0)),
            0x1c: bytes((1, 0, 12)),
            0x88: bytes((1, 0, 20)),
            0x81: b"\x01",
            0x09: bytes(sample.config),
            0x07: bytes.fromhex("52 c6 0f"),
            0x0f: b"\x00",
        }
        writes = []
        state = {
            "armed": True,
            "frames": [],
            "mutations": [],
            "mutations_after_fixed": [],
            "memory": memory,
            "rows": rows,
        }

        def record_write(report):
            frame = bytes(report)
            command = frame[6]
            fixed_seen = bool(transport.fixed_reply_seen)
            entry = (command, fixed_seen, frame)
            state["frames"].append(entry)
            if command not in protocol._V2_RETRYABLE_READS:
                writes.append(frame)
                state["mutations"].append(entry)
                if fixed_seen:
                    state["mutations_after_fixed"].append(entry)

        transport._write_report = Mock(side_effect=record_write)

        def read(timeout):
            frame = transport._write_report.call_args.args[0]
            command = frame[6]
            if command not in protocol._V2_RETRYABLE_READS and write_override is not None:
                overridden = write_override(frame, command, state, transport)
                if overridden is not None:
                    return overridden
            if read_override is not None:
                overridden = read_override(frame, command, state, transport)
                if overridden is not None:
                    return overridden
            target = 1
            if command in (0x81, 0x88):
                target = 0
            elif state["armed"] and (
                target_zero_command(command, frame)
                if getattr(target_zero_command, "__code__", None)
                and target_zero_command.__code__.co_argcount >= 2
                else target_zero_command(command)
            ):
                target = 0
            if command == 0x17:
                address = int.from_bytes(frame[8:10], "little")
                return reply(
                    command, frame[8:11] + bytes(memory[address:address + frame[10]]),
                    target=target, header2=0x5A, trailer=0x00,
                )
            if command in rows:
                return reply(
                    command, rows[command], target=target, header2=0x5A, trailer=0x00,
                )
            return reply(command, b"\x00", target=target, header2=0x5A, trailer=0x00)

        transport._read_report = read
        return ctl, state, writes

    def _assert_downgraded(self, ctl):
        self.assertIsNone(ctl.model)
        self.assertTrue(ctl.read_only)
        self.assertTrue(ctl.state.read_only)
        self.assertTrue(ctl.state.telemetry_only)
        self.assertTrue(ctl.state.fixed_reply_seen)
        self.assertFalse(ctl.state.can_write("polling"))
        self.assertFalse(ctl.state.can_write("dpi"))
        self.assertFalse(ctl.state.can_write("stage_colors"))
        self.assertFalse(ctl.state.can_write("buttons"))
        self.assertFalse(ctl.state.can_write("buttons_reset"))
        self.assertFalse(ctl.state.can_write("profile"))

    def test_late_target_zero_during_dpi_reload_blocks_dpi_mutations(self):
        for op, args in (
            ("set_stage_dpi", (0, 3200)),
            ("set_active_stage", (0,)),
            ("set_stage_color", (0, "#ABCDEF")),
        ):
            with self.subTest(op=op):
                ctl, trigger, writes = self._late_target_zero_fixture(
                    (2, 1), _R1NKTransport(),
                    target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_MEMORY,
                )
                trigger["armed"] = False
                initial = ctl.read_full()
                self.assertTrue(initial.can_write("dpi"))
                self.assertFalse(initial.fixed_reply_seen)
                trigger["armed"] = True
                with self.assertRaises(controller.StaleSession):
                    getattr(ctl, op)(*args)
                self.assertEqual(writes, [])
                self.assertEqual(trigger["mutations_after_fixed"], [])
                self._assert_downgraded(ctl)

    def test_late_target_zero_during_active_stage_dpi_editing(self):
        for name, predicate in (
            ("active_byte", lambda cmd, frame: cmd == 0x17 and frame[10] == 1),
            ("dpi_table", lambda cmd, frame: cmd == 0x17 and frame[10] > 1),
        ):
            with self.subTest(trigger_at=name):
                ctl, trigger, writes = self._late_target_zero_fixture(
                    (2, 1), _R1NKTransport(),
                    target_zero_command=predicate,
                )
                trigger["armed"] = False
                initial = ctl.read_full()
                self.assertTrue(initial.can_write("dpi"))
                self.assertFalse(initial.fixed_reply_seen)
                trigger["armed"] = True
                with self.assertRaises(controller.StaleSession):
                    ctl.set_active_stage_dpi(3200)
                self.assertEqual(writes, [])
                self.assertEqual(trigger["mutations_after_fixed"], [])
                self._assert_downgraded(ctl)

    def test_late_target_zero_during_button_assignment_preparation(self):
        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd, frame: (
                cmd == protocol.V2_CMD_READ_MEMORY
                and int.from_bytes(frame[8:10], "little") >= 82
            ),
        )
        trigger["armed"] = False
        initial = ctl.read_full()
        self.assertTrue(initial.can_write("buttons"))
        trigger["armed"] = True
        with self.assertRaises(controller.StaleSession):
            ctl.set_button_action(2, "dpi_cycle")
        self.assertEqual(writes, [])
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

    def test_late_target_zero_during_multi_button_reset(self):
        # (a) Target-zero during preparatory _read_buttons before any write.
        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd, frame: (
                cmd == protocol.V2_CMD_READ_MEMORY
                and int.from_bytes(frame[8:10], "little") >= 82
            ),
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("buttons_reset"))
        trigger["armed"] = True
        with self.assertRaises(controller.StaleSession):
            ctl.reset_buttons()
        self.assertEqual(writes, [])
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

        # (b) Button 0 writes cleanly, then _check_target sees target-0 before button 1.
        def arm_after_first_button(_frame, command, st, _transport):
            if command == protocol.V2_CMD_SET_BUTTON:
                st["armed"] = True
            return None

        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd: cmd in (protocol.V2_CMD_READ_CONFIG, protocol.V2_CMD_READ_IDENTITY),
            write_override=arm_after_first_button,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("buttons_reset"))
        with self.assertRaises(controller.StaleSession):
            ctl.reset_buttons()
        self.assertEqual(len(writes), 1)
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

        # (c) Button 0's own 0x05 reply returns target-0: no button 1, no rollback.
        def button_zero_target_zero(_frame, command, _st, _transport):
            if command == protocol.V2_CMD_SET_BUTTON:
                return reply(command, b"\x00", target=0, header2=0x5A, trailer=0x00)
            return None

        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda _cmd: False,
            write_override=button_zero_target_zero,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("buttons_reset"))
        with self.assertRaises(controller.StaleSession):
            ctl.reset_buttons()
        self.assertEqual(len(writes), 1)
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

    def test_late_target_zero_during_button_reset_rollback(self):
        # (a) Button 0 succeeds, button 1 times out, then rollback _check_target sees target-0.
        button_calls = {"count": 0}

        def fail_second_button(_frame, command, st, _transport):
            if command != protocol.V2_CMD_SET_BUTTON:
                return None
            button_calls["count"] += 1
            if button_calls["count"] == 2:
                st["armed"] = True
                return None
            return reply(command, b"\x00", target=1, header2=0x5A, trailer=0x00)

        def timeout_second_button(_frame, command, _st, _transport):
            if command == protocol.V2_CMD_SET_BUTTON and button_calls["count"] == 2:
                return None
            return None

        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd: cmd in (protocol.V2_CMD_READ_CONFIG, protocol.V2_CMD_READ_IDENTITY),
            write_override=fail_second_button,
            read_override=timeout_second_button,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("buttons_reset"))
        orig_set_button = ctl.transport.set_button

        def failing_set_button(index, action):
            if index == 1:
                trigger["armed"] = True
                raise ProtocolError("timeout on button 1")
            return orig_set_button(index, action)

        ctl.transport.set_button = failing_set_button
        with self.assertRaises(controller.StaleSession):
            ctl.reset_buttons()
        self.assertEqual(len(writes), 1)
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

        # (b) All button writes succeed with target-1, then post-write _read_buttons
        # returns target-0 with mismatched button data. Must not transmit rollback writes.
        non_default = bytearray(self._explicit_v2_buttons())
        non_default[10:15] = bytes((*controller.V2_BUTTON_ACTIONS["back"], 0))
        writes_seen = {"count": 0}

        def arm_after_six_writes(frame, command, st, _transport):
            if command == protocol.V2_CMD_SET_BUTTON:
                writes_seen["count"] += 1
                if writes_seen["count"] >= 6:
                    st["armed"] = True
                    st["memory"][82:112] = non_default
            return None

        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd, frame: (
                cmd == protocol.V2_CMD_READ_MEMORY
                and int.from_bytes(frame[8:10], "little") >= 82
            ),
            write_override=arm_after_six_writes,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("buttons_reset"))
        with self.assertRaises(controller.StaleSession):
            ctl.reset_buttons()
        self.assertEqual(len(writes), 6)
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

    def test_late_target_zero_during_profile_confirmation(self):
        # (a) Pre-write _confirm_profile sees target-0: zero mutations.
        for op, args in (("set_polling", (500,)), ("set_profile", (2,))):
            with self.subTest(phase="pre_write", op=op):
                ctl, trigger, writes = self._late_target_zero_fixture(
                    (2, 1), _R1NKTransport(),
                    target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_CONFIG,
                )
                trigger["armed"] = False
                self.assertTrue(ctl.read_full().can_write("polling"))
                trigger["armed"] = True
                with self.assertRaises(controller.StaleSession):
                    getattr(ctl, op)(*args)
                self.assertEqual(writes, [])
                self.assertEqual(trigger["mutations_after_fixed"], [])
                self._assert_downgraded(ctl)

        # (b) Post-write _confirm_profile during set_profile(2) sees target-0
        # for both matching (2) and mismatching (1) profile replies.
        for returned_profile in (2, 1):
            with self.subTest(phase="post_write", returned_profile=returned_profile):
                def after_set_profile(_frame, command, st, _transport, prof=returned_profile):
                    if command == protocol.V2_CMD_SET_PROFILE:
                        updated = bytearray(st["rows"][protocol.V2_CMD_READ_CONFIG])
                        updated[0] = prof - 1
                        st["rows"][protocol.V2_CMD_READ_CONFIG] = bytes(updated)
                        st["armed"] = True
                        return reply(command, b"\x00", target=1, header2=0x5A, trailer=0x00)
                    return None

                ctl, trigger, writes = self._late_target_zero_fixture(
                    (2, 1), _R1NKTransport(),
                    target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_CONFIG,
                    write_override=after_set_profile,
                )
                trigger["armed"] = False
                self.assertTrue(ctl.read_full().can_write("profile"))
                with self.assertRaises(controller.StaleSession):
                    ctl.set_profile(2)
                self.assertEqual(len(writes), 1)
                self.assertEqual(trigger["mutations_after_fixed"], [])
                self._assert_downgraded(ctl)

    def test_late_target_zero_during_configuration_reads(self):
        for cmd_name, predicate in (
            ("config", lambda cmd, _frame: cmd == protocol.V2_CMD_READ_CONFIG),
            ("memory", lambda cmd, _frame: cmd == protocol.V2_CMD_READ_MEMORY),
        ):
            with self.subTest(read="read_full", cmd=cmd_name):
                ctl, _, writes = self._late_target_zero_fixture(
                    (2, 1), _R1NKTransport(),
                    target_zero_command=predicate,
                )
                state = ctl.read_full()
                self.assertEqual(writes, [])
                self._assert_downgraded(ctl)
                self.assertEqual(state.stages, [])
                self.assertFalse(state.stages_observed)
                self.assertEqual(state.buttons, [])

            with self.subTest(read="read_live", cmd=cmd_name):
                ctl, trigger, writes = self._late_target_zero_fixture(
                    (2, 1), _R1NKTransport(),
                    target_zero_command=predicate,
                )
                trigger["armed"] = False
                initial = ctl.read_full()
                self.assertTrue(initial.can_write("polling"))
                self.assertFalse(initial.fixed_reply_seen)
                trigger["armed"] = True
                state = ctl.read_live()
                self.assertEqual(writes, [])
                self.assertTrue(state.fixed_reply_seen)
                self._assert_downgraded(ctl)

    def test_verification_failure_after_unreviewed_fixed_reply_preserves_downgrade(self):
        # (a) set_polling: 0x01 sent before target-0; read_config returns target-0 unchanged.
        def arm_after_rate(_frame, command, st, _transport):
            if command == protocol.V2_CMD_SET_RATE:
                st["armed"] = True
                return reply(command, b"\x00", target=1, header2=0x5A, trailer=0x00)
            return None

        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_CONFIG,
            write_override=arm_after_rate,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("polling"))
        with self.assertRaises(controller.StaleSession):
            ctl.set_polling(500)
        self.assertEqual(len(writes), 1)
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

        # (b) set_stage_dpi: 0x02 reply itself is target-0; readback is unchanged.
        def dpi_target_zero(_frame, command, _st, _transport):
            if command == protocol.V2_CMD_SET_DPI:
                return reply(command, b"\x00", target=0, header2=0x5A, trailer=0x00)
            return None

        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda _cmd: False,
            write_override=dpi_target_zero,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("dpi"))
        with self.assertRaises(controller.StaleSession):
            ctl.set_stage_dpi(0, 3200)
        self.assertEqual(len(writes), 1)
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

        # (c) set_active_stage_dpi: attempt 0 reply is target-0; no retries transmitted.
        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda _cmd: False,
            write_override=dpi_target_zero,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("dpi"))
        with self.assertRaises(controller.StaleSession):
            ctl.set_active_stage_dpi(3200)
        self.assertEqual(len(writes), 1)
        self.assertEqual(trigger["mutations_after_fixed"], [])
        self._assert_downgraded(ctl)

    def test_downgraded_controller_cannot_regain_writes_on_retries_or_polling(self):
        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_MEMORY,
        )
        trigger["armed"] = False
        self.assertTrue(ctl.read_full().can_write("polling"))
        trigger["armed"] = True
        with self.assertRaises(controller.StaleSession):
            ctl.set_stage_dpi(0, 3200)
        self.assertEqual(writes, [])
        self._assert_downgraded(ctl)

        # Repeated write attempts after downgrade transmit zero frames.
        for op, args in (
            ("set_polling", (500,)),
            ("set_stage_dpi", (0, 3200)),
            ("set_active_stage", (0,)),
            ("set_stage_color", (0, "#ABCDEF")),
            ("set_button_action", (2, "dpi_cycle")),
            ("reset_buttons", ()),
            ("set_profile", (2,)),
        ):
            with self.subTest(retry_op=op):
                with self.assertRaises(ProtocolError):
                    getattr(ctl, op)(*args)
                self.assertEqual(writes, [])
                self._assert_downgraded(ctl)

        # Direct transport mutations are also blocked by the final mutation guard.
        for fn in (
            lambda: ctl.transport.set_dpi(0, 3200, 3200, "#ABCDEF", True),
            lambda: ctl.transport.set_rate(500),
            lambda: ctl.transport.set_button(2, controller.V2_BUTTON_ACTIONS["dpi_cycle"]),
        ):
            with self.assertRaises(ProtocolError):
                fn()
        self.assertEqual(writes, [])

        # Subsequent target-1 replies must never re-promote the downgraded controller.
        trigger["armed"] = False
        live = ctl.read_live()
        self.assertTrue(live.fixed_reply_seen)
        self._assert_downgraded(ctl)
        full = ctl.read_full()
        self.assertTrue(full.fixed_reply_seen)
        self._assert_downgraded(ctl)
        with self.assertRaises(ProtocolError):
            ctl.set_polling(500)
        self.assertEqual(writes, [])

    def test_late_target_zero_keeps_reviewed_models_writable(self):
        for identity, sample in (
            ((2, 8), _R1NKTransport()),
            ((2, 9), _R1NKTransport()),
            ((2, 34), _A9Plus3Transport()),
        ):
            with self.subTest(identity=identity):
                def apply_write(frame, command, st, _transport):
                    if command == protocol.V2_CMD_SET_RATE:
                        cfg = bytearray(st["rows"][protocol.V2_CMD_READ_CONFIG])
                        cfg[2] = frame[8]
                        st["rows"][protocol.V2_CMD_READ_CONFIG] = bytes(cfg)
                        return reply(command, b"\x00", target=0, header2=0x5A, trailer=0x00)
                    if command == protocol.V2_CMD_SET_DPI:
                        stage = frame[8]
                        mem = st["memory"]
                        base = 3 + stage * 8
                        mem[base:base + 4] = frame[9:13]
                        mem[base + 4:base + 7] = frame[13:16]
                        if frame[17]:
                            mem[1] = stage
                        return reply(command, b"\x00", target=0, header2=0x5A, trailer=0x00)
                    return None

                ctl, trigger, writes = self._late_target_zero_fixture(
                    identity, sample,
                    target_zero_command=lambda cmd: cmd in (
                        protocol.V2_CMD_READ_CONFIG,
                        protocol.V2_CMD_READ_MEMORY,
                    ),
                    write_override=apply_write,
                )
                trigger["armed"] = False
                initial = ctl.read_full()
                self.assertTrue(initial.can_write("polling"))
                self.assertFalse(initial.fixed_reply_seen)
                trigger["armed"] = True
                state = ctl.read_live()
                self.assertTrue(state.fixed_reply_seen)
                self.assertFalse(state.read_only)
                self.assertFalse(state.telemetry_only)
                self.assertIsNotNone(ctl.model)
                self.assertTrue(state.can_write("polling"))
                self.assertEqual(ctl.set_polling(500), 500)
                self.assertEqual(ctl.set_stage_dpi(0, 1600), (1600, 1600))
                self.assertEqual(len(writes), 2)
                self.assertFalse(ctl.read_only)
                self.assertIsNotNone(ctl.model)

    def test_normal_target_one_v2_operations_remain_writable(self):
        def apply_write(frame, command, st, _transport):
            if command == protocol.V2_CMD_SET_RATE:
                cfg = bytearray(st["rows"][protocol.V2_CMD_READ_CONFIG])
                cfg[2] = frame[8]
                st["rows"][protocol.V2_CMD_READ_CONFIG] = bytes(cfg)
                return reply(command, b"\x00", target=1, header2=0x5A, trailer=0x00)
            if command == protocol.V2_CMD_SET_DPI:
                stage = frame[8]
                mem = st["memory"]
                base = 3 + stage * 8
                mem[base:base + 4] = frame[9:13]
                mem[base + 4:base + 7] = frame[13:16]
                if frame[17]:
                    mem[1] = stage
                return reply(command, b"\x00", target=1, header2=0x5A, trailer=0x00)
            return None

        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda _cmd: False,
            write_override=apply_write,
        )
        trigger["armed"] = False
        initial = ctl.read_full()
        self.assertFalse(initial.fixed_reply_seen)
        self.assertFalse(ctl.read_only)
        self.assertTrue(initial.can_write("polling"))
        self.assertTrue(initial.can_write("dpi"))
        live = ctl.read_live()
        self.assertFalse(live.fixed_reply_seen)
        self.assertEqual(ctl.set_polling(500), 500)
        self.assertEqual(ctl.set_stage_dpi(0, 3200), (3200, 3200))
        self.assertEqual(len(writes), 2)
        self.assertFalse(ctl.read_only)
        self.assertFalse(ctl.transport.fixed_reply_seen)

    def test_v1_controller_write_and_error_recovery_unchanged(self):
        info = DeviceInfo("/fake-v1", 0x373B, 0x1054, "ATK MAD R+")
        ctl = controller.Controller(info)
        transport = FakeTransport()
        ctl.transport = transport
        state = ctl.read_full()
        self.assertEqual(state.protocol, "v1")
        self.assertTrue(state.can_write("polling"))
        self.assertEqual(ctl.set_polling(2000), 2000)
        self.assertTrue(transport.writes)
        previous_state = ctl.state
        with patch.object(ctl.transport, "write_eeprom", side_effect=ProtocolError("transient")):
            with self.assertRaises(ProtocolError):
                ctl.set_polling(1000)
        self.assertFalse(ctl.read_only)
        self.assertEqual(ctl.state, previous_state)

    def test_target_zero_reply_acceptance_is_scoped_and_strict(self):
        base = reply(
            0x4a, bytes.fromhex("00 02 08 00 00 00"),
            target=0, header2=0x00, trailer=0x00,
        )
        too_long = bytearray(base)
        too_long[6] = 58
        for pid, bad in (
            (0x11dc, base),
            (0x1216, base[:-1]),
            (0x1216, reply(
                0x4a, bytes.fromhex("00 02 08 00 00 00"),
                target=2, header2=0x00, trailer=0x00,
            )),
            (0x1216, reply(
                0x4a, bytes.fromhex("00 02 08 00 00 00"),
                status=0x73, target=0, header2=0x00, trailer=0x00,
            )),
            (0x1216, reply(
                0x4a, bytes.fromhex("00 02 08 00 00 00"),
                status=0x01, target=0, header2=0x00, trailer=0x00,
            )),
            (0x1216, reply(
                0x4b, bytes.fromhex("00 02 08 00 00 00"),
                target=0, header2=0x00, trailer=0x00,
            )),
            (0x1216, bytes(too_long)),
        ):
            transport = bitmouse(pid).transport
            transport._read_report = Mock(side_effect=[bad, None] * 3)
            with self.assertRaises(ProtocolError):
                transport.read_identity()
            self.assertFalse(transport.fixed_reply_seen)
        transport = bitmouse().transport
        transport._read_report = Mock(
            side_effect=[
                reply(0xb1, b"\xff", target=0, header2=0x00, trailer=0x00),
                reply(0xb1, b"\x01", target=1),
            ]
        )
        self.assertEqual(transport.read_features(), protocol.feature_bits(1))

    def test_missing_identity_report_contains_framing_only(self):
        ctl = bitmouse()
        bad = reply(0x4a, b"secret", target=3)
        ctl.transport._read_report = Mock(side_effect=[bad, None] * 3)
        with patch.object(ctl.transport, "read_version", side_effect=ProtocolError()), \
             patch.object(ctl.transport, "read_battery", side_effect=ProtocolError()), \
             patch.object(ctl.transport, "read_dongle_version", return_value="1.0.20"), \
             patch.object(ctl.transport, "read_online", return_value=True), \
             patch.object(diagnostics, "_interface_lines", return_value=[]):
            state = ctl.read_full()
            report = diagnostics.report_text(state)
        self.assertIn("target 3 (expected 1)", report)
        self.assertNotIn("secret", report)
        self.assertIn("Wake", read_only_reason(state))
        self.assertTrue(state.read_only)
        self.assertFalse(state.can_write("polling"))

    def test_wake_during_handshake_or_live_poll(self):
        for late in (False, True):
            ctl = bitmouse()
            t = ctl.transport = _R1NKTransport()
            t.read_identity = Mock(side_effect=[ProtocolError(), (2, 8), (2, 8)])
            if late:
                with patch.object(t, "read_version", side_effect=ProtocolError()), \
                     patch.object(t, "read_battery", side_effect=ProtocolError()):
                    self.assertTrue(ctl.read_full().telemetry_only)
                state = ctl.read_live()
            else:
                state = ctl.read_full()
            self.assertFalse(state.identity_issue)
            self.assertTrue(state.can_write("polling"))

    def test_wake_recovers_when_battery_was_already_readable(self):
        ctl = bitmouse()
        t = ctl.transport = _R1NKTransport()
        calls = {"count": 0}

        def identity():
            calls["count"] += 1
            if calls["count"] == 1:
                raise ProtocolError()
            return 2, 8

        t.read_identity = Mock(side_effect=identity)
        t.read_version = Mock(side_effect=[ProtocolError(), "1.0.12"])
        state = ctl.read_full()
        self.assertTrue(state.identity_issue)
        self.assertEqual(state.battery, 64)
        self.assertTrue(state.telemetry_only)

        state = ctl.read_live()
        self.assertFalse(state.identity_issue)
        self.assertEqual(state.model_name, "VXE R1 NK")
        self.assertTrue(state.can_write("polling"))
        self.assertGreaterEqual(t.read_identity.call_count, 3)

    def test_x1_se_settings_inspection_never_grants_writes(self):
        ctl = controller.Controller(DeviceInfo("/fake", 0x373B, 0x10c9, "Compx NK mouse NANO dongle"))
        t = ctl.transport = FakeTransport()
        t.read_identity = Mock(return_value=(2, 77))
        t.read_firmware = Mock(return_value="1.26")
        t.read_battery = Mock(return_value={"percent": 85, "charging": False})
        t.mem[:2] = protocol.pack_pair(1)
        state = ctl.read_full()
        self.assertEqual(state.model_name, "ATK X1 SE NK")
        self.assertEqual((state.battery, state.polling_rate), (85, 1000))
        self.assertTrue(state.stages_observed)
        self.assertFalse(state.telemetry_only)
        self.assertEqual(state.feature_access["dpi"], "read-only")
        for method in controller._WRITE_METHODS:
            with self.assertRaises(ProtocolError):
                getattr(ctl, method)()
        self.assertFalse(t.writes)
        t.mem[12] ^= 1
        state = ctl.read_full()
        self.assertTrue(state.telemetry_only)
        self.assertEqual(state.battery, 85)
        self.assertFalse(state.stages)
