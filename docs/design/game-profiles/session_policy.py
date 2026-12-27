"""Executable design for one configured trigger. Decisions only, no device operations."""

from enum import Enum


class Decision(Enum):
    START = "request guarded start"
    END = "request guarded return"
    REVIEW = "cancel timers and invalidate automatic ownership"


class Session:
    """Feed monotonic timestamps and one tri-state source. Drive via one-shot timers.

    This models intent only. The worker must independently confirm edits and ownership.
    """

    def __init__(self):
        self.armed = False
        self.active = False
        self.deadline = None
        self.signal = None

    def interrupt(self):
        was_active = self.active
        self.__init__()
        return Decision.REVIEW if was_active else None

    def observe(self, value, now):
        if type(value) is not bool:
            return self.interrupt()
        if value == self.signal:
            return None
        self.signal = value
        if not value:
            self.armed = True
        self.deadline = None
        if self.armed and self.active != value:
            self.deadline = now + (1 if value else 5)
        return None

    def tick(self, now):
        if self.deadline is None or now < self.deadline:
            return None
        self.deadline = None
        self.active = self.signal
        return Decision.START if self.active else Decision.END
