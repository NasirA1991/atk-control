# Test a mouse

[Read-only checks](#1-read-only-verification) · [Optional changes](#2-reversible-write-checks) · [Results](#3-what-to-attach) · [Support levels](#promotion-criteria)

If your model is missing, a [device report](DEVICE_REPORTS.md) is enough. You do not need to write any settings to request support.

Game Profiles has a separate [manual test plan](GAME_PROFILES_TESTING.md) for
local names and links, Flatpak/native differences, controlled profile sessions,
GameMode source loss and recovery. Profile switching tests require the owner's
explicit approval.

## 1. Read-only verification

Wake the mouse. Quit the app from the tray and stop any running `atkctl watch`. Test one connection at a time. From the repository root, run:

```bash
./scripts/verify-device.sh
```

The script checks discovery, access, status, capabilities and battery. By default it saves `atk-verify-<timestamp>.md`. Review the output as well as the summary. A failed battery query counts as a failure. Check the [device list](devices.csv) for the support level of your variant.

| Option | Effect |
| --- | --- |
| `-d /dev/hidrawN` | Select the current interface from `./atkctl scan` |
| `-o DIR` | Choose a report directory |
| `--no-report` | Skip the report |
| `--raw` | Include raw configuration data for private review only |

Script exit codes are 0 for a successful summary, 1 for a check needing attention, 2 for no supported interface and 3 for a setup or option error. The [CLI has its own exit codes](CLI.md#exit-status-and-errors).

### Without a checkout

For native installations, run these checks one by one. Choose an unused output filename.

```bash
atkctl --version
atkctl scan --all
atkctl status
atkctl caps
atkctl battery
atkctl support -o atk-verify.md
```

For AppImage, replace `atkctl` with `./atk-control-X.Y.Z-x86_64.AppImage atkctl`. For Flatpak, save the report in the app's own directory.

```bash
flatpak run --command=atkctl io.github.atkcontrol.AtkControl status
flatpak run --command=atkctl io.github.atkcontrol.AtkControl support \
  -o "$HOME/.var/app/io.github.atkcontrol.AtkControl/atk-verify.md"
```

### What the output should say

Check the exact **mouse identity, sensor and connection** against the [hardware guide](HARDWARE.md). An awake receiver alone does not prove the paired mouse answered. Use the report for protocol and CID/MID. Use `atkctl status --json` to inspect the profile, stages and buttons.

| Example | Expected observation |
| --- | --- |
| A9 Ultimate, 1,3 | PAW3950Ultra. The tested cable reported 4,000 Hz and the receiver supported 8,000 Hz. |
| R1 NK, 2,8 | 1K connection. The observed configuration had four used stages despite eight storage slots. No lighting or rotation. |
| R1 NK, 2,67 | 1K connection. Lighting and stage colours are available. Rotation is absent. |
| R1 S NK, 2,9 | 1K connection. PAW3311. No lighting, stage colours, rotation, performance mode or 0 ms debounce. |
| F1 Ultimate 2.0 (Compx 1,8) and A9 Mini+ (Compx 1,52) | Read-only. Compare every stage and the active DPI with HUB. Verify that settings stay locked. Bitmouse 1,8 is a different mouse. |
| Compx PAW3950 Ultra and PAW3955 Master | Compare the current raw lift-off code and distance with HUB before testing edits. Level 6 should display 1.2 mm. Record model and firmware with any discrepancy. |
| A9 Pro Max 2.0 | Sensor varies by identity. Confirm the stage values and receiver firmware independently. |
| R1 SE+ | Distinguish the PAW3395SE revisions from the HyperCore 26K version before comparing options. |

A missing optional reading may be normal for the link. An implausible DPI value, wrong model, ambiguous target or inconsistent read is a reason to **stop before writing**. Record the discrepancy.

## 2. Reversible write checks

Only test a writable model you control, with a known way to restore the original value. If testing for someone else, get permission for the specific change. A support report is a record of settings, not an importable backup.

1. Record the model, firmware, link, active profile, stage and original setting. Check that the original value is available in ATK Control.
2. Choose **one** supported value. For example, if the original rate is 1,000 Hz and `atkctl caps` lists 500 Hz, try `atkctl polling 500`.
3. Confirm the new value with `atkctl status` and check actual behaviour. A successful readback alone cannot establish persistence.
4. Reconnect or power-cycle the mouse. Recheck the identity and profile before reading the result. If using a specific device path, scan again.
5. Restore the original value. In this example only, run `atkctl polling 1000`. Verify the restoration immediately and after another power cycle.
6. Record both results. If anything fails, inspect the current state before trying another change.

For a profile-specific problem, record the other bank separately and confirm it stayed unchanged. Switching banks can itself commit settings. Return to the starting profile after the check.

### Known limits to expect

| Feature | How to avoid losing the starting state |
| --- | --- |
| DPI | Record both axes, the stage number, colour and active stage. Check the perceived movement as well as the numbers. |
| Buttons | Pick a standard assignment you can restore. Restore that one slot. A factory reset overwrites other assignments, including unsupported shortcuts. Preserve at least one left click. |
| Lift-off | Skip unmapped levels such as 6. The app cannot recreate them from a distance in millimetres. |
| Lighting | Record effect, speed and brightness. Check the physical light. Some models hide the controls. |
| Stage count | Removing a stage can discard data. Skip this if you cannot reproduce the exact stage and colour. |

See [write command examples](CLI.md#write-commands) and [per-model evidence](PROTOCOL.md#hardware-evidence). Verify normal movement, clicks, scrolling and side buttons after testing.

## 3. What to attach

Attach a reviewed [standard report](DEVICE_REPORTS.md). Include only the relevant, redacted output. Copy this table into the issue for each link.

| Firmware and link | Profile and control | Original | Requested | Readback | After power cycle | Restored and rechecked |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | | |

Mention controls you skipped and why. Distinguish a failed write from a failed verification. Keep raw register dumps and full device identifiers private.

## 4. Testing from Windows

ATK Control targets Linux. A Linux live USB is the simplest way to check desktop behaviour. WSL2 can run CLI checks if USB forwarding exposes the configuration collection as `/dev/hidraw*` and your Linux user has access. Keep another input device available because a forwarded mouse can disappear from Windows.

For a WSL2 setup with usbipd-win, see [Microsoft's USB connection guide](https://learn.microsoft.com/windows/wsl/connect-usb). Check `ls -l /dev/hidraw*` in Linux before running the read-only script. You may need to reattach the device after reconnecting it. Use a native Linux session if the interface or desktop access is unavailable.

## Promotion criteria

The support level belongs to an exact identity in [devices.py](../atk_control/devices.py). Individual controls can remain unavailable even on a verified mouse.

| Level | Evidence |
| --- | --- |
| Read-only (`recognised`) | An identity is known. Writes remain blocked. Unknown identities also stay locked. |
| Experimental (`experimental`) | An owner report for the exact model decodes with an implemented protocol. Sensor and feature choices follow evidence. Supported changes are checked by readback. |
| Verified (`verified`) | The owner confirms consistent reads, changes, restoration and persistence on the documented hardware. Record scope and untested controls explicitly. |

For promotion, test each advertised setting that can be exercised and restored. Record firmware, connection, date, issue, observable effect, readback, persistence and restoration in the [protocol evidence](PROTOCOL.md#hardware-evidence). Document any gaps. A model label does not establish that every control works on every firmware.

An unknown sensor blocks DPI changes. A mistaken codec can encode and decode the same incorrect value, so matching readback alone cannot validate the physical DPI. The [A9 Ultimate example](PROTOCOL.md#newer-0xff02-identities) illustrates this risk.

Track outstanding owner checks with `needs-verification`. When evidence is recorded, update the model entry, regenerate the [device list](devices.csv) and follow the [contributor checklist](../CONTRIBUTING.md#model-status-and-write-support).

[All guides](README.md)
