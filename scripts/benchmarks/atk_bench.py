#!/usr/bin/env python3
"""Reproducible ATK Control performance benchmark suite.

The quick suite exercises the native source client.  The comprehensive suite
adds AppImage/Flatpak comparisons, tray-only runs, idle/resource sampling,
shutdown, deterministic HID polling measurements and an optional long UI
stability run.  All GUI runs use isolated preferences and a private D-Bus
session; no physical mouse is modified.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from _common import (
    APP_ID,
    APP_TITLE_PREFIX,
    REPO_ROOT,
    LogCollector,
    PrivateSession,
    ProcessMonitor,
    X11WindowWatcher,
    find_flatpak_app_pid,
    flatten_numeric,
    lock_holder_count,
    machine_info,
    make_scratch,
    remove_tree,
    software_info,
    stats_of,
    stop_process_tree,
    summarize_samples,
    utc_now,
    write_json,
)

QUICK_STARTUP_RUNS = 3
QUICK_IDLE_SECONDS = 15.0
QUICK_UI_SECONDS = 20.0
QUICK_SETTLE_SECONDS = 5.0
QUICK_POST_READY_SECONDS = 5.0
COMPREHENSIVE_IDLE_SECONDS = 60.0
COMPREHENSIVE_LONG_RUN_SECONDS = 1800.0


@dataclass(frozen=True)
class Variant:
    name: str
    kind: str
    appimage: Path | None = None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _summarize_runs(runs: list[dict[str, Any]], field: str) -> dict[str, Any]:
    return stats_of(run.get(field) for run in runs)


def _find_pid(variant: Variant, proc: subprocess.Popen, timeout: float = 5.0) -> int | None:
    if variant.kind != "flatpak":
        return proc.pid
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pid = find_flatpak_app_pid(proc.pid)
        if pid is not None:
            return pid
        time.sleep(0.01)
    return None


class Suite:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.mode = args.command
        self.scratch = make_scratch("atk-control-bench-")
        self.output_dir = Path(args.output_dir).expanduser().resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.json_path = self.output_dir / f"{self.mode}.json"
        self.csv_path = self.output_dir / f"{self.mode}-timeline.csv"
        self.session = PrivateSession()
        self.x11 = X11WindowWatcher()
        self.flatpak_id = getattr(args, "flatpak_id", APP_ID)
        self.variants = self._build_variants()
        self.lock_holders = lock_holder_count()
        self.results: dict[str, Any] = {
            "schema_version": 1,
            "suite": self.mode,
            "generated_at": utc_now(),
            "completed": False,
            "environment": {},
            "variants": {},
            "scenarios": {},
            "unavailable": {},
            "notes": [],
        }
        self.timeline: list[dict[str, Any]] = []

    def _build_variants(self) -> list[Variant]:
        variants = [Variant("source", "source")]
        if self.mode == "quick":
            return variants
        if getattr(self.args, "appimage", None):
            appimage = Path(self.args.appimage).expanduser().resolve()
            variants.append(Variant("appimage", "appimage", appimage))
        if getattr(self.args, "flatpak", False):
            variants.append(Variant("flatpak", "flatpak"))
        return variants

    # -- metadata ---------------------------------------------------------
    def _variant_info(self) -> dict[str, Any]:
        info: dict[str, Any] = {}
        for variant in self.variants:
            if variant.kind == "source":
                info[variant.name] = {
                    "kind": "source checkout",
                    "version": software_info().get("app_version"),
                }
            elif variant.kind == "appimage":
                assert variant.appimage is not None
                info[variant.name] = {
                    "kind": "official release AppImage",
                    "file": variant.appimage.name,
                    "sha256": _sha256(variant.appimage),
                }
            else:
                info[variant.name] = {
                    "kind": "official Flatpak application",
                    "application_id": self.flatpak_id,
                    "isolated_installation": bool(getattr(self.args, "flatpak_home", None)),
                }
        return info

    def _prepare_results(self) -> None:
        software = software_info()
        self.results["environment"] = {
            "machine": machine_info(),
            "software": software,
            "run_at_utc": utc_now(),
            "benchmark_conditions": {
                "display_backend_for_startup": "X11/XWayland (new mapped window detection)",
                "display_backend_for_idle_and_ui": (
                    "Wayland"
                    if os.environ.get("WAYLAND_DISPLAY")
                    else "X11"
                ),
                "wayland_display_present": bool(os.environ.get("WAYLAND_DISPLAY")),
                "x11_display_present": bool(os.environ.get("DISPLAY")),
                "xlib_available": self.x11.available,
                "preferences": "isolated temporary XDG_CONFIG_HOME/CACHE/STATE",
                "accessibility": "NO_AT_BRIDGE=1 and GTK_A11Y=none",
                "os_caches_dropped": False,
                "measured_pid_scope": "single application process; Flatpak launcher excluded",
                "context_switches": (
                    "accumulated across /proc/<pid>/task/*/status; thread "
                    "creation/exit between samples can leave a small undercount"
                ),
                "existing_vendor_lock_holders": self.lock_holders,
                "flatpak_runtime": (
                    "isolated user installation"
                    if getattr(self.args, "flatpak_home", None)
                    else "current user installation"
                ),
            },
        }
        self.results["variants"] = self._variant_info()
        self.results["notes"] = [
            "True reboot-cold startup (kernel/page cache eviction) is intentionally "
            "not measured because the run must not drop system caches.",
            "Startup timing uses X11/XWayland so the first mapped window can be "
            "detected black-box with Xlib. Idle and UI stability use the session "
            "backend (Wayland when available).",
            "CPU wakeups are not exposed by /proc; context-switch deltas and the "
            "deterministic worker schedule are reported instead.",
            "Physical-device runs are refused while another ATK Control instance "
            "holds the vendor lock.",
            "Each variant uses its own initially empty XDG_CACHE_HOME. The first "
            "run can populate the Mesa shader cache and is reported separately "
            "from warm launches.",
            "The HID probe never opens a physical device; it measures the "
            "production Controller/discovery/worker code paths with a fake "
            "transport that records every write.",
        ]

    # -- process environments and commands --------------------------------
    def _env(self, variant: Variant, backend: str, *, demo: bool = True) -> dict[str, str]:
        env = self.session.env()
        config_home = self.scratch / f"config-{variant.name}"
        cache_home = self.scratch / f"cache-{variant.name}"
        state_home = self.scratch / f"state-{variant.name}"
        for path in (config_home, cache_home, state_home):
            path.mkdir(parents=True, exist_ok=True)
        env["XDG_CONFIG_HOME"] = str(config_home)
        env["XDG_CACHE_HOME"] = str(cache_home)
        env["XDG_STATE_HOME"] = str(state_home)
        if backend == "x11":
            env["GDK_BACKEND"] = "x11"
        if variant.kind == "flatpak" and getattr(self.args, "flatpak_home", None):
            home = Path(self.args.flatpak_home).expanduser().resolve()
            env["HOME"] = str(home)
            env["XDG_DATA_HOME"] = str(home / ".local" / "share")
        return env

    def _command(
        self,
        variant: Variant,
        args: list[str],
        backend: str,
        *,
        demo: bool = True,
    ) -> list[str]:
        if variant.kind == "source":
            return [str(REPO_ROOT / "atk-control"), *args]
        if variant.kind == "appimage":
            assert variant.appimage is not None
            return [str(variant.appimage), *args]
        command = ["flatpak", "--user", "run"]
        if demo:
            command.append("--nodevice=all")
        if backend == "x11":
            command.extend(["--socket=x11", "--env=GDK_BACKEND=x11"])
        else:
            command.append("--socket=wayland")
        command.extend(
            [
                "--env=NO_AT_BRIDGE=1",
                "--env=GTK_A11Y=none",
                "--command=atk-control",
                self.flatpak_id,
                *args,
            ]
        )
        return command

    @staticmethod
    def _args(mode: str, *, demo: bool = True) -> list[str]:
        args: list[str] = []
        if demo:
            args.append("--demo")
        if mode == "tray":
            args.append("--tray")
        elif mode == "shutdown":
            args.append("--no-tray")
        return args

    def _launch(
        self,
        variant: Variant,
        args: list[str],
        backend: str,
        *,
        demo: bool = True,
        scenario: str = "",
    ) -> tuple[subprocess.Popen, LogCollector, float]:
        env = self._env(variant, backend, demo=demo)
        command = self._command(variant, args, backend, demo=demo)
        start = time.perf_counter()
        proc = subprocess.Popen(
            command,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        logs = LogCollector(proc.stderr)
        logs.start()
        return proc, logs, start

    def _checkpoint(self) -> None:
        self.results["updated_at"] = utc_now()
        write_json(self.json_path, self.results)
        fields = [
            "scenario",
            "sample",
            "t_s",
            "cpu_ticks",
            "rss_kib",
            "pss_kib",
            "uss_kib",
            "hwm_kib",
            "threads",
            "fds",
            "timer_fds",
            "voluntary_ctxt",
            "nonvoluntary_ctxt",
            "read_bytes",
            "write_bytes",
            "rchar",
            "wchar",
        ]
        with self.csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(self.timeline)

    def _record(self, name: str, value: Any) -> None:
        self.results["scenarios"][name] = value
        self._checkpoint()

    def _add_timeline(self, scenario: str, samples: list[Any]) -> None:
        start = samples[0].t if samples else 0.0
        for index, sample in enumerate(samples):
            row = sample.as_dict()
            row["scenario"] = scenario
            row["sample"] = index
            row["t_s"] = sample.t - start
            row.pop("t", None)
            self.timeline.append(row)

    def _error_result(
        self,
        variant: Variant,
        mode: str,
        error: str,
        *,
        proc: subprocess.Popen | None = None,
        logs: LogCollector | None = None,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {
            "variant": variant.name,
            "mode": mode,
            "error": error,
        }
        if proc is not None:
            result["process_exit"] = proc.poll()
        if logs is not None:
            result["log_tail"] = logs.snapshot(30)
        return result

    # -- startup ----------------------------------------------------------
    def _measure_startup_once(
        self,
        variant: Variant,
        mode: str,
        *,
        demo: bool = True,
        post_ready: float = QUICK_POST_READY_SECONDS,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        if not self.x11.available:
            return {
                "variant": variant.name,
                "mode": mode,
                "error": "Xlib/X11 is unavailable; first-window timing unavailable",
            }
        reg_before = self.session.registration_count()
        before_windows = set(self.x11.snapshot())
        args = self._args(mode, demo=demo)
        proc, logs, start = self._launch(
            variant,
            args,
            "x11",
            demo=demo,
            scenario=f"startup.{mode}.{variant.name}",
        )
        monitor: ProcessMonitor | None = None
        window_event = None
        try:
            result: dict[str, Any] = {
                "variant": variant.name,
                "kind": variant.kind,
                "mode": mode,
                "demo": demo,
            }
            if mode == "tray":
                registered = self.session.wait_registration(reg_before, timeout)
                if registered is None:
                    result["error"] = "tray item did not register"
                    return result
                result["tray_registered_s"] = registered - start
                # Let an accidental fallback window surface before sampling.
                time.sleep(min(1.0, max(0.2, timeout / 10)))
                new_windows = set(self.x11.snapshot()) - before_windows
                result["fallback_window"] = any(
                    self.x11.title(xid).startswith(APP_TITLE_PREFIX) for xid in new_windows
                )
                ready_time = registered
            else:
                window_event = self.x11.wait_new_window(before_windows, timeout)
                if window_event is None:
                    result["error"] = "main window did not map"
                    return result
                result["window_map_s"] = window_event["at"] - start
                result["window_title_initial"] = window_event["title"]
                ready_time = window_event["at"]
                state_time = self.x11.wait_title_contains(
                    window_event["xid"], "—", timeout
                )
                if state_time is None:
                    result["error"] = "device state did not reach the window title"
                else:
                    result["state_ready_s"] = state_time - start
                    ready_time = state_time
            pid = _find_pid(variant, proc)
            if pid is None:
                result["error"] = "could not find the Flatpak application process"
                return result
            result["application_pid_observed"] = True
            monitor = ProcessMonitor(pid, interval=0.05)
            monitor.start()
            remaining = ready_time + post_ready - time.perf_counter()
            if remaining > 0:
                time.sleep(remaining)
            if mode == "visible" and window_event is not None:
                result["window_title_end"] = self.x11.title(window_event["xid"])
            samples = monitor.stop()
            result["process"] = summarize_samples(samples, source_start=start)
            result["post_ready_s"] = post_ready
            if result.get("error"):
                result["log_tail"] = logs.snapshot(30)
            return result
        finally:
            if monitor is not None:
                monitor.stop()
            stop_process_tree(proc)
            logs.join(timeout=2.0)

    def _measure_startup(
        self,
        variant: Variant,
        mode: str,
        runs: int,
        *,
        demo: bool = True,
    ) -> dict[str, Any]:
        name = f"startup.{mode}.{variant.name}"
        measured: list[dict[str, Any]] = []
        for index in range(runs):
            run = self._measure_startup_once(variant, mode, demo=demo)
            run["run"] = index + 1
            run["temperature"] = "cold-proxy" if index == 0 else "warm"
            measured.append(run)
        visible_fields = ["window_map_s", "state_ready_s"]
        warm = [run for run in measured if run.get("temperature") == "warm"]
        payload = {
            "variant": variant.name,
            "mode": mode,
            "runs": measured,
            "summary": {
                "window_map_s": _summarize_runs(measured, "window_map_s"),
                "state_ready_s": _summarize_runs(measured, "state_ready_s"),
                "tray_registered_s": _summarize_runs(measured, "tray_registered_s"),
                "warm_window_map_s": _summarize_runs(warm, "window_map_s"),
                "warm_state_ready_s": _summarize_runs(warm, "state_ready_s"),
                "warm_tray_registered_s": _summarize_runs(warm, "tray_registered_s"),
            },
        }
        if mode == "visible":
            payload["metric_order"] = visible_fields
        self._record(name, payload)
        return payload

    # -- idle -------------------------------------------------------------
    def _measure_idle(
        self,
        variant: Variant,
        mode: str,
        backend: str,
        seconds: float,
        *,
        settle: float = QUICK_SETTLE_SECONDS,
    ) -> dict[str, Any]:
        name = f"idle.{mode}.{backend}.{variant.name}"
        reg_before = self.session.registration_count()
        before_windows = set(self.x11.snapshot()) if backend == "x11" else set()
        proc, logs, start = self._launch(
            variant,
            self._args(mode),
            backend,
            scenario=name,
        )
        monitor: ProcessMonitor | None = None
        try:
            result: dict[str, Any] = {
                "variant": variant.name,
                "mode": mode,
                "backend": backend,
            }
            if mode == "tray" or backend != "x11":
                registered = self.session.wait_registration(reg_before, 15.0)
                if registered is None:
                    result["error"] = "tray item did not register"
                    return result
                result["tray_registered_s"] = registered - start
                if mode == "tray" and backend == "x11":
                    new_windows = set(self.x11.snapshot()) - before_windows
                    result["fallback_window"] = any(
                        self.x11.title(xid).startswith(APP_TITLE_PREFIX)
                        for xid in new_windows
                    )
            else:
                window_event = self.x11.wait_new_window(before_windows, 20.0)
                if window_event is None:
                    result["error"] = "main window did not map"
                    return result
                result["window_map_s"] = window_event["at"] - start
                state_time = self.x11.wait_title_contains(
                    window_event["xid"], "—", 20.0
                )
                if state_time is not None:
                    result["state_ready_s"] = state_time - start
                else:
                    result["error"] = "device state did not reach the window title"
                    return result
            time.sleep(settle)
            pid = _find_pid(variant, proc)
            if pid is None:
                result["error"] = "could not find the application process"
                return result
            monitor = ProcessMonitor(pid, interval=1.0)
            monitor.start()
            time.sleep(seconds)
            samples = monitor.stop()
            result["summary"] = summarize_samples(samples, source_start=start)
            result["sample_seconds"] = seconds
            result["settle_seconds"] = settle
            self._add_timeline(name, samples)
            self._record(name, result)
            if result.get("error"):
                result["log_tail"] = logs.snapshot(30)
            return result
        finally:
            if monitor is not None:
                monitor.stop()
            stop_process_tree(proc)
            logs.join(timeout=2.0)

    # -- shutdown ---------------------------------------------------------
    def _measure_shutdown_once(self, variant: Variant) -> dict[str, Any]:
        if not self.x11.available:
            return {"variant": variant.name, "error": "Xlib/X11 is unavailable"}
        before_windows = set(self.x11.snapshot())
        proc, logs, start = self._launch(
            variant,
            self._args("shutdown"),
            "x11",
            scenario="shutdown.visible.x11",
        )
        try:
            window_event = self.x11.wait_new_window(before_windows, 20.0)
            if window_event is None:
                return {
                    "variant": variant.name,
                    "error": "main window did not map",
                    "log_tail": logs.snapshot(30),
                }
            time.sleep(1.0)
            close_start = time.perf_counter()
            sent = self.x11.send_close(window_event["xid"])
            if not sent:
                return {
                    "variant": variant.name,
                    "error": "could not send WM_DELETE_WINDOW",
                    "log_tail": logs.snapshot(30),
                }
            deadline = time.monotonic() + 15.0
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            if proc.poll() is None:
                return {
                    "variant": variant.name,
                    "error": "application did not exit after close",
                    "log_tail": logs.snapshot(30),
                }
            return {
                "variant": variant.name,
                "method": "close main window (--no-tray)",
                "shutdown_s": time.perf_counter() - close_start,
            }
        finally:
            stop_process_tree(proc)
            logs.join(timeout=2.0)

    def _measure_shutdown(self, variant: Variant, runs: int = 3) -> dict[str, Any]:
        measured = [self._measure_shutdown_once(variant) for _ in range(runs)]
        payload = {
            "variant": variant.name,
            "runs": measured,
            "summary": {
                "shutdown_s": _summarize_runs(measured, "shutdown_s"),
            },
        }
        self._record(f"shutdown.visible.x11.{variant.name}", payload)
        return payload

    # -- UI probe ---------------------------------------------------------
    def _measure_ui(
        self,
        *,
        duration: float,
        cycle_interval: float,
        label: str,
    ) -> dict[str, Any]:
        output = self.scratch / f"{label}.json"
        source = next((variant for variant in self.variants if variant.name == "source"), Variant("source", "source"))
        backend = "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11"
        env = self._env(source, backend)
        command = [
            sys.executable,
            str(REPO_ROOT / "scripts" / "benchmarks" / "ui_probe.py"),
            "--duration",
            str(duration),
            "--cycle-interval",
            str(cycle_interval),
            "--settle",
            str(QUICK_SETTLE_SECONDS),
            "--latency-duration",
            "5",
            "--output",
            str(output),
        ]
        proc = subprocess.Popen(
            command,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        logs = LogCollector(proc.stderr)
        logs.start()
        monitor = ProcessMonitor(proc.pid, interval=5.0)
        monitor.start()
        timed_out = False
        try:
            proc.wait(timeout=duration + 120.0)
        except subprocess.TimeoutExpired:
            timed_out = True
            stop_process_tree(proc)
        samples = monitor.stop()
        payload: dict[str, Any] = {
            "variant": "source",
            "backend": backend,
            "duration_s": duration,
            "cycle_interval_s": cycle_interval,
            "process": summarize_samples(samples),
        }
        if output.exists():
            try:
                payload["probe"] = json.loads(output.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                payload["probe_error"] = f"could not read probe result: {exc}"
        else:
            payload["probe_error"] = "probe did not produce a result file"
        if timed_out or proc.returncode not in (0, None):
            payload["error"] = f"probe exit status {proc.returncode}"
            payload["log_tail"] = logs.snapshot(40)
        self._add_timeline(label, samples)
        logs.join(timeout=2.0)
        self._record(label, payload)
        return payload

    # -- HID probe --------------------------------------------------------
    def _measure_hid(self) -> dict[str, Any]:
        output = self.scratch / "hid.json"
        command = [
            sys.executable,
            str(REPO_ROOT / "scripts" / "benchmarks" / "hid_probe.py"),
            "--output",
            str(output),
        ]
        proc = subprocess.run(
            command,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=240,
            check=False,
        )
        payload: dict[str, Any] = {"exit_status": proc.returncode}
        if output.exists():
            payload["probe"] = json.loads(output.read_text(encoding="utf-8"))
        else:
            payload["error"] = "HID probe did not produce a result file"
            payload["log_tail"] = (proc.stdout + proc.stderr)[-4000:]
        self._record("hid.fake", payload)
        return payload

    # -- physical device --------------------------------------------------
    def _physical_startup(self) -> None:
        if self.lock_holders:
            self.results["unavailable"]["physical_device"] = (
                "another ATK Control process holds the vendor device lock"
            )
            return
        if not self.x11.available:
            self.results["unavailable"]["physical_device"] = "Xlib/X11 unavailable"
            return
        self._measure_startup(
            Variant("physical-source", "source"),
            "visible",
            2,
            demo=False,
        )

    # -- suite ------------------------------------------------------------
    def _quick(self) -> None:
        source = self.variants[0]
        self._measure_startup(source, "visible", self.args.startup_runs)
        self._measure_idle(
            source,
            "visible",
            "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11",
            self.args.idle_seconds,
        )
        self._measure_ui(
            duration=QUICK_UI_SECONDS,
            cycle_interval=5.0,
            label="ui.quick",
        )

    def _comprehensive(self) -> None:
        for variant in self.variants:
            self._measure_startup(
                variant,
                "visible",
                self.args.startup_runs,
            )
            self._measure_startup(variant, "tray", 3)
            self._measure_idle(
                variant,
                "visible",
                "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11",
                self.args.idle_seconds,
            )
            self._measure_idle(
                variant,
                "tray",
                "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11",
                self.args.idle_seconds,
            )
            self._measure_shutdown(variant)
        self._measure_hid()
        if self.args.physical:
            self._physical_startup()
        if self.args.long_run_seconds > 0:
            self._measure_ui(
                duration=self.args.long_run_seconds,
                cycle_interval=10.0,
                label="ui.stability",
            )

    def run(self) -> int:
        self.results["completed"] = False
        self.results["implicit_cold_proxy"] = (
            "The first startup run in each series is labelled cold-proxy; "
            "OS page caches are warm and are never dropped."
        )
        self.results["unavailable"].update(
            {
                "startup.connected_mouse": (
                    "not measured because another ATK Control instance holds the "
                    "vendor lock"
                    if self.lock_holders
                    else "not measured in this run"
                ),
                "idle.mouse_asleep": (
                    "not naturally observable without a hardware sleep wait; "
                    "no synthetic device state was substituted for a physical mouse"
                ),
                "hid.physical": (
                    "fake transport only; physical operation was avoided to protect "
                    "the active device session and existing application instance"
                ),
            }
        )
        self._prepare_results()
        self.session.start()
        try:
            if self.mode == "quick":
                self._quick()
            else:
                self._comprehensive()
            self.results["completed"] = True
            self.results["finished_at"] = utc_now()
            self.results["summary"] = self._summarize()
            self._checkpoint()
            self.results["completed"] = True
            write_json(self.json_path, self.results)
            print(f"results: {self.json_path}")
            print(f"timeline: {self.csv_path}")
            self._print_summary()
            return 0
        finally:
            self.session.close()
            self._checkpoint()
            remove_tree(self.scratch)

    # -- summaries --------------------------------------------------------
    def _summarize(self) -> dict[str, Any]:
        startup: dict[str, Any] = {}
        idle: dict[str, Any] = {}
        shutdown: dict[str, Any] = {}
        for name, value in self.results["scenarios"].items():
            if name.startswith("startup.") and isinstance(value, dict):
                startup[name] = {
                    "window_map_s": value.get("summary", {}).get("window_map_s"),
                    "state_ready_s": value.get("summary", {}).get("state_ready_s"),
                    "tray_registered_s": value.get("summary", {}).get(
                        "tray_registered_s"
                    ),
                }
            elif name.startswith("idle.") and isinstance(value, dict):
                idle[name] = value.get("summary", {})
            elif name.startswith("shutdown.") and isinstance(value, dict):
                shutdown[name] = value.get("summary", {})
        return {"startup": startup, "idle": idle, "shutdown": shutdown}

    def _print_summary(self) -> None:
        for name, payload in self.results["scenarios"].items():
            if name.startswith("startup.visible.") and isinstance(payload, dict):
                stats = payload.get("summary", {}).get("window_map_s", {})
                state = payload.get("summary", {}).get("state_ready_s", {})
                if stats.get("median") is not None:
                    print(
                        f"{name}: window {stats['median']:.3f}s median, "
                        f"state {state.get('median'):.3f}s median"
                    )
            elif name.startswith("idle.") and isinstance(payload, dict):
                summary = payload.get("summary", {})
                cpu = summary.get("cpu_percent_mean")
                pss = summary.get("pss_kib", {}).get("median")
                if cpu is not None and pss is not None:
                    print(
                        f"{name}: {cpu:.3f}% CPU, PSS {pss / 1024:.1f} MiB median"
                    )

    # -- compare ----------------------------------------------------------
    def compare(self) -> int:
        baseline = json.loads(Path(self.args.baseline).read_text(encoding="utf-8"))
        candidate = json.loads(Path(self.args.candidate).read_text(encoding="utf-8"))
        left = flatten_numeric(baseline)
        right = flatten_numeric(candidate)
        keys = sorted(set(left) | set(right))
        print(f"baseline: {self.args.baseline}")
        print(f"candidate: {self.args.candidate}")
        print(f"{'metric':<78} {'baseline':>16} {'candidate':>16} {'delta':>16}")
        for key in keys:
            a = left.get(key)
            b = right.get(key)
            if a is None and b is None:
                continue
            if "environment" in key or "timestamp" in key or "generated" in key:
                continue
            if a is None or b is None:
                print(f"{key:<78} {str(a):>16} {str(b):>16} {'n/a':>16}")
                continue
            delta = b - a
            print(f"{key:<78} {a:>16.4g} {b:>16.4g} {delta:>+16.4g}")
        return 0


def _print_stats(summary: dict[str, Any]) -> None:
    print(json.dumps(summary, indent=2))


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--output-dir", default="benchmark-results")
    parser.add_argument("--flatpak-id", default=APP_ID)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    quick = sub.add_parser("quick", help="short source-only startup/idle/UI check")
    add_common(quick)
    quick.add_argument("--startup-runs", type=int, default=QUICK_STARTUP_RUNS)
    quick.add_argument("--idle-seconds", type=float, default=QUICK_IDLE_SECONDS)

    comprehensive = sub.add_parser(
        "comprehensive", help="all variants, HID polling and long stability run"
    )
    add_common(comprehensive)
    comprehensive.add_argument("--appimage", type=Path)
    comprehensive.add_argument(
        "--flatpak", action="store_true", help="include an installed Flatpak"
    )
    comprehensive.add_argument(
        "--flatpak-home",
        type=Path,
        help="use an isolated Flatpak user installation rooted at this HOME",
    )
    comprehensive.add_argument("--startup-runs", type=int, default=5)
    comprehensive.add_argument(
        "--idle-seconds", type=float, default=COMPREHENSIVE_IDLE_SECONDS
    )
    comprehensive.add_argument(
        "--long-run-seconds",
        type=float,
        default=COMPREHENSIVE_LONG_RUN_SECONDS,
    )
    comprehensive.add_argument(
        "--physical",
        action="store_true",
        help="also run a read-only physical-device startup when no other instance holds the lock",
    )

    compare = sub.add_parser("compare", help="compare two result JSON files")
    compare.add_argument("baseline", type=Path)
    compare.add_argument("candidate", type=Path)
    compare.add_argument("--output-dir", default="benchmark-results")
    compare.add_argument("--flatpak-id", default=APP_ID)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "compare":
        # compare() only needs these attributes; constructing the Suite is not
        # necessary and would start a D-Bus session.
        suite = Suite.__new__(Suite)
        suite.args = args
        return suite.compare()
    suite = Suite(args)
    try:
        return suite.run()
    except Exception as exc:  # keep partial results useful for debugging
        suite.results["fatal_error"] = repr(exc)
        suite.results["completed"] = False
        suite.results["log_tail"] = []
        suite._checkpoint()
        suite.session.close()
        raise


if __name__ == "__main__":
    raise SystemExit(main())
