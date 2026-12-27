# Implementation plan for DeepSeek

[UX and scope](README.md) · [Detection research](detection.md)

## Reuse device detection

Consume the worker’s current state and resolved capabilities together. Use
`state.can_write("profile")` for switching and the existing feature access,
reasons, allowed values and editors for settings. Never add a second model
table to the page. Keep profile names and game links local to the enrolled
mouse. The only additional classification is storage scope. A writable
setting may be shared or unverified. Only verified per-slot fields belong in
the list of expected changes. Keep shared settings in their normal editors.

On reconnect, firmware or receiver change, invalidate stale previews and
pending actions. Rebuild from the next complete snapshot and recheck in the
worker immediately before dispatch. Never silently substitute a rate or
clamp a saved setting. The [demo formatter](profile_view.py) selects fictional
examples for two fixtures and must never supply values to the controller.

## Start with the smallest reliable action

[Controller.set_polling](../../../atk_control/controller.py) on Compx V1
writes an EEPROM field and checks the returned rate. The normal
[worker](../../../atk_control/worker.py) then commits the edit. A V1 commit
can switch away and back to flush the working bank. Applying and restoring
a rate this way can mean two edits and four additional bank switches in one
session. There is no measured endurance figure here. Avoid unnecessary writes
and never assume a transient, RAM-only rate command exists.

Prefer a preconfigured **onboard profile** for the first pilot. One verified
switch on entry, one on exit, no bulk settings copy. A switch can change DPI,
button bindings, sensor mode and other settings. Show this before opt-in.
Do not visit every profile in the background to learn its contents. Show an
unread bank by name and number only. Confirm the target's actual settings after the
switch. First verify that polling actually differs between banks on the
pilot mouse. A shared rate would defeat the battery use case.

Treat **rate only** as a separate action for people who want unchanged DPI
and buttons. V2 uses a distinct set-rate path. Validate each model, firmware
and link separately, including persistence and restoration. Preserve the
existing save policy until there is evidence for a safe alternative.
Never bounce banks on focus changes. Avoid writes when the target is current.

## Small, event-driven architecture

| Location | Responsibility |
|---|---|
| [config.py](../../../atk_control/config.py) | Versioned optional preference per enrolled device. Default off. Validate action and target against a live snapshot. |
| New `game_session.py` | Small pure state machine with a monotonic clock, no GTK or HID. Inputs are intent, observations and worker results. Outputs are timers, status and guarded operations. |
| [app.py](../../../atk_control/app.py) | Own the GLib/Gio subscription while opted in. Share one session with window and tray. Dispose handlers and timers on disable or shutdown. |
| [worker.py](../../../atk_control/worker.py) | Single device owner. Serialize with manual edits. Capture fresh baseline and verify target in the worker. Return a typed outcome with session ID, confirmed state and persistence result. |
| [capabilities.py](../../../atk_control/capabilities.py) | Reuse profile and polling permissions, receiver limits and read-only restrictions. Gate automation separately by tested action. |
| [ui.py](../../../atk_control/ui.py) and [tray.py](../../../atk_control/tray.py) | Display state, explicit user intent, setup help and accessible recovery. No hardware calls or independent decisions. |

No new mandatory package, periodic discovery task, host daemon or process
inventory. Use asynchronous proxy construction in production. Connect before
reading initial state. A missing or invalidated value means unknown. Treat a
portal restart as loss of confidence. Do not count an initial true at startup
as a fresh start. Ask to join or wait for the next rising edge. Never infer
that GameMode is installed merely from a false property. The [observer](observe.py)
is a terminal probe, not a GTK implementation.

## Named slots first

Make this independently usable with automatic detection disabled. Extend
Device → Onboard profiles while retaining the existing guarded switch action.
Keep rename separate so editing any slot never activates it. Save names
atomically in local user configuration keyed by enrollment and slot number.
No config migration should be required to retain Profile N defaults.
Ambiguous device identity must never inherit another mouse’s names or links.
Offer explicit enrollment when the app cannot distinguish two identical mice.

