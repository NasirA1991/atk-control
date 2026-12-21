# ATK Control 0.10.0-rc1 — owner acceptance

This 10–15 minute checklist is for the owner's personal evaluation. The
candidate reads the mouse but does not change it unless you choose a write
check. No automated mouse writes are part of this pass.

## Start the candidate

Close any running ATK Control instance first. From the root of the candidate
checkout, create a fresh preferences directory for this test. Reuse it in
the same terminal when checking whether preferences survive a restart.

```bash
test_config="$(mktemp -d)" || exit 1
XDG_CONFIG_HOME="$test_config" ./atk-control
```

For demo mode, run `XDG_CONFIG_HOME="$test_config" ./atk-control --demo`.
For this historical candidate, set `version=0.10.0`. If you built the AppImage locally, run
`XDG_CONFIG_HOME="$test_config" ./dist/atk-control-${version}-x86_64.AppImage`.

To try a copy of your current preferences, close the candidate first.

```bash
test_config="$(mktemp -d)" || exit 1
prefs="${XDG_CONFIG_HOME:-$HOME/.config}/atk-control"
if [ -d "$prefs" ]; then
  cp -aL "$prefs" "$test_config/"
fi
XDG_CONFIG_HOME="$test_config" ./atk-control
```

To return to the installed client, close the candidate and launch ATK Control
from the Applications menu or from outside the checkout. Running the installed
wrapper inside the checkout can import the local candidate source.

## Read-only checks (no mouse changes)

- [ ] The window opens; the footer reads **v0.10.0** and the header shows the
      expected mouse and link for your hardware.
- [ ] The connected mouse and receiver are detected with the expected firmware.
- [ ] Battery percentage and charging state are shown; the battery rail and
      sidebar agree.
- [ ] The Overview shows the current DPI, polling rate and onboard profile.
- [ ] Device lists the expected model, sensor, link, profile and feature
      availability. No controls look misleadingly writable or unavailable.
- [ ] DPI shows the expected stage count and values.
- [ ] Buttons shows the expected assignments, including any custom entries.
- [ ] Performance shows the current sensor mode and available controls.
- [ ] Lighting shows the expected DPI indicator and stage-colour controls.
- [ ] Preferences opens, all controls are readable, and the tray selector
      describes the current style.
- [ ] Change the tray style in Preferences; the tray icon changes immediately.
      Try one monochrome mode, then return to Colour.
- [ ] Open the tray menu; use it to show the window and switch back to a known
      tray style. Leave the onboard profile unchanged.
- [ ] Close and reopen the window; the same page, selected mouse and preferences
      appear. Verify the footer still says **v0.10.0**.
- [ ] Change a harmless preference (for example the live refresh interval),
      restart, and confirm it persists.
- [ ] Disconnect the receiver/mouse; the no-mouse screen appears. Reconnect and
      confirm detection recovers without restarting the app.
- [ ] Let the mouse sleep or move it out of range, then wake it; the app
      recovers and does not show a stale profile.

## Optional write checks

Only do these if you want to test hardware writes. Record the original values
first, use one control at a time, and restore them afterward.

- [ ] If supported, switch onboard profiles once, verify the active profile,
      then return to the original profile.
- [ ] Sensor sampling mode: switch Basic → Competitive (or Competitive →
      Basic) once, confirm the app reports success, then switch back. Watch
      for any save/error message and note the exact text if one appears.
- [ ] Change one harmless setting (for example polling rate 8000 → 4000 Hz),
      confirm the app reports it saved, then restore it.
- [ ] Power-cycle the mouse after a deliberate change, confirm the new value
      persists, then restore your original value and confirm again.
- [ ] Close and restart the app after a setting change; verify it reads the
      same values from the mouse.

The sensor sampling check covers the intermittent error in issue #29. Keep
the issue open until the reporter retests on the affected VXE R1 SE+ (2,32).

## Report back

Please note anything that looked stale, surprising or inconsistent, and
include the exact message if an operation failed. If a write fails, restore the
original value when the app allows it and report whether the restore survived
a restart.
