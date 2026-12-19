# Testing a mouse

This guide is for **verifying a model that already has support** — either a
newly added model, or a setting that looks wrong. If your mouse is not
recognized at all, start with [Device support reports](DEVICE_REPORTS.md)
instead.

Testing is split in two:

1. **Read-only verification** — the script below. Safe to run any time; it does
   not change a single setting on the mouse.
2. **Reversible write checks** — only after the read-only pass looks right, and
   only one change at a time, restoring each value before moving on.

Close ATK Control and any `atkctl watch` before either step. The app takes a
per-vendor configuration lock, so two writers cannot share one mouse (and same-vendor mice are serialized).

## 1. Read-only verification

From a repository checkout:

```bash
./scripts/verify-device.sh
```

From an installed copy (AUR or `install.sh`) the script is not installed, so run
the same steps directly — they are all read-only:

```bash
atkctl --version
atkctl scan --all
atkctl status
atkctl caps
atkctl battery
atkctl support -o atk-verify.md
```

The AppImage includes the GUI and CLI; run the CLI as
`./atk-control-X.Y.Z-x86_64.AppImage atkctl status`, or use the Flatpak.
Inside Flatpak the sandbox has no access to your home directory by default, so
write the report into the app's own data directory and collect it from there:

```bash
flatpak run --command=atkctl io.github.atkcontrol.AtkControl status
flatpak run --command=atkctl io.github.atkcontrol.AtkControl support \
  -o "$HOME/.var/app/io.github.atkcontrol.AtkControl/atk-verify.md"
# the host can read the same file:
# ~/.var/app/io.github.atkcontrol.AtkControl/atk-verify.md
```

The script prints an environment section, the interface list, permissions,
status, capabilities and battery, then saves `atk-verify-<timestamp>.md`. That
file is either a normal device report or, when no configuration interface could
be opened, a discovery report. Exit codes:

| Code | Meaning |
| --- | --- |
| `0` | A mouse answered and the report was written |
| `1` | Attention needed — read the notes above the summary |
| `2` | No supported ATK/VXE interface was found |
| `3` | Setup problem (no `atkctl`, bad option) |

Options: `-d /dev/hidrawN` for a specific interface, `-o DIR` for the report
directory, `--raw` to include the raw register window, `--no-report` to skip the
file.

### What the output should say

For the models added since 0.9.0, a healthy read-only pass looks like this:

| Check | ATK A9 Ultimate | VXE R1 NK (NearLink, 2,8) | ATK Dragonfly A9 Pro Max 2.0 |
| --- | --- | --- | --- |
| `status` → Mouse | `ATK A9 Ultimate` | `VXE R1 NK` | `ATK Dragonfly A9 Pro Max 2.0` |
| Link | `USB cable` or `ATK 8K Wireless Dongle` | `ATK NK mouse NANO dongle` or `USB cable` | `USB cable` or `ATK 8K NANO Dongle` |
| `caps` → Sensor | `PAW3950Ultra` (10–42000) | `PAW3395SE` (100–18000) | `PAW3395Ultra`, `PAW3950Ultra` or `PAW3950DM` by CID/MID |
| `caps` → Link ceiling | 4000 Hz on cable, 8000 Hz on the dongle | 1000 Hz | 8000 Hz on both links |
| DPI stages | as configured on the mouse | 4, not 8 | as configured on the mouse |
| Rotation / lighting / colours | yes / yes / yes | no / no / no | no / yes / yes |
| Buttons | named, e.g. `Back` | named, e.g. `Back` — not `Custom / unsupported` | named, e.g. `Back` |
| `status` → Dongle fw | wired: absent | `Dongle fw` line when a receiver is used | `1.0.19` on the dongle |

The NearLink name covers two identities: CID/MID `2,8` is the `0xFF05` unit
above with no lighting; CID/MID `2,67` is a `0xFF02` revision with a PAW3395SE
and lighting/stage colours but no angle snapping. Check the identity in
`atkctl status` or a support report before following the lighting checks.

