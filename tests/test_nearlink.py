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

    def _late_target_zero_fixture(self, identity, sample, *, target_zero_command):
        ctl = bitmouse()
        transport = ctl.transport
        memory = bytearray(112)
        memory[1:67] = sample.dpi
        memory[82:112] = sample.buttons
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
        state = {"armed": True}

        def read(timeout):
            frame = transport._write_report.call_args.args[0]
            command = frame[6]
            if command == protocol.V2_CMD_SET_RATE:
                writes.append(frame)
            target = 1
            if command in (0x81, 0x88):
                target = 0
            elif state["armed"] and target_zero_command(command):
                target = 0
            if command == 0x17:
                address = int.from_bytes(frame[8:10], "little")
                return reply(
                    command, frame[8:11] + memory[address:address + frame[10]],
                    target=target, header2=0x5A, trailer=0x00,
                )
            return reply(
                command, rows[command], target=target, header2=0x5A, trailer=0x00,
            )

        transport._read_report = read
        return ctl, state, writes

    def test_late_target_zero_during_read_full_downgrades_unreviewed_model(self):
        ctl, _, _ = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_CONFIG,
        )
        state = ctl.read_full()
        self.assertTrue(state.fixed_reply_seen)
        self.assertTrue(state.read_only)
        self.assertTrue(state.telemetry_only)
        self.assertIsNone(ctl.model)
        self.assertEqual(state.stages, [])
        self.assertFalse(state.stages_observed)
        self.assertFalse(state.can_write("polling"))

    def test_late_target_zero_during_read_live_downgrades_unreviewed_model(self):
        ctl, trigger, _ = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_CONFIG,
        )
        trigger["armed"] = False
        initial = ctl.read_full()
        self.assertTrue(initial.can_write("polling"))
        self.assertFalse(initial.fixed_reply_seen)
        trigger["armed"] = True
        state = ctl.read_live()
        self.assertTrue(state.fixed_reply_seen)
        self.assertTrue(state.read_only)
        self.assertTrue(state.telemetry_only)
        self.assertIsNone(ctl.model)
        self.assertFalse(state.can_write("polling"))

    def test_late_target_zero_before_write_aborts_and_downgrades(self):
        ctl, trigger, writes = self._late_target_zero_fixture(
            (2, 1), _R1NKTransport(),
            target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_CONFIG,
        )
        trigger["armed"] = False
        initial = ctl.read_full()
        self.assertTrue(initial.can_write("polling"))
        trigger["armed"] = True
        with self.assertRaises(controller.StaleSession) as caught:
            ctl.set_polling(500)
        self.assertIn("reviewed model", str(caught.exception))
        self.assertEqual(writes, [])
        self.assertIsNone(ctl.model)
        self.assertTrue(ctl.read_only)
        self.assertTrue(ctl.state.read_only)
        self.assertTrue(ctl.state.telemetry_only)
        self.assertTrue(ctl.state.fixed_reply_seen)

    def test_late_target_zero_keeps_reviewed_models_writable(self):
        for identity, sample in (
            ((2, 8), _R1NKTransport()),
            ((2, 9), _R1NKTransport()),
            ((2, 34), _A9Plus3Transport()),
        ):
            with self.subTest(identity=identity):
                ctl, trigger, _ = self._late_target_zero_fixture(
                    identity, sample,
                    target_zero_command=lambda cmd: cmd == protocol.V2_CMD_READ_CONFIG,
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
