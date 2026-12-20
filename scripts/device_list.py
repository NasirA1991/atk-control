"""Generate the searchable GitHub device list from ATK Control's model tables."""
import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atk_control import devices  # noqa: E402
from atk_control.hub_data import HUB  # noqa: E402

OUTPUT = ROOT / "docs" / "devices.csv"
LABELS = {
    devices.SUPPORT_VERIFIED: "Verified",
    devices.SUPPORT_EXPERIMENTAL: "Experimental",
    devices.SUPPORT_RECOGNISED: "Read-only",
}


def render() -> str:
    rows = []
    for protocol, models in (("0xFF02", devices.MODEL_BY_CIDMID),
                             ("0xFF05", devices.V2_MODEL_BY_CIDMID)):
        family = "v1" if protocol == "0xFF02" else "v2"
        for (driver, cid, mid), (name, sensor, _) in HUB.items():
            if family == driver and (cid, mid) not in models:
                rows.append((name.replace(" +", "+"), "Read-only (HUB identity)",
                             sensor, f"{cid}, {mid}", protocol))
        for model in models.values():
            name = model.name.replace(" +", "+")
            if not name.startswith(model.brand + " "):
                name = f"{model.brand} {name}"
            rows.append((name, LABELS[model.support], model.sensor,
                         f"{model.cid}, {model.mid}", protocol))
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("Mouse", "Support", "Sensor", "CID/MID", "Protocol"))
    writer.writerows(sorted(rows, key=lambda row: row[0].casefold()))
    return output.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if docs/devices.csv differs instead of rewriting it",
    )
    args = parser.parse_args(argv)
    content = render()
    if args.check:
        try:
            current = OUTPUT.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"device_list.py: cannot read {OUTPUT}: {exc}", file=sys.stderr)
            return 1
        if current != content:
            print(
                "docs/devices.csv is out of date; run python3 scripts/device_list.py",
                file=sys.stderr,
            )
            return 1
        return 0
    OUTPUT.write_text(content, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