Use one formatter for Device, Overview, sidebar, Game Profiles, confirmation
dialogs, tray and human-readable CLI output. Keep numeric CLI selectors,
machine output, D-Bus item IDs and worker commands stable. Invalidate the
tray menu cache after a rename even when telemetry has not changed. Avoid
leaking personal names into exported diagnostics. Display labels as plain text
and handle menu mnemonic escaping. Ellipsize long labels with accessible
full names. Validate normalized values, collisions and reset behavior as
demonstrated in [the study](aliases.py). Validate loaded configuration too.

Test restart, cancel, save failure, malformed config, two identical mice,
firmware changes, missing profiles, Unicode, switching and renaming during a
session. Assert zero HID requests for alias edits and unchanged linked slot
IDs. The [mock tray](device.png) is a visual reference only.

## Profile and title contract

Use a local alias per enrolled mouse and bank. Model an assignment as
(provider, installation, title ID) → (device enrollment, bank). Store
a user-facing name and optional artwork separately. Map multiple titles to
one bank and allow one destination per game per mouse. Changing an alias
must not break links. See the [launcher guide](library.md).

Keep existing settings pages authoritative. Label fields as per-bank only
after testing independent values in two banks for that exact hardware.
Track evidence across switch, reconnect and power cycle with explicit owner
consent. Never apply a snapshot wholesale when a title starts. A local
library of more presets than hardware slots can be a future explicit
**Copy to mouse** workflow with a diff, backup and safe rollback boundaries.
Do not silently overwrite an occupied slot, reset buttons or mix partial
software overlays and bank switches in the initial implementation.

**No launch commands, helpers or launcher edits.** The [bus ownership
experiment](lease.py) remains as historical evidence. It requires launcher
integration, so its setup cost disqualifies it from the product plan.
Treat metadata, live suggestions and verified switches as separate layers.
For a manual game, make the named profile accessible immediately, even if no
file was selected. A click switches the profile, never launches a program.
A shared signal cannot select a per-title exception. Conflicts require user
choice. Do not store launch commands in config or expose external HID actions.

## Intent and persistence

Proposed local preference example for one enrolled device:

```json
{"version": 1, "trigger": "manual", "action": "profile", "target": 2}
```

Bind the rule to a stable local device identity plus protocol, CID/MID and
link. Scope identifiers locally. Exclude pairing identifiers and game names
from diagnostics by default. A model, PID, hidraw path or last-selected
mouse alone cannot distinguish two identical units. If identity is weak,
require explicit arming for the current connection and disarm on reconnect.
Validate again after firmware or receiver changes. Never follow the worker's
automatic fallback to a different mouse.

A session stores its generation, starting bank, observed rate if relevant,
requested target, confirmed applied value, source and ID. Keep a small atomic,
private recovery record before changing hardware. If it cannot be written,
do not start unattended automation. On crash or unclean exit, show the last
known baseline, inspect fresh state and ask before restoring. Never replay an
old mutation on launch. Remove resolved records. Store no process history.

## State transitions

The [executable intent model](session_policy.py) uses a synthetic monotonic
clock. Its [tests](test_policy.py) cover startup, debounce, handoff, invalid
signals, cancellation and repeated sessions. It has **no hardware ownership**.
START and END are requests only. The worker acknowledges actual completion
separately. An interrupted, failed or denied start must disarm pending return.
Do not treat the intent model as a complete worker implementation.

Use one source adapter at a time. Each provides the same tri-state observation
and a disposable subscription. Use one outstanding GLib timeout at most.
Recheck the current source, epoch, device and deadline before acting.
Set deadlines with a monotonic clock. Cap failed attempts and oscillation,
surface repeated failures and pause until the user explicitly resumes.

1. **Off → ready.** User explicitly chooses the device, trigger and target.
   Observe only while enabled. Manual mode needs no D-Bus subscription.
2. **Ready → starting.** Accept an explicit manual start or stable rising
   edge. Try 1 second on and 5 seconds off as initial debounce values.
   Manual intent is immediate. Cancel a pending timer on reversal. Repeated
   identical signals do nothing. These are one-shot timers.
3. **Starting → active.** Require a clean edit queue, current generation,
   supported awake target, same pairing and fresh confirmed baseline.
   Recheck permission, effective bank count, link and selected target.
   Decline if an edit or save is in flight. Set a unique session ID.
   A no-op takes no ownership and schedules no restore. Otherwise enqueue
   once, and mark active only after confirmed readback.
