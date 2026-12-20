"""Generate the searchable GitHub device list from ATK Control's model tables."""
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


if __name__ == "__main__":
    OUTPUT.write_text(render(), encoding="utf-8")