The ATK A9 Plus 3.0 now identifies its sensor as a PAW3950Ultra from ATK HUB's
0xFF05 model table, so DPI stage values are writable. Its owner confirmed
polling, lift-off, debounce, Motion Sync, ripple, sleep, profiles and buttons,
then DPI 1600 on stage 2 surviving a power cycle and both links. ATK HUB offers
debounce `1`, `2`, `4`, `8`, `15` and `20` ms on this revision, with no `0 ms`
choice, so the app matches that list. The ATK F1 V3
Ultimate+ identifies its PAW3955 sensor, so DPI and stage colours are writable
there; its write checks are still pending.

`status` also prints the CID/MID implicitly through the model name; if the
model reads `Unknown ATK/VXE mouse` on a receiver, the paired mouse did not
answer — wake it and retry.

`Lift-off` prints millimetres only when the stored level is mapped (`1`–`3`).
`Lift-off: level 6 (unmapped)` is not a failure: the `0xFF05` firmware stores a
vendor level, and the tested A9 Pro Max 2.0 keeps a level the app cannot name
yet. Please report that line — it is what maps the remaining levels.

## 2. Reversible write checks

Only run these once the read-only pass is clean. Change one value, confirm it
survives a *reconnect* (unplug/replug or power-cycle the mouse), then restore
the original. The app verifies every write by reading it back, so a value the
firmware rejects shows up as an error instead of being silently applied.

Use `atkctl status` before and after each step to record the original value.

**Polling rate** — write a different rate and put it back:

```bash
atkctl polling 1000 && atkctl polling 4000   # A9 Ultimate on its cable
atkctl polling 500  && atkctl polling 1000   # R1 NK
```

Expect the new rate in `atkctl status` immediately, and again after a reconnect.

**DPI** — change one stage, then switch to it and back:

```bash
atkctl dpi 1600 --stage 2
atkctl stage 2 && atkctl stage 1
```

**Buttons** — remap one button, then restore defaults:

```bash
atkctl button 3 dpi_up
atkctl buttons-reset
```

**Sensor settings** — lift-off, debounce, sleep, Motion Sync, straight-line,
ripple:

```bash
atkctl lod 2
atkctl debounce 4
atkctl sleep 300
atkctl motion-sync on
atkctl straight-line off
atkctl ripple off
```

**Lighting and profiles** (A9 Ultimate and the `2,67` R1 NK — the `2,8` R1 NK has no lighting):

```bash
atkctl light steady --brightness high --speed fast
atkctl light off
atkctl profile 2 && atkctl profile 1
```

Report anything that is accepted but does not take effect, or that the firmware
rejects, with the exact command and the error text.

### Known limits to expect

- **ATK A9 Ultimate** — verified on its owner's hardware. Polling
  8000 → 4000 → 8000 and the PAW3950Ultra read path are confirmed; settings
  changes persisted across reconnects on both links. Its lift-off level (`6`) is
  not in the known 1 mm / 2 mm / 0.7 mm map; a displayed 2.0 mm after a write is
  code `2`, not a confirmed mapping for the vendor's code `6`. The Performance
  page warns about the unmapped level; writing a verified value is allowed and
  verified by read-back.
- **ATK A9 Ultra Max 2.0 Tri-Mode**: verified on the `373b:11fe` 8K
  receiver. Polling through 8000 Hz, DPI, active stage, stage count, button
  remapping, sensor controls and profile switching were changed, read back and
  restored. The owner felt the DPI change during use, confirmed normal input
  afterward, and power-cycled the mouse to verify both a saved DPI change and
  its restoration. The vendor
  disables 0 ms debounce and DPI RGB for this identity. The current lift-off
  level `6` is unmapped, so do not change it if you need to restore that exact
  value. Lighting is hidden; cable and Bluetooth support have not been tested.
- **VXE R1 SE+** — 2,31 was added from a report in 0.9.2. Its owner confirmed
  polling and DPI writes on 0.9.2; button remapping, lighting and the remaining
  controls are still untested. 2,32 was added from the issue #29 report with
  the same register surface and has not been write-tested. Its 1K receiver caps
  polling at 1000 Hz and the DPI table is the PAW3395SE one (100-18,000); DPI
  stages above that are rejected before the write.
