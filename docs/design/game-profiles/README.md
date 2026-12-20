# Game profiles for ATK Control

Design study for 0.10.0 (`6389c71`) · December 2026 · No changes to the shipping client

**One gaming preset per mouse. One selected trigger. A manual switch that always
remains accessible.** Start with existing onboard profiles. Give users who already
have working game integrations a way to reuse them. Keep detection off by default.

[Detection and distribution matrix](detection.md) · [Backend handoff for DeepSeek](implementation.md) · [Experiments and reproduction](lab.md) · [Try the prototype](#try-the-prototype)

## What the user does

1. Open **Preferences → Game profiles**. Choose an existing gaming profile. Show
   the current profile alongside the destination. Never cycle banks to populate a preview.
2. Pick how to start. For selected native games, add a launcher prefix. If games
   already request GameMode, choose that signal once. A compatible
   game-performance wrapper is another optional route. No integration required
   for manual sessions.
3. Test one launch and exit with writes disabled. Show whether the signal really
   arrived. Enable automatic switching explicitly for this mouse only.
4. Play. Alt+Tab, a second game using the same trigger and a launcher splash
   screen should not cause repeated writes. On final exit, check that the same
   mouse still has the setting the app applied before returning to the original.
   A manual edit takes priority.

## Interface

Use one Preferences row with a summary such as **Manual · Profile 2** and
a back-navigable subpage. Leave sensor tuning on Performance. Add one dynamic
tray item, **Start gaming** or **End gaming**, and the same action in the
window for desktops without tray support. Keep the existing battery icon.

![Desktop and gaming profiles side by side in the GTK prototype](desktop.png)

The first run uses Manual. The screenshot illustrates a configured user.
Only show the current device's permitted targets. Switching profiles can
also change DPI, buttons or lighting. If there is no tested action, explain
why and keep simulation available. No automatic max polling rate.

### Pick a method

![GTK dialog for manual, selected games, GameMode or a supported performance wrapper](methods.png)

The prototype shows all methods for review. In production show Manual first,
then only plausible methods, with **More options** for setup and unavailable
reasons. Do not imply that an installed executable or a false portal property
means detection works. A user on any distribution can use any proven route.
Do not require the user to pick a distro, compositor or Proton version.

| Method | Setup after selection |
|---|---|
| Manual | Keep the window or tray running. No discovery. |
| Selected games | Choose Steam, Lutris, Heroic or Other. Show one copyable prefix for the installed helper and a **Test launch** action. Preserve existing arguments. |
| GameMode | Show the live portal state and an expandable launcher guide. Explain that non-games can also request it. |
| game-performance | Require matching holds and an explicit shared-computer warning. Keep advanced until session attribution is solved. |

### During a session

![Gaming rate active in a dry run with 1000 Hz restoration target](playing.png)

This illustrates the **later, rate-only** action. Use the desktop rate
observed at entry rather than forcing a second permanent setting. A player
could use 1,000 Hz for ordinary work and 4,000 Hz only during play. Potential
savings depend on time below the previous always-on rate. No battery-life
or latency benefit has been measured.

Keep the simulation separate from the real **Test launch** inspector.
Use a single status line progressing from *Waiting for launch* to
*Detected · close the game* to *Exit detected*. No HID on that path.
If detection fails, show *No signal received. Try manual mode or change
your launcher setup.* Never silently enable a different trigger.

When live, replace test controls with **End early** and a short status.
On ambiguous restoration, show **Check your mouse** with original and
current values. Do not claim success from an unverified request. Include
text for every state, announce changes to assistive technology, support
keyboard navigation, and test small screens, light/dark themes and scaling.

## Try the prototype

From the repository root with the normal GTK development dependencies:

```bash
python3 docs/design/game-profiles/preview.py
```

Click **Selected games** to change the source. Choose a profile or rate
and try **Start test → End test**. The simulated MAD R+ and launcher help
live only in this design tool. It reuses the app window, temporary gallery
preferences and DemoWorker. It neither monitors games nor controls hardware.
The surrounding navigation is decorative. Add `--capture` to regenerate
the screenshots on a graphical desktop.

## Release boundary

This branch is a research handoff. It includes runnable, separate signal
probes and tests. It does not install a launcher helper or export an API.
The only physical host tested here was CachyOS with KDE Wayland. The
cross-distribution matrix is a validation plan, not a certification list.
