# Request support for a mouse

A support report lets maintainers identify a mouse, receiver and firmware without changing settings. **You choose what to share.** The app saves the report locally and never uploads it automatically.

## 1. Generate the report

**In the app**, open **Device → Save support report**. If no mouse is detected, use the same action on the waiting screen. Leave raw registers unchecked.

**In a terminal**, first quit ATK Control from the tray and stop `atkctl watch`. Run this from a writable directory.

```bash
atkctl support
```

The command prints the saved path and issue link. To preview the report without creating a file, run `atkctl report`.

For comparisons, choose a **new filename for each connection**. Automatic names get a numeric suffix when needed. Explicit paths can replace earlier reports. Connect one link at a time and run the matching command.

| Connection | Example |
| --- | --- |
| Cable | `atkctl support -o ~/atk-cable.md` |
| Receiver | `atkctl support -o ~/atk-receiver.md` |

For [R1 N / NK](https://github.com/NasirA1991/atk-control/issues/31) and [A9 Plus 3.0](https://github.com/NasirA1991/atk-control/issues/32) retests, move the mouse before each report. Unplug the cable for the receiver test and remove the receiver for the cable test. The report records whether the fixed NearLink format was seen. If identification fails, an **Identity check** line records the failure or header details without the payload.

For [X1 SE NK](https://github.com/NasirA1991/atk-control/issues/33), compare the reported DPI, polling rate and profile with your existing settings. Leave raw registers off. No retest requires changing a mouse setting.

For a Flatpak install, the graphical file chooser is easiest. For terminal access, see [the Flatpak example](TESTING.md#1-read-only-verification).

## 2. What is in it?

| Report | Contents |
| --- | --- |
| Device | System and app versions, configuration interfaces, USB ID, firmware, sensor, CID/MID, link, support level, battery, readable settings and button map |
| Discovery | Detection result, system details, vendor interfaces, product names, USB IDs, usage pages, report IDs and HID descriptors |

A discovery report is useful when no supported configuration interface is found. If the CLI instead reports a busy, sleeping or inaccessible device, [resolve that error first](TROUBLESHOOTING.md).

## 3. What is removed?

The standard report omits USB serial numbers, host name, personal paths and raw configuration registers. A receiver identifier can retain its first byte. Product strings and device node names remain visible. Discovery reports include HID descriptors even with raw registers disabled.

Open the file and review it before sharing. If a maintainer needs raw registers, agree on a private channel first. Save a separate file with `atkctl support --raw -o ~/atk-private-raw.md` or the app's raw option. Keep raw dumps out of public issues.

## 4. Open the support request

[Open the mouse support form](https://github.com/NasirA1991/atk-control/issues/new?template=device-report.yml) and attach the reviewed standard Markdown file. A short description helps.

```text
Mouse and firmware:
Cable or receiver, including USB ID:
What the app detects:
What I expected:
What actually happened:
```

If you own several receivers, mention which ones you tried. One report is enough to start. There is no need to change a setting to request support.

## What happens next

Maintainers compare the report with the [protocol notes](PROTOCOL.md) and existing variants. New identities start read-only. If a maintainer asks you to verify a specific feature, follow the [hardware testing guide](TESTING.md).

[All guides](README.md) · [Report a vulnerability privately](../SECURITY.md)