- **VXE R1 SE+ (HyperCore 26K)** — verified from issue #21 after its owner
  confirmed polling, DPI, profiles, buttons, sensor controls and battery reads,
  including settings surviving a power cycle. ATK HUB does not offer `0 ms`
  debounce on this revision, so the app omits it.
- **VXE R1 NK (2,8)** — no rotation, lighting, stage-colour or performance-mode
  controls, because the hardware does not expose them. Macros and
  keyboard/shortcut button classes are read-only.
- **VXE R1 NK (2,67)** — `0xFF02` revision with a PAW3395SE, lighting and stage
  colours, but no rotation/angle snapping. Verified from the issue #26 report
  after the owner confirmed polling, DPI, button and lighting writes survive a
  reconnect. Lift-off, debounce, sleep, Motion Sync, ripple, straight-line,
  performance mode and profiles were not exercised in that pass.
- **ATK Dragonfly A9 Pro Max 2.0** — `0xFF05` path: no rotation and no way to
  add or remove DPI stages. Settings write to the active profile directly, and
  an owner confirmed they survive a power cycle. Lift-off reads as an unmapped
  level until the vendor's option list for this model is confirmed.

## 3. What to attach

Attach the `atk-verify-*.md` report, plus:

- the exact commands you ran and their output, for write checks;
- the firmware version shown by `atkctl status`;
- whether the mouse was on the cable, the receiver or both, if the problem only
  happens on one link.

The report is generated locally and contains no host name, RF identifier, USB
serial or file paths. Raw registers are omitted unless you pass `--raw`; only
include them when a maintainer asks, and review the file first.

## 4. Testing from Windows

The application is Linux-only because it talks to `/dev/hidraw` and uses udev.
If you only have Windows, WSL2 can work for the **CLI**:

```powershell
# elevated PowerShell, once
wsl --install -d Ubuntu
winget install --exact dorssel.usbipd-win
usbipd list
usbipd bind --busid <BUSID> --force      # --force is required for HID mice
usbipd attach --wsl --busid <BUSID>
```

```bash
ls -l /dev/hidraw*
git clone https://github.com/NasirA1991/atk-control
cd atk-control && ./scripts/verify-device.sh
```

Caveats: the attached mouse disappears from Windows while it is bound; each
re-enumeration (cable to receiver, wake, reset) needs a re-attach; WSL has no
udev unless systemd is enabled, so run the CLI as root or install the rule
inside the distro. The GUI and the tray need a real Linux session, so use a
live USB when a test depends on them.

## Promotion criteria

A model is in one of three states; the [README](../README.md#supported-hardware)
shows the current one.

| Level | What it claims | What is required |
| --- | --- | --- |
| `recognised` | identity, battery and reads only | nothing: the identity is in the vendor catalogue |
| `experimental` | writes work, verified by read-back | an owner's report that decodes with the family's existing protocol |
| `verified` | an owner has confirmed the model on its hardware | owner confirmation plus recorded evidence; remaining gaps are documented as caveats |

The level is a field on the model entry in `atk_control/devices.py`; the app
banner, the README table and `atkctl status` all read it. A `verified` entry must
also carry its evidence (firmware, links, date, issue), which a unit test
enforces. “Verified” does not mean every control was scripted; it means an owner
confirmed the model and the evidence is recorded. Individual gaps stay visible
as caveats.

Writes are also gated per feature, not just per model. DPI writes are refused
while the sensor is unidentified, because the sensor selects the DPI encoding
and read-back cannot catch a wrong one: the same codec encodes and decodes the
value, which is how 0.9.1 shipped DPI five times too low for one model.

To move a model from experimental to verified, its owner needs to confirm it on
the exact hardware:

1. reads are consistent on that link (`atkctl status`, `atkctl caps`);
2. settings changes are written, read back, and survive a reconnect or power
   cycle;
3. the evidence is recorded in [PROTOCOL.md](PROTOCOL.md) (firmware, links,
   date, issue).

A control that cannot be exercised cleanly — an unmapped lift-off level, a button
the owner does not use, a feature without a scriptable test — is documented as a
caveat instead of blocking the label. The goal is an honest owner-confirmed
entry, not an endless checklist.

Experimental models are tracked with the `needs-verification` label on their
issue. The label comes off when the owner confirms the model and the README
moves it to verified.
