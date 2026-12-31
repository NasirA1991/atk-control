"""Preferences, app metadata and autostart."""

from __future__ import annotations

import json
import math
import os
import stat
import tempfile
from pathlib import Path
from typing import Any

APP_ID = "io.github.atkcontrol.AtkControl"
APP_NAME = "ATK Control"
VERSION = "0.11.1"
REPO_URL = "https://github.com/NasirA1991/atk-control"
ISSUES_URL = f"{REPO_URL}/issues"
SUPPORT_URL = f"{ISSUES_URL}/new?template=device-report.yml"
HUB_URL = "https://hub.atk.pro/"

TRAY_STYLES = [
    ("hex", "Hex gauge"),
    ("bars", "Signal bars"),
    ("reticle", "Reticle"),
    ("battery", "Battery"),
    ("ring", "Ring"),
    ("number", "Number"),
    ("stack", "Stacked"),
    ("mouse", "Mouse gauge"),
    ("signature", "ATK signature"),
    ("dial", "Performance dial"),
    ("capsule", "Charge capsule"),
    ("rail", "Side rail"),
    ("hex_progress", "Hex progress"),
    ("digits", "Digits only"),
    ("ring_number", "Numeric ring"),
]
DEFAULT_TRAY_STYLE = "hex"
TRAY_COLOR_MODES = [
    ("color", "Colour (dark panels)"),
    ("light", "Light monochrome (dark panels)"),
    ("dark", "Dark monochrome (light panels)"),
]
DEFAULT_TRAY_COLOR_MODE = "color"

DEFAULTS: dict[str, Any] = {
    "start_hidden": False,
    "dpi_notifications": False,
    "profile_notifications": False,
    "low_battery_notifications": True,
    "low_battery_threshold": 15,
    "tray_icon_style": DEFAULT_TRAY_STYLE,
    "tray_color_mode": DEFAULT_TRAY_COLOR_MODE,
    "tray_status_colors": True,
    "live_refresh_seconds": 3.0,
    "full_refresh_seconds": 30.0,
}


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "atk-control"


def config_path() -> Path:
    return config_dir() / "config.json"


