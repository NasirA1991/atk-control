"""Run from the repo root with PYTHONPATH=. python3 docs/audit/probes.py.

Characterization only. All controllers are fakes and files are temporary.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from atk_control import cli, config, diagnostics
from atk_control.protocol import PermissionDenied, ProtocolError
from atk_control.state import MouseState
from atk_control.worker import DeviceWorker


def probe(label, function):
    try:
        print(label, function())
    except Exception as error:
        print(label, type(error).__name__, str(error))


with TemporaryDirectory() as directory:
    root = Path(directory)
    with patch.object(config, "config_path", return_value=root / "config.json"):
        (root / "config.json").write_text('{"low_battery_threshold":' + '9'*400 + '}')
        probe("config load", config.load)

    report = root / diagnostics.default_filename()
    report.write_text("previous")
    saved = diagnostics.write_report(report, MouseState(), unique=True)
    print("previous report retained", report.read_text() == "previous", saved.name)
    with patch.object(cli, "discover", return_value=[]), patch.object(
        cli, "discover_all", return_value=[]
    ):
        probe("directory output", lambda: cli.main(["report", "-o", directory]))

with patch.object(cli, "discover", return_value=[Mock()]), patch.object(
    cli, "controller_for"
) as factory:
    factory.return_value.open.side_effect = PermissionDenied("mock denied")
    probe("open denial exit", lambda: cli.main(["status"]))

mouse = Mock(read_only=False, state=MouseState(), caps=None)
mouse.caps = Mock(lift_off_choices=[(1, 1.0), (2, 2.0)])
probe("nan exit", lambda: cli._set_lod(mouse, "nan"))
print("LOD call", mouse.set_lift_off_code.call_args)
mouse.caps = None
mouse.read_full.return_value = mouse.state
worker = DeviceWorker(lambda *_: None, lambda *_: None, print)
worker._controller = mouse
worker.submit("polling", 500)
worker.submit("profile", 2)
worker.submit("polling", 1000)
mouse.reset_mock()
worker._apply_pending()
print("batch order", mouse.method_calls)

mouse.read_full.side_effect = ProtocolError("mock read failed")
worker.submit("polling", 500)
worker._apply_pending()
worker.save_support_report("first.md")
worker.save_support_report("second.md", True)
print("report queue", worker._report_requests, worker._wake.is_set())
