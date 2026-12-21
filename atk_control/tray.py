"""StatusNotifierItem tray icon with a compact quick-action menu.

Artwork and native-size pixmaps are supplied by tray_icons.
"""

from __future__ import annotations

import logging
import os
from typing import Callable

import dbus
import dbus.mainloop.glib
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop

from . import capabilities, devices
from .config import DEFAULT_TRAY_COLOR_MODE, DEFAULT_TRAY_STYLE, TRAY_COLOR_MODES, TRAY_STYLES
from .game_profiles import default_profile_names, profile_choice_label
from .state import MouseState
from .tray_icons import ICON_SIZE as ICON_SIZE
from .tray_icons import _argb_pixmap as _argb_pixmap
from .tray_icons import _stack_fill_count as _stack_fill_count
from .tray_icons import render_tray_icon as render_tray_icon
from .tray_icons import render_tray_pixmaps

logger = logging.getLogger(__name__)

SNI_IFACE = "org.kde.StatusNotifierItem"
MENU_IFACE = "com.canonical.dbusmenu"
WATCHER = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"

ID_STATUS = 1
ID_SEP1 = 2
ID_POLLING = 3
ID_DPI = 4
ID_PROFILE = 5
ID_MOTION = 6
ID_RIPPLE = 7
ID_SEP2 = 8
ID_OPEN = 9
ID_REFRESH = 10
ID_STYLE = 11
ID_QUIT = 12
ID_STRAIGHT = 13
ID_SESSION = 14
ID_POLLING_BASE = 30
ID_DPI_BASE = 40
ID_PROFILE_BASE = 60
ID_STYLE_BASE = 80

STYLE_KEYS = [key for key, _label in TRAY_STYLES]


def _dbus_pixmap(pixmap: list[tuple[int, int, bytes]]):
    """Convert raw ARGB tuples into the exact a(iiay) DBus type."""
    items = []
    for width, height, data in pixmap:
        items.append(dbus.Struct(
            (
                dbus.Int32(width),
                dbus.Int32(height),
                dbus.Array(data, signature="y"),
            ),
            signature="iiay",
        ))
    return dbus.Array(items, signature="(iiay)")


class TrayMenu(dbus.service.Object):
    """DBusMenu at the conventional /MenuBar path.

    Keeping the menu in a separate object is friendlier to hosts that do not
    like the menu sharing the StatusNotifierItem object path.
    """

    def __init__(self, bus_name, tray: "Tray") -> None:
        super().__init__(bus_name, "/MenuBar")
        self.tray = tray

    @dbus.service.method(MENU_IFACE, in_signature="iias", out_signature="u(ia{sv}av)")
    def GetLayout(self, parent_id, recursion_depth, property_names):
        return self.tray.GetLayout(parent_id, recursion_depth, property_names)

    @dbus.service.method(MENU_IFACE, in_signature="aias", out_signature="a(ia{sv})")
    def GetGroupProperties(self, ids, property_names):
        return self.tray.GetGroupProperties(ids, property_names)

    @dbus.service.method(MENU_IFACE, in_signature="is", out_signature="v")
    def GetProperty(self, item_id, name):
        return self.tray.GetProperty(item_id, name)

    @dbus.service.method(MENU_IFACE, in_signature="isvu", out_signature="")
    def Event(self, item_id, event_id, data, timestamp):
        return self.tray.Event(item_id, event_id, data, timestamp)

    @dbus.service.method(MENU_IFACE, in_signature="a(isvu)", out_signature="")
    def EventGroup(self, events):
        return self.tray.EventGroup(events)

    @dbus.service.method(MENU_IFACE, in_signature="i", out_signature="b")
    def AboutToShow(self, item_id):
        self.LayoutUpdated(self.tray._revision, item_id)
        return True

    @dbus.service.method(MENU_IFACE, in_signature="ai", out_signature="aiai")
    def AboutToShowGroup(self, ids):
        self.LayoutUpdated(self.tray._revision, 0)
        return (dbus.Array([], signature="i"), dbus.Array([], signature="i"))

    @dbus.service.signal(MENU_IFACE, signature="ui")
    def LayoutUpdated(self, revision, parent):
        return None

    @dbus.service.signal(MENU_IFACE, signature="a(ia{sv})a(ias)")
    def ItemsPropertiesUpdated(self, updated, removed):
        return None


