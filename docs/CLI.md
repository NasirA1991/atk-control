# atkctl command reference

[Read settings](#read-only-commands) · [Change settings](#write-commands) · [Script examples](#scripting-examples) · [Exit codes](#exit-status-and-errors)

Use `atkctl` from a terminal, keybinding or status bar. It runs without GTK. **Quit the desktop app from the tray first.** The app and CLI share a lock for each USB vendor, and `watch` holds it until the command stops.

```bash
atkctl scan
atkctl status
atkctl caps
```

These checks leave settings unchanged. If you installed a [Flatpak](INSTALLATION.md#flatpak) or [AppImage](INSTALLATION.md#appimage), use the appropriate command prefix.

## Global options

```text
atkctl [--device PATH] [--debug] COMMAND [OPTIONS]
```

| Option | Purpose |
| --- | --- |
| `--device PATH` | Target the current node from `atkctl scan`. Put this option before the command. |
| `--debug` | Print diagnostic details to stderr. Review output before sharing it. |
| `--version` or `version` | Show the installed version. |
| `--help` or `-h` | List commands. Use `atkctl dpi --help` for one command. |

Without `--device` the CLI tries supported interfaces in discovery order. With several receivers, confirm the target first. Replace the example path with your own.

```bash
atkctl --device /dev/hidraw22 status
```

## Read-only commands

| Command | Result |
| --- | --- |
| `atkctl scan` | Supported configuration interfaces, USB IDs and access |
| `atkctl scan --all` | All candidate interfaces, including reasons for rejection |
| `atkctl status` | Identity, connection, battery, firmware, active settings and support level |
| `atkctl caps` | Sensor, DPI range, polling choices, link ceiling and control availability |
| `atkctl battery` | Charge percentage, charging state and voltage when available |
| `atkctl watch` | Repeated readings until Ctrl+C or the requested count |
| `atkctl detect-games` | Observe native Steam launch activity for local game titles without opening a mouse |
| `atkctl report` | Support report on stdout |
| `atkctl support` | Local Markdown file and a link to request support |

### Feature discovery

Use `atkctl caps --probe` on a locally profiled Bitmouse V2 device to query advertised features. This optional read may also show DPI toggle state. On an eligible Compx V1 device it reads Ultra Long Range Mode. An advertised feature can be off or locked. Catalog-only and excluded models return an error instead of guessing. See [discovery details](CAPABILITIES.md) and the [range-mode rules](CAPABILITIES.md#ultra-long-range-mode-fardistance).

### JSON and monitoring

Add `--json` to `status`, `battery` or `watch`. A missing battery reading is `null`. A sleeping mouse may still appear in `scan` because its receiver is connected.

- `status --json` includes the mouse state, `connection`, `link_ceiling`, `supported_polling_rates`, `dpi_min` and `dpi_max`. The RF identifier is partially masked.
- `battery --json` returns `model`, `battery`, `charging`, `voltage_mv` and `polling_rate`.
- `watch --json` emits one object per line with a local ISO 8601 `timestamp`. The default interval is two seconds. Choose 0.2–60 seconds and a positive count.

```bash
atkctl watch --interval 5 --count 10 --json
```

`feature_access` maps each control to `writable`, `read-only` or `unavailable`.
`feature_reasons` explains restrictions. `vendor_flags` lists explicit HUB metadata.
Catalog-only devices return `null` for unverified DPI and polling ranges.

When a local Game Profiles enrollment matches the connected mouse,
`atkctl status` and the `atkctl profile` result show the saved name beside the
profile number (for example `2 · Competitive`). Names are local display
labels; the JSON output is unchanged and the name is never sent to the mouse.

The experimental fields `wheel_guard_ms`, `fast_trigger` (left and right) and `dpi_toggle_enabled` are
`null` when unavailable. Zero and `false` mean off. See [eligible models](HARDWARE.md#experimental-readings).
`ultra_long_range` is also `null` until a range probe has run; `ultra_long_range_checked`
distinguishes "not probed" from a failed reply, and `ultra_long_range_reply_length`
records the declared width. Use `atkctl caps --probe` or the toggle command for
a current CLI reading. `status` does not add a range request to every invocation.

### Steam launch observation

`atkctl detect-games` is a mouse-free diagnostic for the opt-in Game Profiles
detector. It watches only **new** native Steam activity for linked Steam games
and prints `started` and `ended` lines with the local title and AppID. It does
not open a HID device, start a game or launcher, or change a profile. Do not
add `--device`; there is nothing to open.

```bash
atkctl detect-games
atkctl detect-games --source scopes
atkctl detect-games --all --duration 30
```

The default source is the native Steam activity log, with Steam's systemd user
scopes as an observation fallback. `--source log` or `--source scopes` picks
one source. `--all` includes unlinked Steam titles in the local library; by
default only linked titles are observed. `--log PATH` is intended for
diagnostics and tests with a synthetic Steam-format log. `--duration SECONDS`
stops automatically. Use 0 for an indefinite watch or 0.1 to 4294967 seconds
for a bounded one. The Flatpak CLI declines host detection. An interruption
such as log rotation resets the baseline without reporting a game exit.

Only the timestamped `AppID`/`PID` prefix is parsed. Command-line suffixes are
discarded and never printed; no history is stored. Steam running inside Flatpak
is not observed, and the command adds no sandbox permissions. The command
returns 1 when no matching Steam library title is available. See the
[Game Profiles guide](GAME_PROFILES.md) and
[manual test plan](GAME_PROFILES_TESTING.md).

### Saving a report

Both `report` and `support` accept `-o PATH` or `--output PATH`. Choose an unused path. Automatic names get a numeric suffix on collision. An explicit path replaces the existing file. When no supported interface is found, a discovery report may be produced instead.

```bash
atkctl support -o ~/atk-receiver.md
```

Both commands accept `--raw` for private investigation. Read the [report privacy guide](DEVICE_REPORTS.md) first. When the range value has not been observed, an explicit report performs the same read-only Compx range probe so the report records the current state and reply width. It does not change a setting.

## Write commands

**Each example below changes the mouse.** Choose only the action you intend. Check the active profile, record the current value and confirm that you can restore it. The [device list](devices.csv) distinguishes writable models from read-only ones. Experimental models permit writes to available controls.

### Polling and DPI

| Example | Effect |
| --- | --- |
| `atkctl polling 1000` | Set the report rate in Hz. Choose a value from `atkctl caps`. |
| `atkctl dpi 1600` | Change the current stage on both axes. |
| `atkctl dpi 1600 --y 1200 --stage 2` | Set horizontal and vertical DPI for stage 2. |
| `atkctl stage 2` | Select stage 2. |
| `atkctl add-stage` | Append a copy of the last stage on supported V1 mice. |
| `atkctl remove-stage` | Remove the last stage on supported V1 mice. |

Stage numbers start at 1. Sensor limits determine valid DPI steps. The `0xFF05` path has a fixed stage table. Some devices use only part of it.

### Sensor controls

| Example | Choice or unit |
| --- | --- |
| `atkctl motion-sync on` | `on` or `off` |
| `atkctl ripple off` | `on` or `off` |
| `atkctl straight-line off` | `on` or `off` |
| `atkctl performance on` | Basic or Competitive toggle |
| `atkctl sensor-mode competitive` | `basic`, `competitive` or `max`, also accepted as 0, 1 or 2 |
| `atkctl lod 1` | Lift-off in millimetres, or `low`, `medium`, `high` |
| `atkctl debounce 4` | Milliseconds |
| `atkctl sleep 120` | Seconds |
| `atkctl angle 5` | Rotation in degrees, from −30 to 30 where available |
| `atkctl angle 0 --off` | Store zero degrees and disable rotation |

On supported Compx PAW3950 Ultra and PAW3955 Master mice, use a distance from
0.7 to 1.7 mm in 0.1 mm steps, for example `atkctl lod 1.2`. The older
`atkctl lod 2` is outside this range and will be rejected on these models.
In-range distances snap to the nearest supported choice. The app rejects out-of-range values and locks unmapped lift-off levels. Rotation requires a readable angle row and any applicable firmware minimum. Competitive MAX 13K can be read but cannot be selected.

### Wireless

| Example | Effect |
| --- | --- |
| `atkctl ultra-long-range on` | Read the current value, then enable Ultra Long Range Mode |
| `atkctl ultra-long-range off` | Read the current value, then disable it |

The command first reads the feature and then sends the direct Compx V1 setter.
It verifies the acknowledgement and readback. HUB does not pair this setter with
a profile-save command, so the app does not perform an inferred profile bounce.
Eligible verified and experimental local profiles are writable; recognised
profiles, the five local V1 HUB exclusions and all eight local Bitmouse V2 profiles are
not. The current read is available through `atkctl caps --probe`.

### Buttons

Use `atkctl status --json` to inspect the `buttons` array. Physical slots start at 1. A sixth button exists only on some mice.

| Example | Effect |
| --- | --- |
| `atkctl button 3 middle` | Map slot 3 to middle click |
| `atkctl button 4 dpi_down` | Map slot 4 to the next lower DPI stage |
| `atkctl buttons-reset` | Replace all assignments with defaults |

Actions are `left`, `right`, `middle`, `back`, `forward`, `dpi_cycle`, `dpi_up`, `dpi_down` and `disabled`.

Check `buttons` and `buttons_reset` separately in `atkctl caps`. Bitmouse reset is locked if a custom or unreadable assignment cannot be restored. Reassigning a custom slot can erase a macro or shortcut. A reset cannot recover it. For a reversible test, restore the original action on that one slot.

The CLI refuses to remove the last left click by default. Assign `left` to another slot first. The `--force` override bypasses this safeguard and can leave you unable to click. Use `atkctl button 1 left` to recover left click on the first slot.

### Lighting and profiles

| Example | Effect |
| --- | --- |
| `atkctl light steady` | Set a steady DPI indicator |
| `atkctl light breathing --brightness low --speed slow` | Set a breathing effect |
| `atkctl light off` | Disable the indicator |
| `atkctl profile 2` | Select onboard profile 2 on a mouse with multiple banks |

Brightness accepts `low`, `medium` or `high`. Speed accepts `slow`, `medium` or `fast`. Both default to `medium`. Profile numbers run from 1 to 4 where supported.

## Scripting examples

These examples use `jq`. For a status bar, take one reading and release the device lock.

```bash
atkctl battery --json | jq -r 'if .battery == null then "—" else "\(.battery)%" end'
```

Inspect the active device, profile and identity without printing the full state.

```bash
atkctl status --json | jq '{model_name, cid, mid, profile, dpi, polling_rate}'
```

Send a desktop notification for a known reading below 20% while discharging.

```bash
if level=$(atkctl battery --json | jq -er 'select(.charging == false and (.battery | type) == "number") | .battery'); then
  if [ "$level" -lt 20 ]; then
    notify-send "Mouse battery" "$level% remaining"
  fi
fi
```

## Exit status and errors

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Device, communication or value error. Some open-time permission failures also surface here. |
| 2 | Invalid command syntax or argument rejected by the parser |
| 3 | Permission error reported directly by the CLI |
| 4 | Write rejected because the device is read-only |
| 130 | Interrupted with Ctrl+C |

Errors go to stderr. A failed verification can mean the mouse changed but the app could not confirm the result. Read the current state before retrying. V1 saves through a profile round trip. V2 writes directly to the active profile.

[Troubleshoot the connection](TROUBLESHOOTING.md) · [Protocol details](PROTOCOL.md) · [All guides](README.md)
