"""Generate a research CSV from pinned HUB 3.2.37 modules, without device access."""

import csv
import hashlib
import sys
from pathlib import Path

from hub_catalog import SHARED_UTILS, inventory

from atk_control.hub_data import HUB

UI = "useDevice-Bb8fueP-.js"
DIGESTS = {
    UI: "0f1b3339f87d1de53902a33f3db23f52337e327e8e9475f1dc3b9fa4c1ffe929",
    "locales-DMhQyaHw.js": "4c907b06b03c875ae1387ded12d9c21716d557280b481c51282ecb122c0e0722",
    SHARED_UTILS[0]: SHARED_UTILS[1],
}


def generate(folder: Path) -> None:
    for name, expected in DIGESTS.items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unreviewed bundle {name}")

    rows = []
    named = set()
    for family, local, filters in inventory(folder):
        protocol = {"Compx": "v1", "Bitmouse": "v2"}[family]
        for identity, usb, name, sensor, flags in filters:
            key = (protocol, *identity)
            model = local.get(identity)
            flag = flags.get("FarDistance")
            if name == "Mouse":
                group = "anonymous"
            else:
                if HUB.get(key) != (name, sensor, flags):
                    raise ValueError(f"Local catalog mismatch at {key}")
                named.add(key)
                group = "excluded" if flag is False else "candidate"
            rows.append((
                name, group, protocol, *identity, usb, sensor,
                {None: "default", False: "explicit off", True: "explicit on"}[flag],
                model.name if model else "",
                model.support if model else ("label only" if name != "Mouse" else "none"),
            ))
    if named != set(HUB):
        raise ValueError("HUB identity set changed")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("hub_model", "range_group", "protocol", "cid", "mid", "hub_filter_usb",
                     "sensor", "hub_feature_flag", "local_model", "local_model_tier"))
    writer.writerows(sorted(rows, key=lambda row: (row[0].casefold(), *row[2:5])))


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
