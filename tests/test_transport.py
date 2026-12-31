"""Transport tests using pipes instead of a physical hidraw node."""

from __future__ import annotations

import contextlib
import fcntl
import io
import os
import resource
import select
import unittest
from unittest.mock import patch

from atk_control.protocol import (
    REPORT_ID,
    CompxTransport,
    DeviceNotFound,
    PermissionDenied,
    ProtocolError,
)


class _NoReplyTransport(CompxTransport):
    def __init__(self) -> None:
        super().__init__("/dev/null", timeout=0.01)
        self.writes = 0

    def _write(self, payload: bytes) -> None:
        self.writes += 1

    def _read_report(self, timeout: float) -> bytes | None:
        return None


class TransportTests(unittest.TestCase):
    def test_write_prefixes_report_id(self) -> None:
        read_fd, write_fd = os.pipe()
        transport = CompxTransport("/dev/null")
        transport.fd = write_fd
        try:
            transport._write(b"\x07" + b"\x00" * 15)
            data = os.read(read_fd, 64)
            self.assertEqual(data[0], REPORT_ID)
            self.assertEqual(data[1], 0x07)
        finally:
            os.close(read_fd)
            transport.close()

    def test_read_timeout_returns_none(self) -> None:
        read_fd, write_fd = os.pipe()
        transport = CompxTransport("/dev/null")
        transport.fd = read_fd
        try:
            self.assertIsNone(transport._read_report(0.01))
        finally:
            os.close(write_fd)
            transport.close()

    def test_exchange_retries_then_raises(self) -> None:
        transport = _NoReplyTransport()
        with self.assertRaises(ProtocolError):
            transport._exchange(b"\x00" * 16, lambda _reply: True, retries=2)
        self.assertEqual(transport.writes, 2)

    def test_debug_dump_goes_to_logger_not_stdout(self) -> None:
        # `atkctl --debug --json` must keep stdout parseable.
        read_fd, write_fd = os.pipe()
        transport = CompxTransport("/dev/null", debug=True)
        transport.fd = write_fd
        stdout = io.StringIO()
        try:
            with contextlib.redirect_stdout(stdout), \
                    self.assertLogs("atk_control.protocol", level="DEBUG") as logs:
                transport._write(b"\x07" + b"\x00" * 15)
            self.assertEqual(stdout.getvalue(), "")
            self.assertTrue(any("HID >>" in line for line in logs.output))
        finally:
            os.close(read_fd)
            transport.close()

    def test_closed_write_raises(self) -> None:
        transport = CompxTransport("/dev/null")
        with self.assertRaises(ProtocolError):
            transport._write(b"\x00" * 16)

    def test_permission_error_on_write_is_mapped(self) -> None:
        transport = CompxTransport("/dev/null")
        transport.fd = 1
        try:
            with patch("atk_control.protocol.os.write",
                       side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionDenied):
                    transport._write(b"\x00" * 16)
        finally:
            transport.fd = -1

    @unittest.skipIf(resource.getrlimit(resource.RLIMIT_NOFILE)[0] <= 1024, "Low FD limit")
    def test_read_report_above_select_limit(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        transport = CompxTransport("/fake")
        transport.fd = fcntl.fcntl(read_fd, fcntl.F_DUPFD_CLOEXEC, 1024)
        self.addCleanup(transport.close)
        self.assertIsNone(transport._read_report(0))
        os.write(write_fd, b"report")
        self.assertEqual(transport._read_report(0.01), b"report")

    def test_drain_stops_on_pipe_hangup(self):
        transport = CompxTransport("/fake")
        transport.fd, writer = os.pipe()
        self.addCleanup(transport.close)
        os.close(writer)
        with self.assertRaises(DeviceNotFound):
            transport.drain()

    def test_permission_error_on_read_is_mapped(self) -> None:
        transport = CompxTransport("/dev/null")
        transport.fd = 1
        try:
            with patch("atk_control.protocol.select.poll") as poll, patch(
                "atk_control.protocol.os.read", side_effect=PermissionError("denied")
            ):
                poll.return_value.poll.return_value = [(1, select.POLLIN)]
                with self.assertRaises(PermissionDenied):
                    transport._read_report(0.1)
        finally:
            transport.fd = -1


if __name__ == "__main__":
    unittest.main()
