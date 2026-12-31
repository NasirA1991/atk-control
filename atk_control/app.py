"""Application entry point: worker, window and tray wiring."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import config  # noqa: E402
from .game_profiles import (  # noqa: E402
    GameProfileService,
    GameProfileStore,
    default_profile_names,
    effective_target_slot,
    pairing_token_status,
    profile_name,
)
from .game_session import AutoRule, GameSessionManager  # noqa: E402
from .logging_setup import configure as configure_logging  # noqa: E402
from .protocol import DeviceInfo  # noqa: E402
from .state import MouseState  # noqa: E402
from .worker import DemoWorker, DeviceWorker, RequestGuard  # noqa: E402

if TYPE_CHECKING:
    from .game_detection import TitleDetectionController, TitleDetectionRule
    from .tray import Tray
    from .ui import MainWindow

logger = logging.getLogger(__name__)


class AtkApplication(Adw.Application):
    def __init__(self, start_hidden: bool = False, use_tray: bool = True,
                 page: str | None = None, demo: bool = False) -> None:
        super().__init__(application_id=config.APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.start_hidden = start_hidden
        self.use_tray = use_tray
        self.page = page
        self.demo = demo
        self.window: MainWindow | None = None
        self.tray: Tray | None = None
        self.worker: DemoWorker | DeviceWorker | None = None
        self._held = False
        self._quitting = False
        self._activated_once = False
        self._latest_state: MouseState | None = None
        self._latest_generation: int | None = None
        self._latest_link: tuple[bool, str | None] = (False, None)
        self._low_battery_notified: set[str] = set()
        self._setting_sample: tuple | None = None
        self._tray_fallback_shown = False
        self._last_error_notification = 0.0
        self._permission_prompted = False
        self._preferences_cache: tuple[tuple[int, int, int] | None, dict] | None = None
        self.profile_store: GameProfileStore | None = None
        self.profile_service: GameProfileService | None = None
        self.game_session: GameSessionManager | None = None
        self.game_detection: TitleDetectionController | None = None
        self._quit_after_restore = False
        self._quit_dialog: Adw.AlertDialog | None = None
        GLib.set_application_name(config.APP_NAME)
        GLib.set_prgname("atk-control")
        self.connect("startup", self._on_startup)
        self.connect("activate", self._on_activate)

    # -- startup -----------------------------------------------------------
    def _on_startup(self, _app) -> None:
        self._install_icon_path()
        self._add_actions()
        if not self.demo:
            config.migrate_autostart()
        preferences = self._preferences()
        try:
            store = GameProfileStore.load()
            service = GameProfileService(store)
            service.on_change = self._profile_service_changed
            self.profile_store = store
            self.profile_service = service
        except Exception:
            # The store validates its own format.  An unexpected failure must
            # not prevent the mouse from remaining usable.
            logger.exception("local game profiles unavailable")
        live = float(preferences.get("live_refresh_seconds", 3.0))
        full = float(preferences.get("full_refresh_seconds", 30.0))
        if self.demo:
            self.worker = DemoWorker(
                self._state_from_thread, self._link_from_thread, self._toast_from_thread,
                live_seconds=live, full_seconds=full,
            )
        else:
            self.worker = DeviceWorker(
                self._state_from_thread, self._link_from_thread, self._toast_from_thread,
                live_seconds=live, full_seconds=full,
            )
        if self.worker is None:
            raise RuntimeError("no worker could be created")
        if self.profile_service is not None:
            try:
                self.game_session = GameSessionManager(
                    worker=self.worker,
                    rule_provider=self._game_auto_rule,
                    on_change=self._game_session_changed,
                    on_notice=self._game_session_notice,
                    slot_label=self._game_slot_label,
                )
            except Exception:
                logger.exception("game-session controller unavailable")
                self.game_session = None
            if (
                not self.demo
                and not config.in_flatpak()
                and self.profile_store is not None
                and self.profile_store.has_detection_enabled()
            ):
                self.ensure_game_detection()
        self.worker.start()

        if not self.use_tray:
            return
        try:
            from .tray import Tray

            preferences = self._preferences()
            tray = Tray(
                app_name=config.APP_NAME,
                on_open=self._show_window,
                on_quit=self._quit,
                on_refresh=self._refresh,
                on_polling=self._tray_polling,
                on_dpi=self._tray_dpi,
                on_motion=self._tray_motion,
                on_ripple=self._tray_ripple,
                on_straight=self._tray_straight,
                on_profile=self._tray_profile,
                on_style=self._tray_style,
                style=preferences.get("tray_icon_style", config.DEFAULT_TRAY_STYLE),
                color_mode=preferences.get(
                    "tray_color_mode", config.DEFAULT_TRAY_COLOR_MODE
                ),
                status_colors=preferences.get("tray_status_colors", True),
                on_unavailable=self._tray_unavailable,
                on_end_session=self._end_game_session,
                on_game_session_review=self._review_game_session,
            )
            self.tray = tray
            if self.game_session is not None:
                setter = getattr(tray, "set_game_session", None)
                if callable(setter):
                    setter(self.game_session.view)
            self.hold()
            self._held = True
            self._start_tray(tray)
        except Exception as exc:  # tray is optional
            logger.exception("tray unavailable: %s", exc)

    def _start_tray(self, tray) -> None:
        # Register even when no mouse is connected: a missing tray host
        # must show the fallback window rather than leave no usable UI.
        if tray.start():
            if self._latest_link[0] and self._latest_state is not None:
                tray.update(self._latest_state, True, caps=self._caps())
        elif not self._tray_fallback_shown:
            self._tray_unavailable()

    def _install_icon_path(self) -> None:
        display = Gdk.Display.get_default()
        if display is not None:
            theme = Gtk.IconTheme.get_for_display(display)
            icons = config.data_dir() / "icons"
            if icons.exists():
                theme.add_search_path(str(icons))
        Gtk.Window.set_default_icon_name("atk-control")

    def _add_actions(self) -> None:
        actions = (
            ("refresh", lambda *_: self._refresh()),
            ("quit", lambda *_: self._quit()),
            ("show", lambda *_: self._show_window()),
            ("about", lambda *_: self._about()),
            ("web-driver", lambda *_: self._open_web_driver()),
        )
        for name, callback in actions:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)

        style = Gio.SimpleAction.new_stateful(
            "tray-style",
            GLib.VariantType.new("s"),
            GLib.Variant.new_string(self._preferences().get("tray_icon_style", config.DEFAULT_TRAY_STYLE)),
        )
        style.connect("activate", self._on_tray_style_action)
        self.add_action(style)

        autostart = Gio.SimpleAction.new_stateful(
            "autostart",
            None,
            GLib.Variant.new_boolean(config.is_autostart_enabled()),
        )
        autostart.set_enabled(config.autostart_supported())
        autostart.connect("activate", self._on_autostart_action)
        self.add_action(autostart)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("app.refresh", ["<Control>r"])

    # -- activation --------------------------------------------------------
    def _on_activate(self, _app) -> None:
        first = not self._activated_once
        self._activated_once = True
        if first and self.start_hidden and self.tray is not None:
            return
        window = self._ensure_window()
        window.set_visible(True)
        window.present()

    def _ensure_window(self) -> MainWindow:
        if self.window is None:
            if self.worker is None:
                raise RuntimeError("the device worker has not started")
            from .ui import MainWindow

            self.window = MainWindow(
                self.worker,
                initial_page=self.page,
                profile_service=self._profile_service(),
            )
            self.window.game_session = self.game_session
            self.window.game_detection = self.game_detection
            self.window.set_icon_name("atk-control")
            self.window.connect("close-request", self._on_close_request)
            self.window.connect("notify::visible", self._on_window_visibility)
            self.add_window(self.window)
            self.window.on_link(*self._latest_link)
            if self._latest_state is not None:
                self.window.on_state(
                    self._latest_state, set(), caps=self._caps(), generation=self._latest_generation
                )
            self.window.on_profiles_changed()
            if self.game_session is not None:
                self.window.on_game_session_changed(self.game_session.view)
            if self.game_detection is not None:
                self.window.on_game_detection_changed(self.game_detection.view)
        return self.window

    def _on_close_request(self, window) -> bool:
        if self.tray is not None and self.tray.visible and not self._quitting:
            window.set_visible(False)
            return True
        if self._quitting:
            return False
        # With no tray item there is nowhere to hide to; closing the window
        # exits rather than leaving an invisible process behind.  An owned
        # gaming session gets a guarded return first.
        self._request_quit()
        return True

    def _on_window_visibility(self, window, _param) -> None:
        if self.worker is not None:
            self.worker.set_foreground(bool(window.get_visible()))

    # -- thread dispatch ---------------------------------------------------
    def _state_from_thread(self, state, changed) -> None:
        generation = getattr(self.worker, "generation", None)
        connection_generation = getattr(
            self.worker, "connection_generation", generation
        )
        GLib.idle_add(
            self._apply_state, state, changed, generation, connection_generation
        )

    def _link_from_thread(self, connected: bool, error: str | None) -> None:
        generation = getattr(self.worker, "generation", None)
        GLib.idle_add(self._apply_link, connected, error, generation)

    def _caps(self):
        """The worker's capability snapshot, never a local rebuild."""
        return self.worker.capabilities if self.worker is not None else None

    def _preferences(self) -> dict:
        """Cache parsed preferences until the config file changes."""
        cache = getattr(self, "_preferences_cache", None)
        try:
            info = config.config_path().stat()
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
        except OSError:
            stamp = None
        if cache is None or cache[0] != stamp:
            cache = (stamp, config.load())
            self._preferences_cache = cache
        return cache[1]

    def _toast_from_thread(self, message: str) -> None:
        GLib.idle_add(self._apply_toast, message)

    def _profile_service(self) -> GameProfileService | None:
        return getattr(self, "profile_service", None)

    def _profile_names(self) -> tuple[str, ...]:
        service = self._profile_service()
        return service.names if service is not None else default_profile_names()

    def _worker_device_info(self) -> DeviceInfo | None:
        info = getattr(self.worker, "device_info", None)
        return info if isinstance(info, DeviceInfo) else None

    def _sync_tray_profile_names(self) -> None:
        """Update the tray submenu labels without changing the hardware state."""
        tray = getattr(self, "tray", None)
        setter = getattr(tray, "set_profile_names", None)
        if callable(setter):
            try:
                setter(self._profile_names())
            except Exception:
                logger.exception("failed to update local profile labels in the tray")

    def _profile_service_changed(self) -> None:
        """A local name/identity edit succeeded; refresh local surfaces only."""
        manager = getattr(self, "game_session", None)
        if manager is not None:
            try:
                manager.refresh_rule()
            except Exception:
                logger.exception("could not refresh the game-session rule")
        detection = getattr(self, "game_detection", None)
        service = self._profile_service()
        if detection is None and service is not None and service.detection_enabled():
            detection = self.ensure_game_detection()
        if detection is not None:
            try:
                detection.set_link(self._latest_link[0])
                detection.refresh_rule()
            except Exception:
                logger.exception("could not update the game-detection rule")
        if self.window is not None:
            self.window.on_profiles_changed()
        self._sync_tray_profile_names()

    def _game_auto_rule(self) -> AutoRule | None:
        """Return the per-enrollment opt-in rule for the connected mouse."""
        service = self._profile_service()
        if service is None or service.active_id is None:
            return None
        automation = service.store.automation(service.active_id)
        if self.window is not None and self.window._state is not None:
            current = self.window._state.profile
        elif self.worker is not None:
            current = self.worker.state.profile
        else:
            current = None
        linked = bool(
            service.launch_mode() == 2 and self.game_detection is not None
            and not config.in_flatpak() and not self.demo and not automation.get("enabled")
        )
        return AutoRule(
            enrollment_id=service.active_id,
            identity=service.identity,
            enabled=bool(
                service.store.writable and service.identity is not None
                and service.identity.has_strong and (linked or automation.get("enabled", False))
            ),
            target=effective_target_slot(automation.get("target"), current),
            source="linked" if linked else "gamemode",
        )

    def ensure_game_detection(self) -> TitleDetectionController | None:
        """Lazily create the title-detection controller when needed."""
        existing = getattr(self, "game_detection", None)
        if existing is not None:
            return existing
        if self.demo or config.in_flatpak() or self._profile_service() is None:
            return None
        from .game_detection import TitleDetectionController
        from .game_files import GameObserver

        try:
            controller = TitleDetectionController(
                rule_provider=self._game_detection_rule,
                on_change=self._game_detection_changed,
                observer_factories=(
                    GameObserver,
                    lambda callback, wanted: GameObserver(callback, wanted, fallback=True),
                ),
            )
        except Exception:
            logger.exception("game-detection observer unavailable")
            self.game_detection = None
            return None
        self.game_detection = controller
        try:
            controller.set_link(self._latest_link[0])
            controller.refresh_rule()
        except Exception:
            logger.exception("could not synchronize the game-detection rule")
        if self.window is not None:
            self.window.game_detection = controller
        return controller

    def _game_detection_rule(self) -> TitleDetectionRule:
        """Return the active enrollment's opt-in and linked games."""
        from .game_detection import TitleDetectionRule, TitleLink

        service = self._profile_service()
        if (
            service is None
            or service.active_id is None
            or not service.store.writable
            or not service.detection_enabled()
        ):
            return TitleDetectionRule()
        return TitleDetectionRule(
            enabled=service.detection_enabled(),
            automatic=service.launch_mode() == 2,
            enrollment_id=service.active_id,
            links=tuple(
                TitleLink(provider, provider_id, title, slot)
                for provider, provider_id, title, slot in service.detection_links()
            ),
        )

    def _game_slot_label(self, slot: int) -> str:
        return profile_name(self._profile_names(), slot)

    def _game_session_changed(self, view) -> None:
        if self.window is not None:
            self.window.on_game_session_changed(view)
        setter = getattr(self.tray, "set_game_session", None)
        if callable(setter):
            try:
                setter(view)
            except Exception:
                logger.exception("could not update the tray game-session item")
        self._continue_quit_after_restore()

    def _game_detection_changed(self, view) -> None:
        if self.game_session is not None:
            self.game_session.on_titles(view)
        if self.window is not None:
            self.window.on_game_detection_changed(view)

    def _game_session_notice(self, message: str) -> None:
        # Worker outcomes are already dispatched onto the main loop.
        self._toast_from_thread(message)

    def _end_game_session(self) -> None:
        manager = getattr(self, "game_session", None)
        if manager is None:
            return
        if not manager.end_session():
            self._toast_from_thread(
                manager.view.message or "Could not end the gaming session."
            )

    def _review_game_session(self) -> None:
        self._show_window("game_profiles")

    @staticmethod
    def _battery_device_key(state: MouseState) -> str:
        if state.cid is not None and state.mid is not None:
            return f"{state.cid}:{state.mid}"
        return (
            f"{state.vendor_id:04x}:{state.product_id:04x}:"
            f"{state.usb_name or state.model_name}"
        )

    def _notify_setting_changes(self, state: MouseState, preferences: dict, generation) -> None:
        dpi_alert = preferences.get("dpi_notifications", False)
        profile_alert = preferences.get("profile_notifications", False)
        if state.telemetry_only or state.receiver_online is False:
            self._setting_sample = None
            return
        key = (generation, state.protocol, state.vendor_id, state.product_id,
               state.cid, state.mid, state.rf_id)
        dpi = (state.dpi, state.dpi_y) if state.stages_observed else None
        slot = state.profile if state.profile in (1, 2, 3, 4) else None
        previous = getattr(self, "_setting_sample", None)
        self._setting_sample = (key, dpi, slot)
        if not (dpi_alert or profile_alert) or previous is None or previous[0] != key:
            return
        title = state.connected_name
        changes = []
        if profile_alert and slot and previous[2] and slot != previous[2]:
            changes.append(f"{self._game_slot_label(slot)} activated")
            manager = getattr(self, "game_session", None)
            detector = getattr(self, "game_detection", None)
            if manager and detector and manager.view.source == "linked" and manager.view.target == slot:
                match = detector.view.match
                if match and match.slots == {slot} and len(match.titles) == 1:
                    title = match.titles[0]
        if dpi_alert and dpi and previous[1] and dpi != previous[1]:
            x, y = dpi
            changes.append(f"DPI changed to {x}" if x == y else f"DPI changed to {x} × {y}")
        if changes:
            note = Gio.Notification.new(title)
            note.set_body(" · ".join(changes))
            self.send_notification("mouse-settings", note)

    def _apply_state(
        self,
        state,
        changed,
        generation: int | None = None,
        connection_generation: int | None = None,
    ) -> bool:
        # Ignore a state update that was queued before a disconnect; the link
        # callback is authoritative and must not be overwritten by an older
        # snapshot.
        if self.worker is not None and not self.worker.connected:
            return False
        current = getattr(self.worker, "generation", None)
        if generation is not None and current is not None and generation != current:
            return False
        self._latest_state = state
        self._latest_generation = current
        self._latest_link = (True, None)
        view_changed = False
        service = self._profile_service()
        if service is not None:
            try:
                profile_generation = (
                    connection_generation
                    if connection_generation is not None else generation
                )
                view_changed = service.observe(
                    state, self._worker_device_info(), generation=profile_generation
                )
                if view_changed and state.via_receiver:
                    logger.info("Receiver pairing token status: %s", pairing_token_status(state.rf_id))
                if service.active_id is not None:
                    service.capture_snapshot(state)
            except Exception:
                logger.exception("could not resolve the current local profile identity")
        # Keep the tray menu cache honest before its ordinary state update.
        self._sync_tray_profile_names()
        caps = self._caps()
        if self.window is not None:
            self.window.on_state(state, changed, caps=caps, generation=current)
            if view_changed:
                self.window.on_profiles_changed()
        manager = getattr(self, "game_session", None)
        if manager is not None:
            try:
                manager.on_state(state)
                manager.refresh_rule()
            except Exception:
                logger.exception("could not update the game-session state")
        detection = getattr(self, "game_detection", None)
        if (
            detection is None
            and view_changed
            and service is not None
            and service.detection_enabled()
        ):
            detection = self.ensure_game_detection()
        if detection is not None and view_changed:
            try:
                detection.refresh_rule()
            except Exception:
                logger.exception("could not update the game-detection rule")
        if self.tray is not None:
            if not self.tray.visible and not self._tray_fallback_shown:
                self.tray.start()
            self.tray.update(state, True, caps=caps)
        preferences = self._preferences()
        self._notify_setting_changes(state, preferences, current)
        threshold = int(preferences.get("low_battery_threshold", 15))
        device_key = self._battery_device_key(state)
        if (
            state.battery is not None
            and state.battery <= threshold
            and not state.charging
            and device_key not in self._low_battery_notified
            and preferences.get("low_battery_notifications", True)
        ):
            self._low_battery_notified.add(device_key)
            note = Gio.Notification.new(f"{state.connected_name} battery low")
            note.set_body(f"{state.battery}% remaining — time to charge.")
            note.set_icon(Gio.ThemedIcon.new("battery-low-symbolic"))
            self.send_notification("low-battery", note)
        elif state.battery is not None and (
            state.battery > threshold + 5 or state.charging
        ):
            self._low_battery_notified.discard(device_key)
        return False

    def _apply_link(
        self,
        connected: bool,
        error: str | None,
        generation: int | None = None,
    ) -> bool:
        # Link callbacks are an ordered stream from the worker. A quick
        # disconnect/reconnect can advance the live generation before the
        # disconnect callback runs; dropping it would leave a session active
        # on a stale generation. State snapshots still use the generation
        # filter in _apply_state.
        _ = generation
        self._latest_link = (connected, error)
        if not connected:
            self._setting_sample = None
        service = self._profile_service()
        if not connected and service is not None:
            try:
                service.disconnect()
            except Exception:
                logger.exception("could not clear the local profile identity")
        manager = getattr(self, "game_session", None)
        if manager is not None:
            try:
                manager.on_link(connected)
                manager.refresh_rule()
            except Exception:
                logger.exception("could not update the game-session link state")
        detection = getattr(self, "game_detection", None)
        if detection is not None:
            try:
                detection.set_link(connected)
                detection.refresh_rule()
            except Exception:
                logger.exception("could not update the game-detection link state")
        self._sync_tray_profile_names()
        if connected:
            self._latest_generation = getattr(self.worker, "generation", None)
            self._latest_state = self.worker.state if self.worker else None
            self._permission_prompted = False
        else:
            self._latest_state = None
            self._latest_generation = None
        if self.window is not None:
            self.window.on_link(connected, error)
            if not connected:
                self.window.on_profiles_changed()
        permission_blocked = bool(
            not connected
            and self.worker is not None
            and getattr(self.worker, "permission_denied", False)
        )
        if permission_blocked:
            window = self.window or self._ensure_window()
            window.set_visible(True)
            window.present()
            if not self._permission_prompted:
                self._permission_prompted = True
                window.show_permission_dialog()
        if self.tray is not None:
            if connected:
                if not self.tray.visible and not self._tray_fallback_shown:
                    if not self.tray.start() and not self._tray_fallback_shown:
                        logger.warning("connected, but the tray item could not be registered")
                        self._tray_unavailable()
                self.tray.update(self._latest_state, True, caps=self._caps())
            else:
                self.tray.update(None, False, error)
                # Keep the StatusNotifierItem registered across mouse sleep and
                # wake. Releasing and recreating the bus name leaves a stale
                # entry in GNOME's AppIndicator watcher (issue #22).
        return False

    def _apply_toast(self, message: str) -> bool:
        if self.window is not None and self.window.get_visible():
            self.window.toast(message)
            return False
        now = time.monotonic()
        if now - self._last_error_notification < 5.0:
            return False
        self._last_error_notification = now
        note = Gio.Notification.new(config.APP_NAME)
        note.set_body(message)
        note.set_icon(Gio.ThemedIcon.new("dialog-warning-symbolic"))
        self.send_notification("error-toast", note)
        if self.tray is not None:
            self.tray.show_error(message)
        return False

    def _tray_unavailable(self) -> None:
        """Fall back to the main window when no StatusNotifier host exists."""
        if self._tray_fallback_shown or self._quitting:
            return
        self._tray_fallback_shown = True
        logger.warning("no StatusNotifier watcher; showing the main window")
        window = self._ensure_window()
        window.set_visible(True)
        window.present()
        window.toast(
            "No system-tray host was found, so ATK Control opened its window. "
            "Install a StatusNotifier host (for example the GNOME AppIndicator extension) "
            "to use the tray."
        )

    # -- tray --------------------------------------------------------------
    def _tray_edit(self, method: str, *args, key: str | None = None) -> None:
        # GTK may still be displaying the previous profile while a newer HID
        # snapshot is waiting on the main loop.
        state = self._latest_state
        if self.worker is None or state is None or self._latest_generation is None:
            return
        guard = RequestGuard(self._latest_generation, state.profile, state.stage_count)
        self.worker.submit(method, *args, key=key, guard=guard)

    def _tray_polling(self, hz: int) -> None:
        self._tray_edit("polling", hz)

    def _tray_dpi(self, dpi: int) -> None:
        # Resolve the active stage from a fresh device read within the guarded profile.
        self._tray_edit("stage_dpi_active", dpi, dpi, key="tray-dpi")

    def _tray_motion(self, enabled: bool) -> None:
        self._tray_edit("motion_sync", enabled)

    def _tray_ripple(self, enabled: bool) -> None:
        self._tray_edit("ripple", enabled)

    def _tray_straight(self, enabled: bool) -> None:
        self._tray_edit("straight_line", enabled)

    def _tray_profile(self, profile: int) -> None:
        self._tray_edit("profile", profile)

    def _tray_style(self, style: str) -> None:
        if style not in dict(config.TRAY_STYLES):
            return
        preferences = config.load()
        preferences["tray_icon_style"] = style
        if not config.save(preferences):
            self._toast_from_thread("Could not save the tray style preference.")
        if self.tray is not None:
            self.tray.set_style(style)
        if self.window is not None:
            self.window.set_tray_style(style)
        self.change_action_state("tray-style", GLib.Variant.new_string(style))

    def _on_tray_style_action(self, _action, value) -> None:
        self._tray_style(value.get_string())

    def _on_autostart_action(self, action, _value) -> None:
        if not config.autostart_supported():
            return
        current = config.is_autostart_enabled()
        enabled = not current
        if config.set_autostart(enabled):
            action.set_state(GLib.Variant.new_boolean(enabled))
            if self.window is not None:
                self.window.autostart.set_active(enabled)
        elif self.window is not None:
            self._toast_from_thread("Could not update autostart.")

    # -- app actions -------------------------------------------------------
    def _show_window(self, page: str | None = None) -> None:
        window = self._ensure_window()
        if page:
            window._select_page(page)
        window.set_visible(True)
        window.present()
        self.activate()

    def _refresh(self) -> None:
        if self.worker is None:
            return
        if self.worker.connected:
            self.worker.refresh()
        else:
            self.worker.retry()

    def _quit(self) -> None:
        if self._quitting:
            return
        if self._quit_dialog is not None:
            self._window_for_quit()
            return
        self._request_quit()

    def _request_quit(self) -> bool:
        if self._quitting:
            return True
        manager = getattr(self, "game_session", None)
        if manager is not None:
            try:
                view = manager.view
            except Exception:
                view = None
            if view is not None:
                if (
                    view.source in ("manual", "gamemode", "linked")
                    and view.phase == "active"
                ):
                    if view.can_end:
                        return self._show_quit_active_dialog(view)
                    return self._show_quit_pending_dialog(view)
                if view.phase in ("starting", "ending") or view.pending is not None:
                    return self._show_quit_pending_dialog(view)
        self._quit_now()
        return True

    def _window_for_quit(self):
        if self.window is None or not self.window.get_visible():
            self._show_window()
        return self.window

    def _show_quit_active_dialog(self, view) -> bool:
        if self._quit_dialog is not None:
            self._window_for_quit()
            return True
        window = self._window_for_quit()
        if window is None:
            return False
        names = self._profile_names()
        target = profile_name(names, view.target) if view.target else "The selected profile"
        baseline = (
            profile_name(names, view.baseline)
            if view.baseline
            else "the starting profile"
        )
        session_kind = {"linked": "linked game session", "gamemode": "GameMode session"}.get(view.source or "", "manual session")
        dialog = Adw.AlertDialog(
            heading="End the gaming session before quitting?",
            body=(
                f"{target} is active for the {session_kind}. The session started on "
                f"{baseline}.\n\n"
                f"If you quit now, {target} stays active until you review the "
                "previous-session record on the next launch. End the session now "
                f"to restore {baseline} before quitting."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Quit without restoring")
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.add_response("restore", "End and quit")
        dialog.set_response_appearance("restore", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        self._quit_dialog = dialog
        dialog.choose(window, None, self._quit_active_response)
        return True

    def _show_quit_pending_dialog(self, view) -> bool:
        if self._quit_dialog is not None:
            self._window_for_quit()
            return True
        window = self._window_for_quit()
        if window is None:
            return False
        if view.phase == "starting":
            opening = "A profile switch is still in progress."
            risk = "Quitting now may leave the mouse on the selected profile."
        elif view.phase == "ending":
            opening = "A starting-profile restore is still in progress."
            risk = "Quitting now may leave the mouse on the session profile."
        else:
            opening = "A profile change is still being finalised."
            risk = "Quitting now may leave the mouse on a changed profile."
        dialog = Adw.AlertDialog(
            heading="A profile switch is in progress",
            body=(
                f"{opening}\n\n{risk} The previous-session record is kept if the "
                "switch is not confirmed, so it can be reviewed on the next launch. "
                "No automatic restore will be attempted."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Quit now")
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        self._quit_dialog = dialog
        dialog.choose(window, None, self._quit_pending_response)
        return True

    def _quit_active_response(self, dialog: Adw.AlertDialog, result) -> None:
        self._quit_dialog = None
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            return
        manager = getattr(self, "game_session", None)
        if response == "restore" and manager is not None:
            view = manager.view
            if not (
                view.phase in ("active", "starting", "ending")
                or view.pending is not None
            ):
                self._quit_now()
                return
            if not manager.end_session():
                view = manager.view
                if not (
                    view.phase in ("active", "starting", "ending")
                    or view.pending is not None
                    or view.recovery is not None
                ):
                    self._quit_now()
                else:
                    self._toast_from_thread(
                        manager.view.message or "Could not end the gaming session."
                    )
                return
            self._quit_after_restore = True
            self._continue_quit_after_restore()
        elif response == "discard":
            self._quit_now()

    def _quit_pending_response(self, dialog: Adw.AlertDialog, result) -> None:
        self._quit_dialog = None
        try:
            response = dialog.choose_finish(result)
        except GLib.Error:
            return
        if response == "discard":
            self._quit_now()

    def _continue_quit_after_restore(self) -> None:
        if not self._quit_after_restore or self._quitting:
            return
        manager = getattr(self, "game_session", None)
        if manager is None:
            self._quit_after_restore = False
            self._quit_now()
            return
        view = manager.view
        if view.pending is not None or view.phase in ("starting", "ending"):
            return
        if view.phase == "active":
            self._quit_after_restore = False
            self._toast_from_thread(
                "The gaming session is still active; quitting was cancelled."
            )
            return
        self._quit_after_restore = False
        if (
            view.phase == "review"
            or view.recovery is not None
            or view.recovery_unreadable
        ):
            self._toast_from_thread(
                "Could not restore the starting profile. The previous-session "
                "record remains for review."
            )
            return
        self._quit_now()

    def _quit_now(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._quit_after_restore = False
        if self._quit_dialog is not None:
            try:
                self._quit_dialog.close()
            except Exception:
                pass
            self._quit_dialog = None
        page = getattr(self.window, "game_profiles_page", None)
        if page is not None:
            try:
                page.close()
            except Exception:
                logger.exception("could not close the game-profiles page")
        manager = getattr(self, "game_session", None)
        if manager is not None:
            try:
                manager.close()
            except Exception:
                logger.exception("could not close the game-session controller")
        detection = getattr(self, "game_detection", None)
        if detection is not None:
            try:
                detection.close()
            except Exception:
                logger.exception("could not close the game-detection controller")
        if self.worker is not None:
            self.worker.stop()
        if self._held:
            self.release()
            self._held = False
        self.quit()

    def _open_web_driver(self) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri(config.HUB_URL, None)
        except GLib.Error as exc:
            if self.window is not None:
                self.window.toast(f"Could not open browser: {exc.message}")

    def _about(self) -> None:
        dialog = Adw.AboutDialog(
            application_name=config.APP_NAME,
            application_icon="atk-control",
            version=config.VERSION,
            developer_name="ATK Control contributors",
            comments=(
                "Native Linux configuration for ATK/VXE gaming mice, including "
                "the MAD R family and VXE R1. Built by reverse-engineering the public "
                "ATK HUB vendor protocol. Not affiliated with ATK or VXE."
            ),
            website=config.REPO_URL,
            issue_url=f"{config.REPO_URL}/issues",
            license_type=Gtk.License.MIT_X11,
        )
        dialog.present(self.window)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="atk-control",
        description="Native Linux control centre for ATK/VXE gaming mice.",
    )
    parser.add_argument("--tray", action="store_true", help="start hidden in the tray")
    parser.add_argument("--no-tray", action="store_true", help="disable the tray icon")
    parser.add_argument("--demo", action="store_true", help="use a simulated MAD R+")
    parser.add_argument(
        "--page",
        choices=[
            "overview", "buttons", "performance", "dpi", "lighting", "device",
            "game_profiles", "preferences",
        ],
        help="open a specific page",
    )
    parser.add_argument("--debug", action="store_true", help="enable debug logging")
    parser.add_argument("--version", action="version", version=f"%(prog)s {config.VERSION}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(args.debug)
    logger.info("starting %s %s (demo=%s, tray=%s)", config.APP_NAME, config.VERSION,
                args.demo, not args.no_tray)
    app = AtkApplication(
        start_hidden=args.tray or bool(config.load().get("start_hidden", False)),
        use_tray=not args.no_tray,
        page=args.page,
        demo=args.demo,
    )
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
