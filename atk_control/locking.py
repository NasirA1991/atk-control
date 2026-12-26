"""Advisory lock shared by the GUI and CLI.

The controller passes a vendor scope so a receiver and a cable for the same
mouse share one lock; without a scope the lock is named after the hidraw node.
It is released automatically when the process exits, so a crash cannot leave
the device permanently locked.
"""

from __future__ import annotations

import fcntl
import os
import re
import stat
import tempfile
from pathlib import Path


class LockBusy(Exception):
    """Another process owns the same device."""


def lock_directory() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(base) / f"atk-control-{os.getuid()}"


class DeviceLock:
    def __init__(self, device_path: str, directory: Path | None = None,
                 scope: str | None = None) -> None:
        self.device_path = device_path
        self.directory = directory or lock_directory()
        # A receiver and a cable can expose two hidraw nodes for the same
        # mouse.  The controller passes a vendor scope so those nodes share
        # one writer lock; different vendor families remain independent.
        name = f"compx-{scope}.lock" if scope else f"{Path(device_path).name}.lock"
        self.path = self.directory / name
        self.fd = -1

    def acquire(self) -> None:
        if self.fd >= 0:
            return
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = os.lstat(self.directory)
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077
            ):
                raise LockBusy(
                    f"refusing unsafe lock directory {self.directory}"
                )
            fd = os.open(
                self.path,
                os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
        except OSError as exc:
            raise LockBusy(f"could not create the device lock: {exc}") from exc
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            owner = "another process"
            try:
                raw = os.read(fd, 128).decode("utf-8", "replace").strip()
                if match := re.fullmatch(r"(PID [1-9][0-9]{0,9}) \([^()\r\n]+\)", raw):
                    owner = match[1]
            except OSError:
                pass
            os.close(fd)
            raise LockBusy(
                f"{self.device_path} is already controlled by {owner}. "
                "Close the other ATK Control window or CLI and retry."
            ) from exc
        except OSError as exc:
            os.close(fd)
            raise LockBusy(f"could not lock {self.device_path}: {exc}") from exc
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"PID {os.getpid()} ({Path(os.path.realpath('/proc/self/exe')).name})\n".encode())
            os.fsync(fd)
        except OSError:
            pass
        self.fd = fd

    def release(self) -> None:
        if self.fd < 0:
            return
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.fd = -1