class Tray(dbus.service.Object):
    """Small SNI host with a native DBusMenu quick panel."""

    profile_names = default_profile_names()

    def __init__(
        self,
        app_name: str,
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
        on_refresh: Callable[[], None],
        on_polling: Callable[[int], None],
        on_dpi: Callable[[int], None],
        on_motion: Callable[[bool], None],
        on_ripple: Callable[[bool], None],
        on_straight: Callable[[bool], None],
        on_profile: Callable[[int], None],
        on_style: Callable[[str], None],
        style: str = DEFAULT_TRAY_STYLE,
        on_unavailable: Callable[[], None] | None = None,
        color_mode: str = DEFAULT_TRAY_COLOR_MODE,
        status_colors: bool = True,
        on_end_session: Callable[[], None] | None = None,
        on_game_session_review: Callable[[], None] | None = None,
    ) -> None:
        DBusGMainLoop(set_as_default=True)
        self.bus = dbus.SessionBus()
        self.on_unavailable = on_unavailable
        self.bus.add_signal_receiver(
            self._on_name_owner_changed,
            signal_name="NameOwnerChanged",
            dbus_interface="org.freedesktop.DBus",
            bus_name="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
        )
        self.app_name = app_name
        self.on_open = on_open
        self.on_quit = on_quit
        self.on_refresh = on_refresh
        self.on_polling = on_polling
        self.on_dpi = on_dpi
        self.on_motion = on_motion
        self.on_ripple = on_ripple
        self.on_straight = on_straight
        self.on_profile = on_profile
        self.on_style = on_style
        self.on_end_session = on_end_session
        self.on_game_session_review = on_game_session_review
        self.style = style if style in STYLE_KEYS else DEFAULT_TRAY_STYLE
        self.color_mode = color_mode if color_mode in dict(TRAY_COLOR_MODES) else DEFAULT_TRAY_COLOR_MODE
        self.status_colors = status_colors
        self.state: MouseState | None = None
        self.connected = False
        self.caps = devices.default_capabilities()
        self.polling_rates = [125, 250, 500, 1000]
        self._dpi_values: list[int] = []
        self._message = "Waiting for an ATK/VXE mouse"
        self._game_session = None
        self._game_session_key: tuple[object, ...] | None = None
        self.profile_names = default_profile_names()
        self._icon = self._render_icon()
        self._icon_key: tuple[object, ...] = self._current_icon_key()
        self._menu_key: tuple[object, ...] | None = None
        self._revision = 1
        self._status = "Passive"
        self.visible = False
        self._want_visible = False
        self._sni_generation = 0
        self._flatpak_id = os.environ.get("FLATPAK_ID")

        # StatusNotifier hosts identify the item by this bus name.  Outside
        # Flatpak a PID-suffixed name avoids stale-instance collisions.  Inside
        # Flatpak the PID is always 2, so use the manifest-approved app name;
        # fall back to an app-scoped suffix if an old instance owns it.
        sni_name = self._next_sni_name()
        try:
            self.bus_name = dbus.service.BusName(sni_name, self.bus, do_not_queue=True)
        except dbus.DBusException:
            sni_name = self._next_sni_name()
            self.bus_name = dbus.service.BusName(sni_name, self.bus, do_not_queue=True)
        self._sni_name = sni_name
        dbus.service.Object.__init__(self, self.bus_name, "/StatusNotifierItem")
        self.menu = TrayMenu(self.bus_name, self)

    # -- lifecycle --------------------------------------------------------
    def _next_sni_name(self) -> str:
        self._sni_generation += 1
        if self._flatpak_id:
            return f"{self._flatpak_id}.StatusNotifierItem.g{self._sni_generation}"
        return f"org.kde.StatusNotifierItem-{os.getpid()}-{self._sni_generation}-1"

    def _on_name_owner_changed(self, name, old_owner, new_owner) -> None:
        if str(name) != WATCHER:
            return
        if new_owner:
            if self._want_visible and not self.visible:
                logger.info("StatusNotifierWatcher appeared; re-registering tray item")
                self.start()
        elif self.visible:
            logger.warning("StatusNotifierWatcher disappeared; waiting for it to return")
            self.visible = False

    def _notify_unavailable(self) -> None:
        callback = self.on_unavailable
        if callback is not None:
            try:
                callback()
            except Exception:
                logger.exception("tray-unavailable callback failed")

    def start(self) -> bool:
        """Register the tray item with StatusNotifierWatcher."""
        self._want_visible = True
        if self.visible and self.bus_name is not None:
            return True
        if self.bus_name is None:
            sni_name = self._next_sni_name()
            try:
                self.bus_name = dbus.service.BusName(
                    sni_name, self.bus, do_not_queue=True
                )
            except dbus.DBusException:
                return False
            self._sni_name = sni_name
        try:
            watcher = self.bus.get_object(WATCHER, WATCHER_PATH)
            watcher.RegisterStatusNotifierItem(
                self.bus_name.get_name(), dbus_interface=WATCHER
            )
        except dbus.DBusException as exc:
            try:
                watcher_present = bool(self.bus.name_has_owner(WATCHER))
            except dbus.DBusException:
                watcher_present = False
            if watcher_present:
                logger.exception("tray registration failed: %s", exc)
            else:
                logger.warning("tray watcher is not running: %s", exc)
                self._notify_unavailable()
            return False
        self.visible = True
        logger.info("tray item registered as %s", self.bus_name.get_name())
        return True

    def stop(self) -> None:
        """Remove the item from the panel without stopping the worker."""
        self._want_visible = False
        self.visible = False
        logger.info("tray item removed")
        old = self.bus_name
        self.bus_name = None
        if old is not None:
            name = old.get_name()
            try:
                self.bus.release_name(name)
            except dbus.DBusException:
                pass
            # Each start() uses a fresh generated bus name, so the old
            # BusName object can be released normally; no GC dependence.
            del old

    def show_error(self, message: str) -> None:
        """Surface a transient failure in the tray tooltip."""
        if not self.visible:
            return
        self._message = f"{self.app_name}: {message}"
        self._emit("NewToolTip")
        self._emit("NewTitle")

    def set_visible(self, visible: bool) -> bool:
        if visible:
            return self.start()
        self.stop()
        return False

    def set_profile_names(self, names: tuple[str, ...]) -> None:
        """Refresh local submenu labels even without a telemetry change.

        The DBusMenu revision is bumped so a host that cached the previous
        layout asks for it again.  No profile is switched here.
        """
        names = tuple(names)
        if names == self.profile_names:
            return
        self.profile_names = names
        if not self.visible or not self.connected or not self.state:
            return
        self._menu_key = None
        self._revision += 1
        self.menu.LayoutUpdated(self._revision, 0)
        self._emit_menu_properties()

    def set_game_session(self, view) -> None:
        """Refresh the single optional End-session tray action."""
        key = None
        if view is not None:
            key = (
                getattr(view, "phase", None),
                getattr(view, "source", None),
                getattr(view, "baseline", None),
                getattr(view, "target", None),
                getattr(view, "can_end", None),
                getattr(view, "auto_enabled", None),
            )
        if key == getattr(self, "_game_session_key", None):
            return
        self._game_session = view
        self._game_session_key = key
        self._menu_key = None
        self._revision += 1
        if getattr(self, "menu", None) is not None:
            self.menu.LayoutUpdated(self._revision, 0)
            self._emit_menu_properties()

    def update(self, state: MouseState | None, connected: bool,
               message: str | None = None,
               caps: devices.Capabilities | None = None) -> None:
        self.state = state
        self.connected = connected and state is not None
        message_before = self._message
        status_before = self._status
        if self.connected and state is not None:
            if caps is not None:
                # The worker snapshot already carries the controller's
                # per-model adjustments; rebuilding here lost them and used
                # the v1 model table for 0xFF05 mice.
                self.caps = caps
            else:
                self.caps = capabilities.snapshot_ranges(state)
            self.polling_rates = self.caps.polling_rates
            self._message = (
                f"{state.connected_name} — {state.battery if state.battery is not None else '?'}% · "
                f"{state.link_label}" + (", charging" if state.charging else "")
            )
            self._status = "Active"
        else:
            self._message = message or "No ATK/VXE mouse connected"
            self._status = "Passive"
        icon_key = self._current_icon_key()
        if icon_key != self._icon_key:
            self._icon = self._render_icon()
            self._icon_key = icon_key
            self._emit("NewIcon")
        if self._message != message_before:
            self._emit("NewToolTip")
            self._emit("NewTitle")
        if self._status != status_before:
            self.NewStatus(self._status)
        menu_key = (
            self.connected,
            self.style,
            tuple(self.polling_rates),
            self._rate(),
            tuple(self._dpi_menu_values()),
            state.profile if state else None,
            state.stage_count if state else None,
            state.active_stage if state else None,
            state.motion_sync if state else None,
            state.ripple_control if state else None,
            state.straight_line if state else None,
            tuple(state.feature_access.items()) if state else (),
            state.read_only if state else None,
            state.telemetry_only if state else None,
            state.dpi_writable if state else None,
            tuple(self.profile_names),
            getattr(self, "_game_session_key", None),
            self._message,
        )
        if menu_key != self._menu_key:
            self._menu_key = menu_key
            self._revision += 1
            self.menu.LayoutUpdated(self._revision, 0)
            self._emit_menu_properties()

    def _current_icon_key(self):
        return (self.style, self.connected,
                self.state.battery if self.state else None,
                self.state.charging if self.state else None,
                self.color_mode, self.status_colors)

    def _render_icon(self):
        return render_tray_pixmaps(
            self.state, self.connected, self.style,
            color_mode=self.color_mode, status_colors=self.status_colors,
        )

    def set_appearance(self, color_mode: str, status_colors: bool) -> None:
        if color_mode not in dict(TRAY_COLOR_MODES):
            return
        if (self.color_mode, self.status_colors) == (color_mode, status_colors):
            return
        self.color_mode = color_mode
        self.status_colors = status_colors
        self._icon = self._render_icon()
        self._icon_key = self._current_icon_key()
        self._emit("NewIcon")

    def set_style(self, style: str) -> None:
        if style not in STYLE_KEYS:
            return
        if style == self.style:
            # The host may have toggled its radio action locally before
            # sending the click. Reassert the real state.
            self._emit_menu_properties()
            return
        self.style = style
        self._icon = self._render_icon()
        self._icon_key = self._current_icon_key()
        self._menu_key = None
        self._revision += 1
        self._emit("NewIcon")
        self.menu.LayoutUpdated(self._revision, ID_STYLE)
        self._emit_menu_properties()

    def _toggle_property_updates(self) -> list[tuple[int, dbus.Dictionary]]:
        """Current state of every checkable menu item.

        Radio items are not guaranteed to be exclusive on the host side:
        libdbusmenu-qt (KDE) creates a separate QActionGroup per radio action
        and lets the clicked QAction toggle itself. Reassert all states after
        a click so only the real selection stays checked.
        """
        updates: list[tuple[int, dbus.Dictionary]] = []
        connected = self.connected and self.state is not None

        def add(item_id: int, selected: bool) -> None:
            updates.append((
                item_id,
                dbus.Dictionary(
                    {"toggle-state": dbus.Int32(1 if selected else 0)},
                    signature="sv",
                ),
            ))

        for hz in self.polling_rates:
            add(ID_POLLING_BASE + hz, connected and self._rate() == hz)
        for index, value in enumerate(self._dpi_menu_values()):
            add(ID_DPI_BASE + index, connected and self._dpi() == value)
        if connected and self.state is not None and self.state.profile:
            for number in range(1, 5):
                add(ID_PROFILE_BASE + number, self.state.profile == number)
        for key in STYLE_KEYS:
            add(ID_STYLE_BASE + STYLE_KEYS.index(key), key == self.style)
        add(ID_MOTION, connected and bool(self.state and self.state.motion_sync))
        add(ID_RIPPLE, connected and bool(self.state and self.state.ripple_control))
        add(ID_STRAIGHT, connected and bool(self.state and self.state.straight_line))
        return updates

    def _emit_menu_properties(self) -> None:
        if getattr(self, "menu", None) is None:
            return
        try:
            updated = dbus.Array(
                [
                    dbus.Struct(
                        (dbus.Int32(item_id), properties),
                        signature="ia{sv}",
                    )
                    for item_id, properties in self._toggle_property_updates()
                ],
                signature="(ia{sv})",
            )
            self.menu.ItemsPropertiesUpdated(
                updated, dbus.Array([], signature="(ias)")
            )
        except Exception:
            logger.exception("failed to update tray menu properties")

    def _emit(self, signal: str) -> None:
        try:
            getattr(self, signal)()
        except Exception:
            logger.exception("failed to emit tray signal %s", signal)

    # -- SNI properties ---------------------------------------------------
    @dbus.service.method(SNI_IFACE, in_signature="ii", out_signature="")
    def Activate(self, x, y):
        self.on_open()

    @dbus.service.method(SNI_IFACE, in_signature="ii", out_signature="")
    def SecondaryActivate(self, x, y):
        self.on_refresh()

    @dbus.service.method(SNI_IFACE, in_signature="is", out_signature="")
    def Scroll(self, delta, orientation):
        return None

    @dbus.service.method(SNI_IFACE, in_signature="ii", out_signature="")
    def ContextMenu(self, x, y):
        return None

    @dbus.service.method(SNI_IFACE, in_signature="s", out_signature="")
    def ProvideXdgActivationToken(self, token):
        return None

    @dbus.service.signal(SNI_IFACE, signature="")
    def NewIcon(self):
        return None

    @dbus.service.signal(SNI_IFACE, signature="")
    def NewToolTip(self):
        return None

    @dbus.service.signal(SNI_IFACE, signature="")
    def NewTitle(self):
        return None

    @dbus.service.signal(SNI_IFACE, signature="s")
    def NewStatus(self, status):
        return None

    def _sni_properties(self):
        pixmap = _dbus_pixmap(self._icon)
        tooltip = dbus.Struct(
            (
                dbus.String(self._message),
                pixmap,
                dbus.String(self.app_name),
                dbus.String(self._message),
            ),
            signature="sa(iiay)ss",
        )
        values = {
            "Category": dbus.String("ApplicationStatus"),
            "Id": dbus.String("atk-control"),
            "Title": dbus.String(self.app_name),
            "Status": dbus.String(self._status),
            # Empty IconName makes hosts use the dynamic IconPixmap instead of
            # the static application icon (which has no battery digits).
            "IconName": dbus.String(""),
            "IconPixmap": pixmap,
            "OverlayIconName": dbus.String(""),
            "OverlayIconPixmap": dbus.Array([], signature="(iiay)"),
            "AttentionIconName": dbus.String(""),
            "AttentionIconPixmap": dbus.Array([], signature="(iiay)"),
            "AttentionMovieName": dbus.String(""),
            "ToolTip": tooltip,
            # Left click activates the window; right click opens the DBus menu.
            "ItemIsMenu": dbus.Boolean(False),
            "Menu": dbus.ObjectPath("/MenuBar"),
            "IconThemePath": dbus.String(""),
        }
        return dbus.Dictionary(values, signature="sv")

    @dbus.service.method("org.freedesktop.DBus.Properties",
                         in_signature="ss", out_signature="v")
    def Get(self, interface, prop):
        props = self._sni_properties()
        if prop not in props:
            raise dbus.exceptions.DBusException(
                f"org.freedesktop.DBus.Error.UnknownProperty: {prop}"
            )
        return props[prop]

    @dbus.service.method("org.freedesktop.DBus.Properties",
                         in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        return self._sni_properties()

    @dbus.service.method("org.freedesktop.DBus.Properties",
                         in_signature="ssv", out_signature="")
    def Set(self, interface, prop, value):
        return None

    @dbus.service.signal("org.freedesktop.DBus.Properties", signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        return None

    # -- menu -------------------------------------------------------------
    def _rate(self) -> int:
        return self.state.polling_rate if self.state else 1000

    def _dpi(self) -> int:
        return self.state.dpi if self.state else 1600

    def _dpi_menu_values(self) -> list[int]:
        current = self._dpi()
        candidates = {current, 100, 200, 400, 800, 1600, 3200, 6400}
        options = self.caps.dpi_options if self.caps else None
        if self.caps is not None:
            candidates.add(self.caps.sensor.min_dpi)
            candidates.add(self.caps.sensor.max_dpi)
        if options:
            candidates = {value for value in candidates if value in options or value == current}
        return sorted(candidates)

    @staticmethod
    def _menu_label(text: str) -> str:
        """Escape underscores so host mnemonics never consume profile names."""
        return text.replace("_", "__")

    def _items(self) -> list[dict]:
        state = self.state
        connected = self.connected and state is not None
        if state is not None:
            writable = bool(
                connected and not state.read_only and not state.telemetry_only
            )
        else:
            writable = False

        def permitted(key: str) -> bool:
            return bool(writable and state and (not state.feature_access or state.can_write(key)))

        dpi_writable = bool(state and state.dpi_writable and permitted("dpi"))
        items: list[dict] = [
            {"id": ID_STATUS, "label": self._message, "enabled": False},
            {"id": ID_SEP1, "type": "separator"},
        ]
        children = []
        for hz in self.polling_rates:
            children.append({
                "id": ID_POLLING_BASE + hz,
                "label": f"{hz} Hz",
                "enabled": permitted("polling"),
                "toggle-type": "radio",
                "toggle-state": 1 if connected and self._rate() == hz else 0,
            })
        items.append({
            "id": ID_POLLING,
            "label": "Polling rate",
            "enabled": permitted("polling"),
            "children": children,
            "children-display": "submenu",
        })
        dpi_children = []
        self._dpi_values = self._dpi_menu_values()
        for index, value in enumerate(self._dpi_values):
            dpi_children.append({
                "id": ID_DPI_BASE + index,
                "label": f"{value} DPI",
                "enabled": dpi_writable,
                "toggle-type": "radio",
                "toggle-state": 1 if connected and self._dpi() == value else 0,
            })
        items.append({
            "id": ID_DPI,
            "label": "Active DPI",
            "enabled": dpi_writable,
            "children": dpi_children,
            "children-display": "submenu",
        })
        if connected and state is not None and state.profile:
            profile_children = []
            for number in range(1, 5):
                profile_children.append({
                    "id": ID_PROFILE_BASE + number,
                    "label": self._menu_label(
                        profile_choice_label(self.profile_names, number)
                    ),
                    "enabled": permitted("profile"),
                    "toggle-type": "radio",
                    "toggle-state": 1 if state.profile == number else 0,
                })
            items.append({
                "id": ID_PROFILE,
                "label": self._menu_label(
                    profile_choice_label(self.profile_names, state.profile)
                ),
                "enabled": permitted("profile"),
                "children": profile_children,
                "children-display": "submenu",
            })
        session = getattr(self, "_game_session", None)
        if session is not None and getattr(session, "phase", None) == "review":
            items.append({
                "id": ID_SESSION,
                "label": "Previous gaming session needs review",
                "enabled": True,
            })
        elif (
            session is not None
            and getattr(session, "phase", None) in ("starting", "active", "ending")
            and getattr(session, "source", None) in ("manual", "gamemode", "linked")
        ):
            if getattr(session, "can_end", False) and getattr(session, "baseline", None):
                label = (
                    "End gaming session · restore "
                    + profile_choice_label(
                        self.profile_names, int(session.baseline)
                    )
                )
            else:
                label = "Gaming session · switching"
            items.append({
                "id": ID_SESSION,
                "label": self._menu_label(label),
                "enabled": bool(getattr(session, "can_end", False)),
            })
        items.append({
            "id": ID_MOTION,
            "label": "Motion Sync",
            "enabled": permitted("motion_sync") and state is not None and state.motion_sync is not None,
            "toggle-type": "checkmark",
            "toggle-state": 1 if connected and state is not None and state.motion_sync else 0,
        })
        items.append({
            "id": ID_RIPPLE,
            "label": "Ripple control",
            "enabled": permitted("ripple") and state is not None and state.ripple_control is not None,
            "toggle-type": "checkmark",
            "toggle-state": 1 if connected and state is not None and state.ripple_control else 0,
        })
        items.append({
            "id": ID_STRAIGHT,
            "label": "Straight-line correction",
            "enabled": permitted("straight_line") and state is not None and state.straight_line is not None,
            "toggle-type": "checkmark",
            "toggle-state": 1 if connected and state is not None and state.straight_line else 0,
        })
        items.append({"id": ID_SEP2, "type": "separator"})
        items.append({"id": ID_OPEN, "label": "Open ATK Control", "enabled": True})
        items.append({"id": ID_REFRESH, "label": "Refresh", "enabled": True})
        style_children = []
        for key, label in TRAY_STYLES:
            style_children.append({
                "id": ID_STYLE_BASE + STYLE_KEYS.index(key),
                "label": label,
                "enabled": True,
                "toggle-type": "radio",
                "toggle-state": 1 if key == self.style else 0,
            })
        items.append({
            "id": ID_STYLE,
            "label": "Tray icon",
            "enabled": True,
            "children": style_children,
            "children-display": "submenu",
        })
        items.append({"id": ID_QUIT, "label": "Quit", "enabled": True})
        return items

    def _by_id(self, item_id: int) -> dict | None:
        for item in self._items():
            if item["id"] == item_id:
                return item
            for child in item.get("children", []):
                if child["id"] == item_id:
                    return child
        return None

    @staticmethod
    def _props(item: dict) -> dict:
        props = {
            "label": item.get("label", ""),
            "enabled": item.get("enabled", True),
            "visible": True,
        }
        if item.get("type") == "separator":
            props["type"] = "separator"
        if item.get("toggle-type"):
            props["toggle-type"] = item["toggle-type"]
            props["toggle-state"] = item.get("toggle-state", 0)
        if item.get("children-display"):
            props["children-display"] = item["children-display"]
        return props

    def _layout_struct(self, item: dict, revision: int):
        # DBusMenu's layout is recursive: each child is a *variant* wrapping
        # another (ia{sv}av) node. Returning a(ia{sv}av) here silently yields
        # an empty menu in Plasma.
        children = []
        for child in item.get("children", []):
            node = self._layout_struct(child, revision)
            children.append(
                dbus.Struct(tuple(node), signature="(ia{sv}av)", variant_level=1)
            )
        return dbus.Struct(
            (
                dbus.Int32(item["id"]),
                dbus.Dictionary(self._props(item), signature="sv"),
                dbus.Array(children, signature="v"),
            ),
            signature="(ia{sv}av)",
        )

    @dbus.service.method(MENU_IFACE, in_signature="iias", out_signature="u(ia{sv}av)")
    def GetLayout(self, parent_id, recursion_depth, property_names):
        # DBusMenu GetLayout has two out arguments: the revision and the
        # recursive layout.  Omitting the revision makes hosts parse an empty
        # menu even though the layout itself is valid.
        if parent_id in (0, -1):
            root = {"id": 0, "children": self._items(), "children-display": "submenu"}
            layout = self._layout_struct(root, self._revision)
        else:
            item = self._by_id(parent_id)
            if item is None:
                item = {"id": 0, "children": []}
            layout = self._layout_struct(item, self._revision)
        return (dbus.UInt32(self._revision), layout)

    @dbus.service.method(MENU_IFACE, in_signature="aias", out_signature="a(ia{sv})")
    def GetGroupProperties(self, ids, property_names):
        result = []
        for item_id in ids:
            item = self._by_id(item_id)
            if item is not None:
                result.append(dbus.Struct(
                    (dbus.Int32(item_id), dbus.Dictionary(self._props(item), signature="sv")),
                    signature="(ia{sv})",
                ))
        return result

    @dbus.service.method(MENU_IFACE, in_signature="is", out_signature="v")
    def GetProperty(self, item_id, name):
        item = self._by_id(item_id)
        props = self._props(item) if item else {}
        return dbus.Dictionary(props, signature="sv").get(name, "")

    @dbus.service.method(MENU_IFACE, in_signature="isvu", out_signature="")
    def Event(self, item_id, event_id, data, timestamp):
        if event_id != "clicked":
            return
        if item_id == ID_OPEN:
            self.on_open()
        elif item_id == ID_REFRESH:
            self.on_refresh()
        elif item_id == ID_SESSION:
            session = getattr(self, "_game_session", None)
            if getattr(session, "phase", None) == "review":
                if self.on_game_session_review is not None:
                    self.on_game_session_review()
            elif self.on_end_session is not None:
                self.on_end_session()
        elif item_id == ID_QUIT:
            self.on_quit()
        elif item_id == ID_MOTION and self.state is not None:
            self.on_motion(not bool(self.state.motion_sync))
        elif item_id == ID_RIPPLE and self.state is not None:
            self.on_ripple(not bool(self.state.ripple_control))
        elif item_id == ID_STRAIGHT and self.state is not None:
            self.on_straight(not bool(self.state.straight_line))
        elif item_id - ID_POLLING_BASE in self.polling_rates:
            self.on_polling(item_id - ID_POLLING_BASE)
        elif 0 <= item_id - ID_DPI_BASE < len(self._dpi_values):
            self.on_dpi(self._dpi_values[item_id - ID_DPI_BASE])
        elif ID_PROFILE_BASE < item_id < ID_PROFILE_BASE + 5:
            self.on_profile(item_id - ID_PROFILE_BASE)
        elif ID_STYLE_BASE <= item_id < ID_STYLE_BASE + len(STYLE_KEYS):
            self.on_style(STYLE_KEYS[item_id - ID_STYLE_BASE])
        self._emit_menu_properties()

    @dbus.service.method(MENU_IFACE, in_signature="a(isvu)", out_signature="")
    def EventGroup(self, events):
        for event in events:
            try:
                item_id, event_id, data, timestamp = event
                if event_id == "clicked":
                    self.Event(item_id, event_id, data, timestamp)
            except Exception:
                logger.exception("tray menu event failed")
                continue

    @dbus.service.method(MENU_IFACE, in_signature="i", out_signature="b")
    def AboutToShow(self, item_id):
        self.LayoutUpdated(self._revision, item_id)
        return True

    @dbus.service.method(MENU_IFACE, in_signature="ai", out_signature="aiai")
    def AboutToShowGroup(self, ids):
        self.LayoutUpdated(self._revision, 0)
        return (dbus.Array([], signature="i"), dbus.Array([], signature="i"))

    @dbus.service.signal(MENU_IFACE, signature="ui")
    def LayoutUpdated(self, revision, parent):
        return None

    @dbus.service.signal(MENU_IFACE, signature="a(ia{sv})a(ias)")
    def ItemsPropertiesUpdated(self, updated, removed):
        return None
