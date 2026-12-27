"""Shared Linux process, X11 and private-session helpers for the benchmark suite."""

from __future__ import annotations

import json
import os
import re
import select
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    from Xlib import X
    from Xlib import display as xdisplay
    from Xlib.protocol import event as xevent
except Exception:  # pragma: no cover - optional display dependency
    X = None
    xdisplay = None
    xevent = None

REPO_ROOT = Path(__file__).resolve().parents[2]
SNI_WATCHER = Path(__file__).resolve().with_name("_sni_watcher.py")
APP_ID = "io.github.atkcontrol.AtkControl"
APP_TITLE_PREFIX = "ATK Control"
CLK_TCK = os.sysconf("SC_CLK_TCK")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_text(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def read_app_version() -> str | None:
    match = re.search(
        r'^VERSION\s*=\s*"([^"]+)"', read_text(REPO_ROOT / "atk_control" / "config.py"), re.M
    )
    return match.group(1) if match else None


def git_value(*args: str) -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(REPO_ROOT), *args], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _status_fields(pid: int) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in read_text(f"/proc/{pid}/status").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key] = value.strip()
    return fields


def _thread_context_counts(pid: int) -> dict[int, tuple[int, int]]:
    counts: dict[int, tuple[int, int]] = {}
    try:
        tasks = list(Path(f"/proc/{pid}/task").iterdir())
    except OSError:
        return counts
    for task in tasks:
        fields = {}
        for line in read_text(task / "status").splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                fields[key] = value.strip()
        value = _int_or_none(fields.get("voluntary_ctxt_switches"))
        other = _int_or_none(fields.get("nonvoluntary_ctxt_switches"))
        if value is None and other is None:
            continue
        try:
            counts[int(task.name)] = (value or 0, other or 0)
        except ValueError:
            continue
    return counts


def _context_switches(pid: int) -> tuple[int | None, int | None]:
    """Sum the current per-thread counters (a single snapshot, not a delta)."""
    counts = _thread_context_counts(pid)
    if not counts:
        return None, None
    voluntary = sum(item[0] for item in counts.values())
    nonvoluntary = sum(item[1] for item in counts.values())
    return voluntary, nonvoluntary


def _cpu_ticks(pid: int) -> int | None:
    stat = read_text(f"/proc/{pid}/stat")
    try:
        rest = stat.rsplit(") ", 1)[1].split()
        return int(rest[11]) + int(rest[12])
    except (IndexError, ValueError):
        return None


@dataclass
class ProcessSample:
    t: float
    cpu_ticks: int | None
    rss_kib: int | None
    pss_kib: int | None
    uss_kib: int | None
    hwm_kib: int | None
    threads: int | None
    fds: int | None
    timer_fds: int | None
    voluntary_ctxt: int | None
    nonvoluntary_ctxt: int | None
    read_bytes: int | None
    write_bytes: int | None
    rchar: int | None
    wchar: int | None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _int_or_none(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value.split()[0])
    except ValueError:
        return None


def _smaps(pid: int) -> dict[str, int | None]:
    result: dict[str, int | None] = {
        "pss_kib": None,
        "private_clean_kib": None,
        "private_dirty_kib": None,
    }
    for line in read_text(f"/proc/{pid}/smaps_rollup").splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key == "Pss":
            result["pss_kib"] = _int_or_none(value.strip().split()[0])
        elif key == "Private_Clean":
            result["private_clean_kib"] = _int_or_none(value.strip().split()[0])
        elif key == "Private_Dirty":
            result["private_dirty_kib"] = _int_or_none(value.strip().split()[0])
    return result


def _io_fields(pid: int) -> dict[str, int | None]:
    result: dict[str, int | None] = {
        "read_bytes": None,
        "write_bytes": None,
        "rchar": None,
        "wchar": None,
    }
    for line in read_text(f"/proc/{pid}/io").splitlines():
        key, _, value = line.partition(":")
        if key in result:
            result[key] = _int_or_none(value.strip())
    return result


def _fd_count(pid: int) -> tuple[int | None, int | None]:
    try:
        names = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return None, None
    timers = 0
    for name in names:
        try:
            target = os.readlink(f"/proc/{pid}/fd/{name}")
        except OSError:
            continue
        if "timerfd" in target:
            timers += 1
    return len(names), timers