def _valid_bool(value: object, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _valid_percent(value: object, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        number = float(value)
    except (OverflowError, ValueError, TypeError):
        return default
    if not math.isfinite(number):
        return default
    return min(max(int(number), minimum), maximum)


def _valid_seconds(value: object, default: float, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        number = float(value)
    except (OverflowError, ValueError, TypeError):
        return default
    if not math.isfinite(number) or number < minimum:
        return default
    return min(number, maximum)


def sanitize(stored: object) -> dict:
    """Return only known, correctly typed preferences.

    A hand-edited or partially written config must never crash startup or
    smuggle arbitrary values into the refresh loop.
    """
    data = dict(DEFAULTS)
    if not isinstance(stored, dict):
        return data
    data["start_hidden"] = _valid_bool(stored.get("start_hidden"), DEFAULTS["start_hidden"])
    for key in ("dpi_notifications", "profile_notifications"):
        data[key] = _valid_bool(stored.get(key), False)
    data["low_battery_notifications"] = _valid_bool(
        stored.get("low_battery_notifications"), DEFAULTS["low_battery_notifications"]
    )
    data["low_battery_threshold"] = _valid_percent(
        stored.get("low_battery_threshold"), DEFAULTS["low_battery_threshold"], 5, 50
    )
    style = stored.get("tray_icon_style")
    if isinstance(style, str) and style in {key for key, _label in TRAY_STYLES}:
        data["tray_icon_style"] = style
    mode = stored.get("tray_color_mode")
    if isinstance(mode, str) and mode in dict(TRAY_COLOR_MODES):
        data["tray_color_mode"] = mode
    data["tray_status_colors"] = _valid_bool(
        stored.get("tray_status_colors"), DEFAULTS["tray_status_colors"]
    )
    live = _valid_seconds(
        stored.get("live_refresh_seconds"), DEFAULTS["live_refresh_seconds"], 2.0, 120.0
    )
    full = _valid_seconds(
        stored.get("full_refresh_seconds"), DEFAULTS["full_refresh_seconds"], 10.0, 1800.0
    )
    data["live_refresh_seconds"] = live
    data["full_refresh_seconds"] = max(full, live)
    return data


def load() -> dict:
    try:
        stored = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return dict(DEFAULTS)
    return sanitize(stored)


def save(data: dict) -> bool:
    """Atomically persist only validated preference keys.

    Returns False when the preferences could not be written. Callers must not
    claim a preference was saved when this returns False.
    """
    payload = sanitize(data)
    target = config_path()
    temporary: str | None = None
    try:
        parent = target.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            info = parent.lstat()
            if stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid():
                mode = stat.S_IMODE(info.st_mode)
                # Remove group/other access without making an owner's
                # deliberately read-only directory writable.
                tightened = mode & ~0o077
                if tightened != mode:
                    os.chmod(parent, tightened)
        except OSError:
            pass
        fd, temporary = tempfile.mkstemp(
            prefix=".config-", suffix=".json", dir=target.parent, text=True
        )
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        temporary = None
        try:
            directory_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
        return True
    except OSError:
        return False
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def autostart_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "autostart" / "atk-control.desktop"


_AUTOSTART_TEMPLATE = """[Desktop Entry]
Type=Application
Name=ATK Control
Comment=Configure ATK/VXE mice and show battery in the tray
Exec={executable} --tray
Icon=atk-control
Terminal=false
Categories=Settings;HardwareSettings;
X-GNOME-Autostart-enabled=true
"""

# Kept for tests and embedders that need a literal fallback file.
AUTOSTART_CONTENT = _AUTOSTART_TEMPLATE.format(executable="atk-control")


def _desktop_exec(value: str) -> str:
    """Quote an Exec path only when the desktop-entry grammar needs it."""
    special = set(' \t\n"\'\\><~|&;$*?#()`%')
    escaped = value.replace("\\", "\\\\").replace("%", "%%")
    for character in ('"', "`", "$"):
        escaped = escaped.replace(character, "\\" + character)
    # Desktop files decode key-file escapes before parsing Exec arguments.
    escaped = escaped.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
    if any(character in special for character in value) or "\r" in value:
        return f'"{escaped}"'
    return value


def _launcher_command() -> str:
    """Choose a launcher that will still exist when the desktop starts it."""
    for variable in ("APPIMAGE", "ATK_CONTROL_LAUNCHER"):
        value = os.environ.get(variable)
        if value:
            return value
    found = _shutil().which("atk-control")
    if found:
        return found
    candidates = (
        Path.home() / ".local" / "bin" / "atk-control",
        Path("/usr/local/bin/atk-control"),
        Path("/usr/bin/atk-control"),
        Path(__file__).resolve().parent.parent / "atk-control",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return "atk-control"


def autostart_content() -> str:
    return _AUTOSTART_TEMPLATE.format(executable=_desktop_exec(_launcher_command()))


def autostart_supported() -> bool:
    """Flatpak cannot create a host autostart entry from its sandbox."""
    return not in_flatpak()


def _autostart_disabled(content: str) -> bool:
    """Respect the two desktop-entry fields that disable an autostart file."""
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lower()
        value = value.strip().strip('"').strip("'").lower()
        if key == "hidden" and value in ("true", "1", "yes"):
            return True
        if key == "x-gnome-autostart-enabled" and value in ("false", "0", "no"):
            return True
    return False


def is_autostart_enabled() -> bool:
    if not autostart_supported():
        return False
    path = autostart_path()
    if not path.exists():
        return False
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    return not _autostart_disabled(content)


def set_autostart(enabled: bool) -> bool:
    if not autostart_supported():
        return False
    path = autostart_path()
    try:
        if enabled:
            return _write_autostart(autostart_content())
        elif path.exists():
            path.unlink()
        return True
    except OSError:
        return False


def _write_autostart(content: str) -> bool:
    """Atomically replace an entry without widening existing permissions."""
    path = autostart_path()
    temporary: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix=".atk-control-autostart-", suffix=".desktop", dir=path.parent, text=True
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            try:
                mode = path.lstat().st_mode & 0o644
            except FileNotFoundError:
                mode = 0o644
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
        return True
    except OSError:
        return False
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def migrate_autostart() -> bool:
    """Refresh the known 0.9.22 launcher entry without touching custom files."""
    if not autostart_supported():
        return False
    path = autostart_path()
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return False
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    if content != AUTOSTART_CONTENT:
        return False
    current = autostart_content()
    if current == content:
        return False
    return _write_autostart(current)


def data_dir() -> Path:
    env = os.environ.get("ATK_CONTROL_DATA")
    if env:
        return Path(env)
    local = Path(__file__).resolve().parent.parent / "data"
    if local.exists():
        return local
    return Path("/usr/share/atk-control")


def in_flatpak() -> bool:
    """Check the runtime marker even if the launch environment was cleared."""
    return bool(os.environ.get("FLATPAK_ID") or Path("/.flatpak-info").is_file())


def __getattr__(name: str) -> Any:
    if name == "shutil":
        import shutil as _shutil

        globals()["shutil"] = _shutil
        return _shutil
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _shutil():
    return globals().get("shutil") or __getattr__("shutil")
