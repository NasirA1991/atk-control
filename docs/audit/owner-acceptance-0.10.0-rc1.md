# ATK Control 0.10.0-rc1 — owner acceptance

This 10–15 minute checklist is for the owner's personal evaluation. The
candidate reads the mouse but does not change it unless you choose a write
check. No automated mouse writes are part of this pass.

The candidate checkout is `/home/nasir/Projects/atk-0.10.0-rc1`. The installed
stable application is the older `/usr/bin/atk-control`; it is not replaced.
The candidate footer reads **v0.10.0**.

## Start the candidate

Use the isolated preferences directory for initial testing:

```bash
cd /home/nasir/Projects/atk-0.10.0-rc1
XDG_CONFIG_HOME=/tmp/atk-control-0.10.0-rc1-config ./atk-control
```

Demo mode:

```bash
cd /home/nasir/Projects/atk-0.10.0-rc1
XDG_CONFIG_HOME=/tmp/atk-control-0.10.0-rc1-config ./atk-control --demo
```

The candidate AppImage is:

```text
/home/nasir/Projects/atk-0.10.0-rc1/dist/atk-control-0.10.0-x86_64.AppImage
```

To try a copy of your real preferences without overwriting them:

```bash
rm -rf /tmp/atk-control-0.10.0-rc1-config
mkdir -p /tmp/atk-control-0.10.0-rc1-config
if [ -d "$HOME/.config/atk-control" ]; then
  cp -a "$HOME/.config/atk-control" /tmp/atk-control-0.10.0-rc1-config/
fi
cd /home/nasir/Projects/atk-0.10.0-rc1
XDG_CONFIG_HOME=/tmp/atk-control-0.10.0-rc1-config ./atk-control
```

Before launching, make sure no other ATK Control process is running. If you
need to return to the stable client, close the candidate, then use the
Applications menu or run the installed wrapper from outside the checkout:

```bash
cd /tmp && /usr/bin/atk-control
```

Running `/usr/bin/atk-control` from inside the candidate checkout can import
the local candidate source, so use the menu or `cd /tmp` when checking the
stable version.

## Read-only checks (no mouse changes)

- [ ] The window opens; the footer reads **v0.10.0** and the header shows the
      expected mouse and link (`MAD R+` / `8K LINK`).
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
      style or profile.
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

- [ ] Sensor sampling mode: switch Basic → Competitive (or Competitive →
      Basic) once, confirm the app reports success, then switch back. Watch
      for any save/error message and note the exact text if one appears.
- [ ] Change one harmless setting (for example polling rate 8000 → 4000 Hz),
      confirm the app reports it saved, then restore it.
- [ ] Power-cycle the mouse after a deliberate change, confirm the new value
      persists, then restore your original value and confirm again.
- [ ] Close and restart the app after a setting change; verify it reads the
      same values from the mouse.

The first write check is the one relevant to issue #29's intermittent
sensor-mode report. The issue can remain open until the contributor retests
with the owner; do not change settings you do not want to restore.

## Report back

Please note anything that looked stale, surprising or inconsistent, and
include the exact message if an operation failed. If a write fails, restore the
original value when the app allows it and report whether the restore survived
a restart.