def read_process(pid: int) -> ProcessSample | None:
    """Read a coherent-enough snapshot of process resource use from /proc."""
    if not Path(f"/proc/{pid}").exists():
        return None
    status = _status_fields(pid)
    if not status:
        return None
    smaps = _smaps(pid)
    io = _io_fields(pid)
    fd_count, timer_fds = _fd_count(pid)
    uss = None
    if smaps["private_clean_kib"] is not None and smaps["private_dirty_kib"] is not None:
        uss = smaps["private_clean_kib"] + smaps["private_dirty_kib"]
    voluntary, nonvoluntary = _context_switches(pid)
    return ProcessSample(
        t=time.perf_counter(),
        cpu_ticks=_cpu_ticks(pid),
        rss_kib=_int_or_none(status.get("VmRSS")),
        pss_kib=smaps["pss_kib"],
        uss_kib=uss,
        hwm_kib=_int_or_none(status.get("VmHWM")),
        threads=_int_or_none(status.get("Threads")),
        fds=fd_count,
        timer_fds=timer_fds,
        voluntary_ctxt=voluntary,
        nonvoluntary_ctxt=nonvoluntary,
        read_bytes=io["read_bytes"],
        write_bytes=io["write_bytes"],
        rchar=io["rchar"],
        wchar=io["wchar"],
    )


class ProcessMonitor(threading.Thread):
    """Background process sampler. It stops itself if the process exits."""

    def __init__(self, pid: int, interval: float = 0.25) -> None:
        super().__init__(daemon=True)
        self.pid = pid
        self.interval = max(0.02, interval)
        self.samples: list[ProcessSample] = []
        self._stop = threading.Event()
        self._context_ready = False
        self._thread_context: dict[int, tuple[int, int]] = {}
        self._voluntary_total = 0
        self._nonvoluntary_total = 0

    def _accumulate_context(self, sample: ProcessSample) -> None:
        """Track all threads monotonically; thread exit must not reduce totals."""
        counts = _thread_context_counts(self.pid)
        if not self._context_ready:
            self._context_ready = True
            self._thread_context = counts
        else:
            for tid, (voluntary, nonvoluntary) in counts.items():
                previous = self._thread_context.get(tid)
                if previous is None:
                    self._voluntary_total += voluntary
                    self._nonvoluntary_total += nonvoluntary
                else:
                    self._voluntary_total += max(0, voluntary - previous[0])
                    self._nonvoluntary_total += max(0, nonvoluntary - previous[1])
            self._thread_context = counts
        sample.voluntary_ctxt = self._voluntary_total
        sample.nonvoluntary_ctxt = self._nonvoluntary_total

    def run(self) -> None:
        while not self._stop.is_set():
            sample = read_process(self.pid)
            if sample is None:
                break
            self._accumulate_context(sample)
            self.samples.append(sample)
            self._stop.wait(self.interval)

    def stop(self, timeout: float = 5.0) -> list[ProcessSample]:
        self._stop.set()
        self.join(timeout)
        return sorted(self.samples, key=lambda item: item.t)


def _numbers(samples: Iterable[ProcessSample], field: str) -> list[int]:
    return [
        value
        for sample in samples
        if (value := getattr(sample, field)) is not None
    ]


def _stats(values: Iterable[int | float | None]) -> dict[str, float | int | None]:
    clean = [float(value) for value in values if value is not None]
    if not clean:
        return {"n": 0, "median": None, "min": None, "max": None, "p95": None}
    ordered = sorted(clean)
    index = min(len(ordered) - 1, max(0, int(len(ordered) * 0.95) - 1))
    return {
        "n": len(clean),
        "median": statistics.median(clean),
        "min": min(clean),
        "max": max(clean),
        "p95": ordered[index],
    }


