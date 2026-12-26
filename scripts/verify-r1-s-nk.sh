#!/usr/bin/env bash
# VXE R1 S NK (CID/MID 2,9, 0xFF05) verification for atk-control issue #36.
# Run once per link:
#   ./scripts/verify-r1-s-nk.sh cable
#   ./scripts/verify-r1-s-nk.sh receiver
set -u
LINK="${1:-mouse}"
LOG="atk-r1snk-${LINK}-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee "$LOG") 2>&1

# Native install: leave this alone.
# AppImage: if atkctl is not on PATH, the script uses ./atk-control-*.AppImage.
# Or set ATK_APPIMAGE=/path/to/atk-control-x.y.z-x86_64.AppImage.
# Flatpak (uncomment this if needed):
# atkctl() { flatpak run --command=atkctl io.github.atkcontrol.AtkControl "$@"; }
if [ -n "${ATK_APPIMAGE:-}" ]; then
  atkctl() { "$ATK_APPIMAGE" atkctl "$@"; }
elif ! command -v atkctl >/dev/null 2>&1; then
  for _img in atk-control-*.AppImage; do
    if [ -x "$_img" ]; then atkctl() { "$_img" atkctl "$@"; }; break; fi
  done
fi

step() { printf '\n================ %s ================\n' "$*"; }
run() { printf '\n$ '; printf '%q ' "$@"; printf '\n'; "$@"; printf '[exit %s]\n' "$?"; }
snap() {
  local f="$1" n
  for n in 1 2 3 4 5 6 7 8 9 10; do
    atkctl status --json > "$f" 2>/dev/null && return 0
    sleep 1
  done
  echo "ERROR: could not read status into $f; wake the mouse and check permissions."
  return 1
}
show() {
  python3 - "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
st = d.get("active_stage")
st = st + 1 if isinstance(st, int) else None
print(f"model={d.get('model_name')} cid={d.get('cid')} mid={d.get('mid')} protocol={d.get('protocol')} link={d.get('connection')}")
print(f"firmware={d.get('firmware')} dongle_fw={d.get('dongle_firmware')} support={d.get('support')}")
print(f"profile={d.get('profile')} stage={st}/{d.get('stage_count')} stages={d.get('stages')}")
print(f"polling={d.get('polling_rate')} dpi={d.get('dpi')}x{d.get('dpi_y')} lod_code={d.get('lod_code')} lod_mm={d.get('lod_mm')}")
print(f"debounce={d.get('debounce_ms')} sleep={d.get('sleep_seconds')} motion_sync={d.get('motion_sync')} ripple={d.get('ripple_control')} straight_line={d.get('straight_line')}")
btns = d.get("buttons") or []
print("buttons=" + " | ".join(f"{i+1}:{b.get('name')}={b.get('action_id') or b.get('action')!r}" for i, b in enumerate(btns)))
print("writable=" + ", ".join(k for k, v in sorted((d.get("feature_access") or {}).items()) if v == "writable"))
PY
}
check() {
  local f="$1"; shift
  python3 - "$f" "$@" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
def get(k):
    if k == "button4":
        bs = d.get("buttons") or []
        return bs[3].get("action_id") if len(bs) > 3 else None
    if k == "stage":
        s = d.get("active_stage")
        return s + 1 if isinstance(s, int) else None
    return d.get(k)
def norm(v):
    if isinstance(v, bool): return "1" if v else "0"
    if isinstance(v, float) and v.is_integer(): return str(int(v))
    if v is None: return ""
    return str(v)
for item in sys.argv[2:]:
    key, expected = item.split("=", 1)
    actual = get(key)
    ok = norm(actual) == norm(expected)
    print(f"{'PASS' if ok else 'FAIL'} {key}: got {actual!r}, expected {expected!r}")
PY
}
powercycle() {
  printf '\n>>> Power-cycle the %s now: unplug and replug the cable/receiver, or turn the mouse off and on.\n' "$LINK"
  read -r -p ">>> Wait for the mouse to wake, then press Enter... " _
}

