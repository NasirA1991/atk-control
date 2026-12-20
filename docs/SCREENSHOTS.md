# Screenshots

These 0.10 screenshots use the GTK client with demo data and show the real
0.10.0 version in the footer. The tray chooser shows one 32 px preview per
style at a 76% sample; the renderer tests cover the other battery states. The
feature readback example uses synthetic F1 V3 Ultimate+ values to show the
experimental rows. The gallery can be refreshed with
`python3 scripts/generate_screenshots.py` from a checkout at the release
version.

| Overview | Experimental readings |
| --- | --- |
| ![Overview](screenshots/overview.png) | ![F1 V3 Ultimate+](screenshots/feature-readback.png) |
| **Device** | **Buttons** |
| <img src="screenshots/device.png" width="430" alt="Device page showing capabilities, profiles and report actions"> | <img src="screenshots/buttons.png" width="430" alt="Buttons page with button assignments"> |
| **Performance** | **DPI** |
| <img src="screenshots/performance.png" width="430" alt="Performance page with polling, wireless range and sensor options"> | <img src="screenshots/dpi.png" width="430" alt="DPI page with stages and resolution"> |
| **Preferences** | **Waiting for a mouse** |
| <img src="screenshots/preferences.png" width="430" alt="Preferences page with a compact tray icon selector, monochrome appearance settings, startup controls and low-battery settings"> | <img src="screenshots/no-mouse.png" width="430" alt="Connect your ATK/VXE mouse screen with retry, save support report and request support buttons"> |
| **Lighting** | **Tray styles** |
| <img src="screenshots/lighting.png" width="430" alt="Lighting page with DPI indicator controls"> | <img src="screenshots/tray-styles.png" width="430" alt="Fifteen tray styles including hex, bars, percentage, signature and capsule gauges"> |

<sub>Demo data; labels and controls vary by model and firmware. The tray item stays available while waiting for a mouse.</sub>

**Ultra Long Range Mode**

<img src="screenshots/ultra-long-range.png" width="640" alt="Performance page showing the Wireless card and Ultra Long Range Mode switch enabled">

The read-only hardware check and owner-approved write/readback test are in the
[implementation and hardware verification report](audit/ultra-long-range-hardware.md).

**Tray chooser**

<img src="screenshots/tray-chooser.png" width="520" alt="Tray icon chooser with a 32-pixel preview and checkmark for each of fifteen styles">
