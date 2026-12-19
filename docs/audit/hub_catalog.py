"""Compare pinned public HUB filter declarations with local models, offline.

Run with PYTHONPATH=. and the directory containing the two published files.
Never execute vendor code or use this inventory to authorize hardware writes.
"""
import hashlib
import re
import sys
from pathlib import Path

from atk_control import devices

FILTERS = (
    ("Compx", "filter-WLBxHWcC.js", "001c4bd14cdd68622450aa1dd35527939802bf2d91a1bca48d30e1bb341e925a",
     devices.MODEL_BY_CIDMID),
    ("Bitmouse", "filter-Bb91Xg54.js", "22ea7d988484a1fd40b155e1b33073aa032af0c1953259a87f1d38b0cd866493",
     devices.V2_MODEL_BY_CIDMID),
)


def entries(text):
    for part in text.split("{vendorId:")[1:]:
        if 'mouseCidMid:"' not in part:
            continue
        # Pinned modules contain nested objects with no braces in these strings.
        depth = 1
        for pos, char in enumerate(part):
            depth += (char == "{") - (char == "}")
            if depth == 0:
                break
        if depth:
            raise ValueError("Incomplete filter")
        row = part[:pos]
        key = re.search(r'mouseCidMid:"(\d+),(\d+)"', row)
        identity = tuple(map(int, key.groups()))
        vid, pid = map(int, re.match(r'(\d+),productId:(\d+)', row).groups())
        name = re.search(r'custom:\{name:"([^"]+)"', row)[1]
        sensor = re.search(r'sensor:\w+\.(\w+)', row)[1]
        flags = {k: v == "0" for k, v in re.findall(r'\[\w+\.(\w+)\]:!([01])', row)}
        for k in ("noZeroKeyDebounce", "noDongleRGB", "middleDpiButton"):
            if k + ":!0" in row:
                flags[k] = True
        yield identity, f"{vid:04x}:{pid:04x}", name, sensor, flags


def render(folder):
    print("# ATK HUB 3.2.37 mouse inventory\n")
    print("See [methods and feature gates](hub.md) before using this table. "
          "Each row is a static filter. A dash means no explicit flag was extracted. "
          "An unlisted identity has no matching local table entry. "
          "Recognised entries are read-only. USB IDs describe HUB filters, "
          "which can differ from a paired receiver.\n")
    for family, filename, digest, local in FILTERS:
        data = (folder / filename).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unreviewed bundle {filename}")
        rows = sorted(entries(data.decode()))
        keys = {r[0] for r in rows}
        if len(keys) != len(rows):
            raise ValueError("Check repeated identities")
        print(f"## {family}\n")
        print(f"{len(rows)} identities, {len(keys & local.keys())} in ATK Control, "
              f"{len(keys - local.keys())} unlisted.\n")
        print("| CID,MID | HUB model | USB | Sensor | Explicit on | Explicit off | ATK Control |")
        print("|---|---|---|---|---|---|---|")
        for key, usb, name, sensor, flags in rows:
            match = local.get(key)
            status = f"{match.name} ({match.support})" if match else "Unlisted"
            on = ", ".join(k for k, v in flags.items() if v) or "—"
            off = ", ".join(k for k, v in flags.items() if not v) or "—"
            print(f"| {key[0]},{key[1]} | {name} | {usb} | {sensor} | {on} | {off} | {status} |")
        if family == "Compx":
            print()
        for key in sorted(local.keys() - keys):
            print(f"- Local only for this family — {key[0]},{key[1]} {local[key].name}")
        if local.keys() - keys:
            print()


if __name__ == "__main__":
    render(Path(sys.argv[1]))