step "Setup / read-only baseline ($LINK)"
run atkctl version
run atkctl scan
run atkctl caps
snap before.json || exit 1
show before.json
python3 - before.json <<'PY' || exit 1
import json, sys
d = json.load(open(sys.argv[1]))
if (d.get("cid"), d.get("mid")) != (2, 9) or d.get("protocol") != "v2":
    print(f"ERROR: got CID/MID {d.get('cid')}/{d.get('mid')} protocol {d.get('protocol')}; expected R1 S NK 2/9 on 0xFF05. Stopping before writes.")
    sys.exit(1)
print("Identity check: VXE R1 S NK (2,9), 0xFF05. OK")
PY

eval "$(python3 - before.json <<'PY'
import json, shlex, sys
d = json.load(open(sys.argv[1]))
def b(v): return "1" if v else "0"
lod = d.get("lod_mm")
if lod is None: lod = d.get("lod_code")
vals = {
    "ORIG_POLL": d.get("polling_rate"),
    "ORIG_DPI": d.get("dpi"),
    "ORIG_LOD": int(round(float(lod))) if lod is not None else "",
    "ORIG_DEB": d.get("debounce_ms"),
    "ORIG_SLEEP": d.get("sleep_seconds"),
    "ORIG_MS": b(d.get("motion_sync")),
    "ORIG_RIPPLE": b(d.get("ripple_control")),
    "ORIG_STRAIGHT": b(d.get("straight_line")),
    "ORIG_PROFILE": d.get("profile"),
    "ORIG_STAGE": (d.get("active_stage") or 0) + 1,
    "ORIG_STAGES": d.get("stage_count") or 0,
}
btns = d.get("buttons") or []
vals["ORIG_BTN"] = btns[3].get("action_id") if len(btns) > 3 else ""
for k, v in vals.items():
    print(f"{k}={shlex.quote('' if v is None else str(v))}")
PY
)"

for name in ORIG_POLL ORIG_DPI ORIG_LOD ORIG_DEB ORIG_SLEEP ORIG_MS ORIG_RIPPLE ORIG_STRAIGHT ORIG_PROFILE ORIG_STAGE; do
  if [ -z "${!name:-}" ]; then echo "ERROR: missing $name in status output"; exit 1; fi
done
if [ -z "${ORIG_BTN:-}" ]; then echo "ERROR: button 4 is not readable; send the baseline output above."; exit 1; fi

ALT_POLL=500; [ "$ORIG_POLL" = 500 ] && ALT_POLL=1000
ALT_DPI=1200; [ "$ORIG_DPI" = 1200 ] && ALT_DPI=1600
ALT_LOD=2; [ "$ORIG_LOD" = 2 ] && ALT_LOD=1
ALT_DEB=2; [ "$ORIG_DEB" = 2 ] && ALT_DEB=4
ALT_SLEEP=60; [ "$ORIG_SLEEP" = 60 ] && ALT_SLEEP=120
ALT_MS=$((1 - ORIG_MS)); ALT_RIPPLE=$((1 - ORIG_RIPPLE)); ALT_STRAIGHT=$((1 - ORIG_STRAIGHT))
if [ "$ORIG_BTN" = forward ]; then ALT_BTN=back; else ALT_BTN=forward; fi
onoff() { [ "$1" = 1 ] && echo on || echo off; }

step "Set alternate values (expect immediate readback)"
run atkctl polling "$ALT_POLL"
run atkctl dpi "$ALT_DPI"
run atkctl lod "$ALT_LOD"
run atkctl debounce "$ALT_DEB"
run atkctl sleep "$ALT_SLEEP"
run atkctl motion-sync "$(onoff "$ALT_MS")"
run atkctl ripple "$(onoff "$ALT_RIPPLE")"
run atkctl straight-line "$(onoff "$ALT_STRAIGHT")"
run atkctl button 4 "$ALT_BTN"
snap after_write.json && {
  show after_write.json
  check after_write.json polling_rate="$ALT_POLL" dpi="$ALT_DPI" lod_mm="$ALT_LOD" \
    debounce_ms="$ALT_DEB" sleep_seconds="$ALT_SLEEP" motion_sync="$ALT_MS" \
    ripple_control="$ALT_RIPPLE" straight_line="$ALT_STRAIGHT" button4="$ALT_BTN"
}

