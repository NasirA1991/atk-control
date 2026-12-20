# Receiver safety review before 0.10

Reviewed `85bbf90` against `ba24bf1`. Keep the improved profile checks and save recovery. Hold the release until the receiver cases below are covered. All experiments used fake transports. They demonstrate software behavior under an injected identity change. They do not measure how often a physical receiver can change pairing in this interval.

## High priority – a write can reach a different paired mouse

In [the controller](../../atk_control/controller.py), `_check_target` reads identity and then profile. If the receiver switches to another model with the same active bank during that second read, both checks pass. I observed a Compx EEPROM write and a Bitmouse rate command after changing the fake identity. Both setters reported success.

The Compx save path has a related gap. Its wrapper skips the profile check. A change during the first profile read allows the temporary switch at line 1123 before the mismatch is detected. A change during the temporary bank read allows the return switch at line 1132 and the call reports success. Recovery at line 1148 follows the same read order.

Recheck receiver identity after reading the bank and before each switch, including recovery. Reject a missing or changed identity, clear cached permissions and require a fresh snapshot. Cover the initial switch, return, retry and post-save confirmation. Measure added requests on real receivers. Separate HID requests cannot provide an atomic guarantee, and identical CID/MID pairs cannot distinguish two physical units of the same model.

## Medium priority – live status can describe the previous mouse

With a different identity on the same profile, both live paths return the earlier model with polling still marked writable. An ordinary later edit checks identity again. The stale display by itself does not establish a bypass of that check. Invalidate mixed reads and refresh the device before publishing new permissions. Check full reads for the same issue.

## Reproduce without hardware

Run from the reviewed checkout. The test fixture constructs only fake transports. The output records commands sent after the identity changes.

```bash
PYTHONPATH=tests python3 - <<'PY'
from unittest.mock import Mock
from test_capabilities import session
from atk_control.controller import StaleSession

def exercise(family, action, switch_at):
    ctl = session(family)
    ctl.read_full()
    t = ctl.transport
    read = t.read_profile if family == "v1" else t.read_config
    write = "set_profile" if action == "save" else (
        "write_eeprom" if family == "v1" else "set_rate")
    spy = Mock(wraps=getattr(t, write))
    setattr(t, write, spy)
    def change():
        value = read()
        if hook.call_count == switch_at:
            t.read_identity = Mock(return_value=(9, 9))
            spy.reset_mock()
        return value
    hook = Mock(side_effect=change)
    setattr(t, "read_profile" if family == "v1" else "read_config", hook)
    try:
        if action == "save":
            ctl.commit_settings()
        else:
            ctl.set_polling(500)
    except StaleSession:
        print("stale session")
    print(family, action, switch_at, spy.call_args_list)

for family in ("v1", "v2"):
    exercise(family, "rate", 1)
    ctl = session(family)
    ctl.read_full()
    ctl.transport.read_identity = Mock(return_value=(9, 9))
    state = ctl.read_live()
    print("live", family, state.cid, state.mid, state.can_write("polling"))
for n in (1, 2):
    exercise("v1", "save", n)
PY
```

## Integration checks

All 412 unit tests passed, including the 12 added by the hardware-safety review. GTK smoke tests passed on Wayland and X11. Ruff, mypy, version consistency, device list generation and local documentation checks passed. No hardware settings were changed. The consumer guides and gallery are integrated here. The [previous review](hardware-safety-review-0.10.md) lists outstanding owner evidence and latency checks.