def summarize_samples(
    samples: list[ProcessSample],
    *,
    source_start: float | None = None,
) -> dict[str, Any]:
    """Summarise a process timeline without confusing missing data with zero."""
    if not samples:
        return {"available": False, "reason": "no process samples"}
    samples = sorted(samples, key=lambda item: item.t)
    first, last = samples[0], samples[-1]
    duration = max(0.0, last.t - first.t)
    cpu_delta = None
    cpu_pct = None
    if first.cpu_ticks is not None and last.cpu_ticks is not None:
        cpu_delta = max(0, last.cpu_ticks - first.cpu_ticks)
        if duration > 0:
            cpu_pct = (cpu_delta / CLK_TCK / duration) * 100.0
    ctx_values = [
        (sample.voluntary_ctxt or 0) + (sample.nonvoluntary_ctxt or 0)
        for sample in samples
        if sample.voluntary_ctxt is not None or sample.nonvoluntary_ctxt is not None
    ]
    ctx_delta = (ctx_values[-1] - ctx_values[0]) if len(ctx_values) >= 2 else None
    rows: dict[str, Any] = {
        "available": True,
        "sample_count": len(samples),
        "duration_s": duration,
        "cpu_seconds": (cpu_delta / CLK_TCK) if cpu_delta is not None else None,
        "cpu_percent_mean": cpu_pct,
        "context_switches_delta": ctx_delta,
        "context_switches_per_s": (ctx_delta / duration) if ctx_delta is not None and duration else None,
        "rss_kib": _stats(_numbers(samples, "rss_kib")),
        "pss_kib": _stats(_numbers(samples, "pss_kib")),
        "uss_kib": _stats(_numbers(samples, "uss_kib")),
        "hwm_kib": _stats(_numbers(samples, "hwm_kib")),
        "threads": _stats(_numbers(samples, "threads")),
        "fds": _stats(_numbers(samples, "fds")),
        "timer_fds": _stats(_numbers(samples, "timer_fds")),
    }
    for field in ("read_bytes", "write_bytes", "rchar", "wchar"):
        values = _numbers(samples, field)
        rows[f"{field}_delta"] = (values[-1] - values[0]) if len(values) >= 2 else None
    if source_start is not None:
        rows["first_sample_after_spawn_s"] = first.t - source_start
        rows["last_sample_after_spawn_s"] = last.t - source_start
    return rows


def stats_of(values: Iterable[float | int | None]) -> dict[str, float | int | None]:
    return _stats(values)


def process_descendants(root_pid: int) -> list[int]:
    found: list[int] = []
    pending = [root_pid]
    seen = {root_pid}
    while pending:
        pid = pending.pop()
        children: set[int] = set()
        try:
            tasks = os.listdir(f"/proc/{pid}/task")
        except OSError:
            tasks = []
        for task in tasks:
            text = read_text(f"/proc/{pid}/task/{task}/children")
            for token in text.split():
                if token.isdigit():
                    children.add(int(token))
        for child in children:
            if child not in seen:
                seen.add(child)
                found.append(child)
                pending.append(child)
    return found


def find_flatpak_app_pid(root_pid: int) -> int | None:
    for pid in process_descendants(root_pid):
        cmdline = read_text(f"/proc/{pid}/cmdline").replace("\x00", " ")
        if "/app/share/atk-control/launcher.py" in cmdline:
            return pid
    return None


def stop_process_tree(proc: subprocess.Popen, timeout: float = 5.0) -> None:
    pids = list(reversed(process_descendants(proc.pid))) + [proc.pid]
    for pid in pids:
        try:
            os.kill(pid, 15)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None and not process_descendants(proc.pid):
            break
        time.sleep(0.05)
    for pid in pids:
        try:
            os.kill(pid, 9)
        except (ProcessLookupError, PermissionError):
            pass
    if proc.poll() is None:
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass


class LogCollector(threading.Thread):
    def __init__(self, stream) -> None:
        super().__init__(daemon=True)
        self.stream = stream
        self.lines: list[str] = []
        self._lock = threading.Lock()

    def run(self) -> None:
        try:
            for line in self.stream:
                with self._lock:
                    self.lines.append(line.rstrip())
        except (OSError, ValueError):
            pass

    def snapshot(self, limit: int = 80) -> list[str]:
        with self._lock:
            return self.lines[-limit:]


def _readline(stream, timeout: float) -> str | None:
    try:
        ready, _, _ = select.select([stream], [], [], timeout)
    except (OSError, ValueError):
        return None
    if not ready:
        return None
    return stream.readline()


