"""Offline Steam event study. Feed bytes explicitly. Never changes a profile."""

import re
import sys
from collections import Counter

EVENT = re.compile(
    rb"^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] AppID (\d{1,20}) "
    rb"(adding|no longer tracking) PID (\d{1,10})\b"
)
END = re.compile(rb"^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] Remove (-?\d{1,10}) from running list\b")


def summarize(lines):
    """Report aggregates only. END is a consistency check, never an exit signal."""
    live = {}
    counts = Counter()
    for line in lines:
        event = EVENT.match(line)
        if event:
            app, action, pid = event.groups()
            key = int(app)
            if not 0 < key < 2**64 or not 0 < int(pid) < 2**31:
                counts["invalid"] += 1
                continue
            group = live.setdefault(key, set())
            if action == b"adding":
                counts["adds"] += 1
                counts["duplicate"] += pid in group
                counts["empty_to_busy"] += not group
                group.add(pid)
                counts["max_group"] = max(counts["max_group"], len(group))
            else:
                counts["drops"] += 1
                if pid not in group:
                    counts["unseen"] += 1
                    continue
                group.remove(pid)
                counts["busy_to_empty"] += not group
            continue
        end = END.match(line)
        if end:
            # Hypothesis for non-Steam shortcuts. Not stable enough to drive rules.
            value = int(end[1]) & 0xFFFFFFFF
            matches = [key for key in live if key == value or key >> 32 == value]
            counts["end_markers"] += 1
            if len(matches) != 1:
                counts["ambiguous_end"] += 1
            elif live[matches[0]]:
                counts["end_with_tracked_pids"] += 1
    counts["still_tracked"] = sum(map(len, live.values()))
    return counts


if __name__ == "__main__":
    if sys.stdin.isatty():
        sys.exit("Pass a test fixture on standard input. No automatic access to Steam data.")
    for key, count in sorted(summarize(sys.stdin.buffer).items()):
        print(key, count)