4. **Active → ending.** Keep active through Alt+Tab. Manual profile or
   conflicting setting edits cancel automation and invalidate its queued
   requests before the edit. Do not undo the user's choice. Explicit End
   early is different, it requests a guarded return, then suppresses
   reactivation until the signal goes inactive. An exit arriving mid-write
   must await its outcome. Never race two commands.
5. **Ending → ready.** Restore exactly once only if the current identity,
   generation, profile and controlled value still match our confirmed result.
   Re-read on the worker immediately before dispatch. Validate the baseline
   against today's permissions and link. If the user has already reverted,
   finish without writing. Otherwise confirm the restoration. A changed
   target, sleeping mouse, uncertain save or failed read leaves a visible
   review action. No automatic retries of writes.
6. **Interrupted.** Portal owner loss, device loss, suspend and ambiguous
   identity invalidate timers and ownership. Do not interpret uncertainty
   as an exit. Hold the recovery record and prompt on fresh evidence.
   Normal disable or quit during an owned session should offer a guarded
   return first. The current app stops the worker in `_quit`, so handle
   pending return before that point with bounded waiting and no GTK blocking.
   Forced shutdown or process death cannot guarantee restoration.

Use the existing `RequestGuard`, `_switch_profile`, `_verified_refresh` and
`_commit_segment` logic. Add operation provenance and a per-request result.
A generic state refresh or success toast is insufficient proof of ownership.
Invalidate guards on session cancellation as well as target changes. Respect
`StaleSession`, `PersistenceUncertain` and the current device lock. Do not
spawn `atkctl` from the GUI, call setters from D-Bus callbacks, or implement
an independent HID writer. A CLI in another process can contend for the lock.

## Delivery and acceptance

**First PR — detection and simulation only.** Implement a Game Profiles sidebar page with a Beta badge,
manual linking, local icons, previews and optional GameMode observation.
Keep the exact hold probe diagnostic. Start off and do not mutate hardware.
Use a fake clock and a private bus with a simulated service. Confirm unrelated
processes are never read and no new periodic timers appear. Test packaged
Flatpak and native observers. Keep developer tools under docs out of runtime
imports. Do not add a mandatory dependency. See [lab evidence](lab.md).

**Second PR — onboard profile pilot.** Start with the owner's MAD R+ on its
known receiver after explicit approval for each physical test plan. Record
the original profile and settings. Verify one switch and restoration with
full state readback and confirm buttons remain usable. Do not edit a spare
bank without approval. Require matching evidence before expanding eligibility.
Keep normal manual configuration unchanged. Add rate-only later if justified.

**Later — title automation.** Require independently validated title and exit
evidence for each launcher. Until then use manual or confirmed switching.
Avoid a general rules engine. See [launcher design](detection.md).

| Test | Acceptance condition |
|---|---|
| Off, unsupported or manual-only | No portal subscription when unnecessary, no background profile or rate traffic |
| Rapid starts, duplicate events, two registered games, Alt+Tab | At most one entry and one final return, no focus-triggered operations |
| Existing target, launch cancelled during debounce | Zero setting writes |
| Profile edited manually, pending edits, receiver swap, same model replacement | No stale mutation or surprise restoration |
| Exit during start, quit, unplug, sleep, service restart, failed save | No blind second write, precise visible outcome, recovery available |
| 1K receiver, unknown bank count, read-only model, unverified rate | Invalid targets unavailable, controller rejects forged requests |
| Steam Linux and Proton, Lutris, Heroic, native game, non-game request | Record observed rising and falling edges, launcher lingering and false positives |
| Native and Flatpak observers × host and sandboxed games | Test each combination with GameMode present, absent and unreachable. Manual fallback stays accessible |
| Performance comparison to 0.10.0 | Measure idle CPU, PSS, wakeups and HID counts with feature off and armed. No periodic detector reads, no accumulating sources after 100 cycles |

**Release criterion.** Publish the supported combinations and recovery limits.
Retain the manual path even if automatic detection works on the developer's
desktop. Do not promise all Steam games, universal Wayland focus detection,
guaranteed restoration after a crash or a specific battery-life improvement.