class PrivateSession:
    """A private D-Bus session plus a minimal tray watcher.

    This isolates application IDs, tray registration and benchmark launches
    from the user's running desktop session without touching that session.
    """

    def __init__(self) -> None:
        self._bus: subprocess.Popen | None = None
        self._watcher: subprocess.Popen | None = None
        self._address: str | None = None
        self._reader: threading.Thread | None = None
        self._cond = threading.Condition()
        self._registrations: list[float] = []
        self._ready = False
        self._watcher_exited = False

    def __enter__(self) -> "PrivateSession":
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def start(self) -> None:
        self._bus = subprocess.Popen(
            ["dbus-daemon", "--session", "--nofork", "--print-address=1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        address = _readline(self._bus.stdout, 5.0)
        if not address or not address.strip().startswith("unix:"):
            self.close()
            raise RuntimeError("could not start a private D-Bus session")
        self._address = address.strip()
        env = os.environ.copy()
        env["DBUS_SESSION_BUS_ADDRESS"] = self._address
        self._watcher = subprocess.Popen(
            [sys.executable, str(SNI_WATCHER)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._reader = threading.Thread(target=self._collect, daemon=True)
        self._reader.start()
        deadline = time.monotonic() + 5.0
        with self._cond:
            while not self._ready:
                if self._watcher_exited:
                    raise RuntimeError("tray watcher exited before becoming ready")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("tray watcher did not become ready")
                self._cond.wait(remaining)

    def _collect(self) -> None:
        stream = self._watcher.stdout if self._watcher is not None else None
        if stream is None:
            return
        try:
            for line in stream:
                with self._cond:
                    if line.strip() == "ready":
                        self._ready = True
                    elif line.strip() == "registered":
                        self._registrations.append(time.perf_counter())
                    self._cond.notify_all()
        finally:
            with self._cond:
                self._watcher_exited = True
                self._cond.notify_all()

    def env(self) -> dict[str, str]:
        env = os.environ.copy()
        if self._address:
            env["DBUS_SESSION_BUS_ADDRESS"] = self._address
        for key in (
            "PYTHONPATH",
            "ATK_CONTROL_DEBUG",
            "ATK_CONTROL_LAUNCHER",
            "GDK_BACKEND",
            "GSK_RENDERER",
            "GTK_A11Y",
            "NO_AT_BRIDGE",
        ):
            env.pop(key, None)
        env["NO_AT_BRIDGE"] = "1"
        env["GTK_A11Y"] = "none"
        return env

    def registration_count(self) -> int:
        with self._cond:
            return len(self._registrations)

    def wait_registration(self, after: int, timeout: float) -> float | None:
        deadline = time.monotonic() + timeout
        with self._cond:
            while len(self._registrations) <= after:
                if self._watcher_exited:
                    return None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
            return self._registrations[after]

    def close(self) -> None:
        for child in (self._watcher, self._bus):
            if child is not None and child.poll() is None:
                child.terminate()
        for child in (self._watcher, self._bus):
            if child is None:
                continue
            try:
                child.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                child.kill()
                try:
                    child.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
        self._watcher = None
        self._bus = None


class X11WindowWatcher:
    """Mapped-window detection for the benchmark's X11/XWayland mode."""

    def __init__(self) -> None:
        self._display = None
        self._root = None
        self._net_wm_name = None
        self._utf8 = None
        self._wm_protocols = None
        self._wm_delete = None
        if xdisplay is not None:
            try:
                self._display = xdisplay.Display()
                self._root = self._display.screen().root
                self._net_wm_name = self._display.intern_atom("_NET_WM_NAME")
                self._utf8 = self._display.intern_atom("UTF8_STRING")
                self._wm_protocols = self._display.intern_atom("WM_PROTOCOLS")
                self._wm_delete = self._display.intern_atom("WM_DELETE_WINDOW")
            except Exception:
                self._display = None

    @property
    def available(self) -> bool:
        return self._display is not None

    def _windows(self, window) -> Iterable[Any]:
        try:
            yield window
            for child in window.query_tree().children:
                yield from self._windows(child)
        except Exception:
            return

    def _title(self, window) -> str:
        if self._net_wm_name is not None:
            prop = window.get_full_property(self._net_wm_name, self._utf8)
            if prop is not None and prop.value:
                return prop.value.decode("utf-8", "replace")
        try:
            prop = window.get_wm_name()
        except Exception:
            return ""
        return prop.decode("utf-8", "replace") if isinstance(prop, bytes) else str(prop or "")

    def snapshot(self) -> dict[int, str]:
        if self._display is None:
            return {}
        try:
            self._display.sync()
        except Exception:
            pass
        found: dict[int, str] = {}
        for window in self._windows(self._root):
            try:
                if window.get_attributes().map_state != X.IsViewable:
                    continue
                title = self._title(window)
                if title:
                    found[window.id] = title
            except Exception:
                continue
        return found

    def wait_new_window(
        self, before: set[int], timeout: float, prefix: str = APP_TITLE_PREFIX
    ) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for xid, title in self.snapshot().items():
                if xid not in before and title.startswith(prefix):
                    return {"xid": xid, "title": title, "at": time.perf_counter()}
            time.sleep(0.005)
        return None

    def title(self, xid: int) -> str:
        if self._display is None:
            return ""
        try:
            return self._title(self._display.create_resource_object("window", xid))
        except Exception:
            return ""

    def wait_title_contains(self, xid: int, needle: str, timeout: float) -> float | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if needle in self.title(xid):
                return time.perf_counter()
            time.sleep(0.01)
        return None

    def send_close(self, xid: int) -> bool:
        if self._display is None or xevent is None:
            return False
        try:
            window = self._display.create_resource_object("window", xid)
            ev = xevent.ClientMessage(
                window=window,
                client_type=self._wm_protocols,
                data=(32, [self._wm_delete, X.CurrentTime, 0, 0, 0]),
            )
            window.send_event(ev, event_mask=X.NoEventMask)
            self._display.flush()
            return True
        except Exception:
            return False


def lock_holder_count() -> int:
    """Count other processes holding the ATK Control vendor lock."""
    uid = os.getuid()
    needle = f"/atk-control-{uid}/"
    holders: set[int] = set()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        fd_dir = entry / "fd"
        try:
            names = os.listdir(fd_dir)
        except OSError:
            continue
        for name in names:
            try:
                target = os.readlink(fd_dir / name)
            except OSError:
                continue
            if needle in target and "compx-vendor-" in target:
                holders.add(int(entry.name))
                break
    return len(holders)


def gtk_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {"gtk": None, "libadwaita": None}
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk

        versions["gtk"] = f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}"
        versions["libadwaita"] = (
            f"{Adw.get_major_version()}.{Adw.get_minor_version()}.{Adw.get_micro_version()}"
        )
    except Exception:
        pass
    return versions


def machine_info() -> dict[str, Any]:
    os_release: dict[str, str] = {}
    for line in read_text("/etc/os-release").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            os_release[key] = value.strip().strip('"')
    cpu_models: list[str] = []
    for line in read_text("/proc/cpuinfo").splitlines():
        if line.startswith("model name") and ":" in line:
            value = line.split(":", 1)[1].strip()
            if value not in cpu_models:
                cpu_models.append(value)
    mem_kib = None
    match = re.search(r"^MemTotal:\s+(\d+)", read_text("/proc/meminfo"), re.M)
    if match:
        mem_kib = int(match.group(1))
    governor = read_text(
        "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"
    ).strip() or None
    return {
        "os": os_release.get("PRETTY_NAME", os_release.get("NAME")),
        "kernel": os.uname().release,
        "architecture": os.uname().machine,
        "cpu_models": cpu_models,
        "cpu_count": os.cpu_count(),
        "memory_total_kib": mem_kib,
        "cpu_governor": governor,
        "session_type": os.environ.get("XDG_SESSION_TYPE"),
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP"),
        "wayland_available": bool(os.environ.get("WAYLAND_DISPLAY")),
        "x11_display_available": bool(os.environ.get("DISPLAY")),
        "load_average": list(os.getloadavg()),
    }


def software_info() -> dict[str, Any]:
    versions = gtk_versions()
    flatpak_version = None
    try:
        flatpak_version = subprocess.check_output(
            ["flatpak", "--version"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    release_tag = git_value("describe", "--tags", "--match", "v*", "--abbrev=0")
    release_commit = (
        git_value("rev-list", "-n", "1", release_tag) if release_tag is not None else None
    )
    return {
        "python": sys.version.split()[0],
        "app_version": read_app_version(),
        "source_commit": git_value("rev-parse", "HEAD"),
        "source_describe": git_value("describe", "--tags", "--always", "--dirty"),
        "source_tag": git_value("describe", "--tags", "--exact-match", "HEAD"),
        "nearest_release_tag": release_tag,
        "nearest_release_commit": release_commit,
        "gtk": versions["gtk"],
        "libadwaita": versions["libadwaita"],
        "flatpak": flatpak_version,
    }


def percentile(values: Iterable[float], fraction: float) -> float | None:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    index = min(len(ordered) - 1, max(0, int(len(ordered) * fraction) - 1))
    return ordered[index]


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def flatten_numeric(value: Any, prefix: str = "") -> dict[str, float | int]:
    if isinstance(value, bool):
        return {}
    if isinstance(value, (int, float)):
        return {prefix: value}
    if isinstance(value, dict):
        out: dict[str, float | int] = {}
        for key, child in value.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            out.update(flatten_numeric(child, name))
        return out
    if isinstance(value, list):
        out = {}
        for index, child in enumerate(value):
            out.update(flatten_numeric(child, f"{prefix}[{index}]"))
        return out
    return {}


def remove_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def make_scratch(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def default_scratch_root() -> Path:
    # /tmp is intentional: benchmark preferences must never touch the user's
    # real configuration.  The harness removes this directory on exit.
    return Path(tempfile.gettempdir())
