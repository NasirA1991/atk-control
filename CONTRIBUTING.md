# Contributing to ATK Control

| Goal | Start here |
| --- | --- |
| Get setup help or discuss an idea | [Discussions](https://github.com/NasirA1991/atk-control/discussions) |
| Add a mouse or report a broken setting | [Device reports](docs/DEVICE_REPORTS.md) |
| Reproduce a bug | [Troubleshooting and logs](docs/TROUBLESHOOTING.md#reporting-a-bug) |
| Disclose a security concern | [Private reporting](SECURITY.md#reporting-a-vulnerability) |

## Run a development copy

Install the [host dependencies](docs/INSTALLATION.md#requirements). From the repository root, preview the interface with simulated data.

```bash
./atk-control --demo --no-tray
```

For a real device, quit the demo, confirm [device permissions](docs/INSTALLATION.md#hid-permissions) and run `./atkctl scan`. Keep the normal app closed during CLI checks. No system install is required to run a checkout.

## Device support reports

A standard report and the exact connection are enough to start. Keep raw registers and identifying logs private. Include the issue number in the pull request so the evidence is easy to trace.

## Model status and write support

The [testing guide](docs/TESTING.md#promotion-criteria) defines how a model moves from read-only to experimental to verified. Keep unknown devices read-only. Use the protocol and mouse identity together. A shared receiver or retail name alone cannot identify the correct sensor or settings layout.

When changing [model definitions](atk_control/devices.py), add tests for the affected variants and record the hardware evidence in [the protocol reference](docs/PROTOCOL.md). Regenerate the searchable list and review the changes.

```bash
python3 scripts/device_list.py
git diff -- docs/devices.csv
```

Commit the generated CSV with the model change. Update the [hardware guide](docs/HARDWARE.md) and [verified summary](README.md#supported-hardware) if their claims change.

## Code changes

Keep protocol changes focused. Use fake transports to cover successful reads, missing or damaged data and write rejection. Preserve the offline design and avoid adding telemetry.

Run these checks from the repository root with the development tools in [CI](.github/workflows/ci.yml). The version checker uses Python 3.11 or later.

```bash
python3 -m unittest discover -s tests -v
ruff check .
mypy atk_control
python3 scripts/check_docs.py
python3 scripts/check_versions.py
python3 scripts/device_list.py --check
```

For interface changes, run the GTK smoke test in a graphical session with temporary preferences.

```bash
XDG_CONFIG_HOME="$(mktemp -d)" GSK_RENDERER=cairo python3 scripts/ui_smoke.py
```

In the pull request, describe the user-visible result, the checks you ran and any untested paths. Include screenshots for visual changes. Separate simulated results from observations on real hardware.

## Releases

Keep user-facing changes in the [changelog](CHANGELOG.md). Maintainers can follow the [release checklist](docs/RELEASING.md).