powercycle
step "After power cycle: alternate values should persist"
snap after_cycle.json && {
  show after_cycle.json
  check after_cycle.json polling_rate="$ALT_POLL" dpi="$ALT_DPI" lod_mm="$ALT_LOD" \
    debounce_ms="$ALT_DEB" sleep_seconds="$ALT_SLEEP" motion_sync="$ALT_MS" \
    ripple_control="$ALT_RIPPLE" straight_line="$ALT_STRAIGHT" button4="$ALT_BTN"
}

step "Restore original values"
run atkctl polling "$ORIG_POLL"
run atkctl dpi "$ORIG_DPI"
run atkctl lod "$ORIG_LOD"
run atkctl debounce "$ORIG_DEB"
run atkctl sleep "$ORIG_SLEEP"
run atkctl motion-sync "$(onoff "$ORIG_MS")"
run atkctl ripple "$(onoff "$ORIG_RIPPLE")"
run atkctl straight-line "$(onoff "$ORIG_STRAIGHT")"
run atkctl button 4 "$ORIG_BTN"
snap after_restore.json && {
  show after_restore.json
  check after_restore.json polling_rate="$ORIG_POLL" dpi="$ORIG_DPI" lod_mm="$ORIG_LOD" \
    debounce_ms="$ORIG_DEB" sleep_seconds="$ORIG_SLEEP" motion_sync="$ORIG_MS" \
    ripple_control="$ORIG_RIPPLE" straight_line="$ORIG_STRAIGHT" button4="$ORIG_BTN"
}

powercycle
step "After power cycle: original values should be restored"
snap after_restore_cycle.json && {
  show after_restore_cycle.json
  check after_restore_cycle.json polling_rate="$ORIG_POLL" dpi="$ORIG_DPI" lod_mm="$ORIG_LOD" \
    debounce_ms="$ORIG_DEB" sleep_seconds="$ORIG_SLEEP" motion_sync="$ORIG_MS" \
    ripple_control="$ORIG_RIPPLE" straight_line="$ORIG_STRAIGHT" button4="$ORIG_BTN"
}

step "Profile switch test"
ALT_PROFILE=2; [ "$ORIG_PROFILE" = 2 ] && ALT_PROFILE=1
run atkctl profile "$ALT_PROFILE"
snap profile_set.json && { show profile_set.json; check profile_set.json profile="$ALT_PROFILE"; }
powercycle
step "After power cycle: profile should persist"
snap profile_cycle.json && { show profile_cycle.json; check profile_cycle.json profile="$ALT_PROFILE"; }
run atkctl profile "$ORIG_PROFILE"
snap profile_back.json && { show profile_back.json; check profile_back.json profile="$ORIG_PROFILE"; }
powercycle
step "After power cycle: original profile should be restored"
snap profile_back_cycle.json && { show profile_back_cycle.json; check profile_back_cycle.json profile="$ORIG_PROFILE"; }

if [ "${ORIG_STAGES:-0}" -ge 2 ]; then
  step "Active DPI stage switch test"
  ALT_STAGE=2; [ "$ORIG_STAGE" = 2 ] && ALT_STAGE=1
  run atkctl stage "$ALT_STAGE"
  snap stage_set.json && { show stage_set.json; check stage_set.json stage="$ALT_STAGE"; }
  powercycle
  step "After power cycle: active stage should persist"
  snap stage_cycle.json && { show stage_cycle.json; check stage_cycle.json stage="$ALT_STAGE"; }
  run atkctl stage "$ORIG_STAGE"
  snap stage_back.json && { show stage_back.json; check stage_back.json stage="$ORIG_STAGE"; }
  powercycle
  step "After power cycle: original active stage should be restored"
  snap stage_back_cycle.json && { show stage_back_cycle.json; check stage_back_cycle.json stage="$ORIG_STAGE"; }
else
  step "Active DPI stage switch test skipped (only $ORIG_STAGES stage reported)"
fi

step "DONE ($LINK)"
echo "Log saved to: $LOG"
echo "Please paste or attach this log, and do the same run for the other link."
