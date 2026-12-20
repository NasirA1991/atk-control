"""One-shot user-manager study. No process scan, persistent data or mouse access."""

import re
from collections import Counter

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

SCOPE = re.compile(r"app-steam-app([1-9][0-9]{0,19})-([1-9][0-9]{0,9})\.scope")


def summarize(units):
    """Count plausible titles without printing or retaining unit names."""
    active = Counter()
    ignored = 0
    for name, _, load, state, substate, *_ in units:
        match = SCOPE.fullmatch(name)
        if (
            not match
            or (load, state, substate) != ("loaded", "active", "running")
            or int(match[1]) >= 2**64
            or int(match[2]) >= 2**31
        ):
            ignored += 1
            continue
        active[int(match[1])] += 1
    return {
        "possible_titles": len(active),
        "multiple_scopes": sum(count > 1 for count in active.values()),
        "ignored": ignored,
    }


def main():
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(
            "org.freedesktop.systemd1",
            "/org/freedesktop/systemd1",
            "org.freedesktop.systemd1.Manager",
            "ListUnitsByPatterns",
            GLib.Variant("(asas)", ([], ["app-steam-app*.scope"])),
            GLib.VariantType.new("(a(ssssssouso))"),
            Gio.DBusCallFlags.NO_AUTO_START,
            1500,
            None,
        )
    except GLib.Error:
        print("User-manager scope data unavailable")
        return 1
    print(summarize(result.unpack()[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
