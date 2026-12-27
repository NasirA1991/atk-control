from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402

from atk_control import cli  # noqa: E402
from atk_control.game_detection import (  # noqa: E402
    STEAM_PROVIDER,
    TITLE_CONNECTING,
    TITLE_OFF,
    TITLE_UNAVAILABLE,
    TITLE_UNKNOWN,
    TITLE_WATCHING,
    SteamScopeObserver,
    TitleDetectionController,
    TitleDetectionRule,
    TitleLink,
    TitleObservation,
    match_title_links,
    steam_app_id_from_scope,
)
from atk_control.game_profiles import (  # noqa: E402
    DeviceIdentity,
    GameCandidate,
    GameProfileStore,
)
from atk_control.game_steam_log import (  # noqa: E402
    CONFIRM_SECONDS,
    LOG_FILENAME,
    SteamProcessLogObserver,
    parse_activity_line,
    steam_log_candidates,
)

ROOT = Path(__file__).resolve().parent.parent


class TitleMatchingTests(unittest.TestCase):
    def test_scope_names_are_exact_and_bounded(self) -> None:
        for name, expected in (
            ("app-steam-app730-123.scope", "730"),
            ("app-steam-app12345678901234567890-1.scope", "12345678901234567890"),
            ("app-steam-app0-1.scope", None),
            ("app-steam-app730-0.scope", None),
            ("app-steam-unknown-1.scope", None),
            ("app-steam-app730.scope", None),
            ("app-steam-app730-1.scope.bak", None),
            ("", None),
        ):
            with self.subTest(name=name):
                self.assertEqual(steam_app_id_from_scope(name), expected)

    def test_links_match_by_exact_provider_and_app_id(self) -> None:
        links = (
            TitleLink(STEAM_PROVIDER, "730", "Counter-Strike 2", 2),
            TitleLink(STEAM_PROVIDER, "1091500", "Cyberpunk 2077", 3),
            TitleLink("manual", "730", "Manual copy", 4),
        )
        match = match_title_links({"730"}, links)
        self.assertEqual([game.title for game in match.games], ["Counter-Strike 2"])
        self.assertEqual(match.slots, frozenset({2}))
        self.assertFalse(match.conflict)

    def test_conflicting_targets_are_exposed_not_chosen(self) -> None:
        links = (
            TitleLink(STEAM_PROVIDER, "730", "Counter-Strike 2", 2),
            TitleLink(STEAM_PROVIDER, "1091500", "Cyberpunk 2077", 3),
        )
        match = match_title_links({"730", "1091500"}, links)
        self.assertEqual(match.slots, frozenset({2, 3}))
        self.assertTrue(match.conflict)
        self.assertEqual(match.titles, ("Counter-Strike 2", "Cyberpunk 2077"))

    def test_duplicate_records_for_one_title_do_not_conflict(self) -> None:
        links = (
            TitleLink(STEAM_PROVIDER, "730", "Counter-Strike 2", 2),
            TitleLink(STEAM_PROVIDER, "730", "CS2", 2),
        )
        match = match_title_links({"730"}, links)
        self.assertFalse(match.conflict)
        self.assertEqual(len(match.games), 2)


class _SnapshotReply:
    def __init__(self, units) -> None:
        self._units = units

    def unpack(self):
        return (self._units,)


class _SnapshotManager:
    def __init__(self, units) -> None:
        self._units = units

    def call_finish(self, _result):
        return _SnapshotReply(self._units)


class ScopeSnapshotMergeTests(unittest.TestCase):
    def _observer(self, units) -> SteamScopeObserver:
        observer = SteamScopeObserver(lambda _observation: None)
        observer._running = True
        observer._epoch = 1
        observer._owner = ":1.1"
        observer._manager = _SnapshotManager(units)
        observer._snapshot_serial = 1
        observer._snapshot_ready = False
        return observer

    def test_unlinked_scope_never_gets_a_proxy(self) -> None:
        entry = ("app-steam-app730-11.scope", "", "loaded", "active", "running", "", "/unit", 0, "", "")
        observer = self._observer([entry])
        observer._wanted_app_ids = lambda: frozenset({"440"})
        observer._units_ready(observer._manager, None, (1, 1))
        self.assertEqual(observer._units, {})

    def test_old_proxy_callback_cannot_replace_recreated_unit(self) -> None:
        observer = self._observer([])
        ticket = object()
        observer._unit_pending["/unit"] = ticket
        observer._unit_ready(None, None, (1, "/unit", "app-steam-app730-11.scope", object()))
        self.assertIs(observer._unit_pending["/unit"], ticket)

    def test_unit_created_during_snapshot_survives_the_merge(self) -> None:
        name = "app-steam-app730-123.scope"
        path = "/org/freedesktop/systemd1/unit/" + name
        observer = self._observer([])
        observer._units[path] = name
        observer._unit_running[path] = True
        observer._units_ready(observer._manager, None, (1, 1))
        self.assertIn(path, observer._units)
        self.assertTrue(observer._snapshot_ready)

    def test_unit_removed_during_snapshot_is_not_readded(self) -> None:
        name = "app-steam-app730-123.scope"
        path = "/org/freedesktop/systemd1/unit/" + name
        entry = (name, "", "loaded", "active", "running", "", path, 0, "", "")
        observer = self._observer([entry])
        observer._snapshot_removed.add(path)
        observer._units_ready(observer._manager, None, (1, 1))
        self.assertNotIn(path, observer._units)
        self.assertTrue(observer._snapshot_ready)

    def test_unit_proxy_failure_is_not_a_clean_exit(self) -> None:
        events = []
        observer = self._observer([])
        observer.on_change = events.append
        name = "app-steam-app730-123.scope"
        path = "/unit"
        observer._units[path] = name
        observer._unit_running[path] = True
        ticket = object()
        observer._unit_pending[path] = ticket
        with patch(
            "atk_control.game_detection.Gio.DBusProxy.new_for_bus_finish",
            side_effect=GLib.Error("test"),
        ), patch(
            "atk_control.game_detection.GLib.timeout_add_seconds",
            return_value=77,
        ) as schedule, patch(
            "atk_control.game_detection.GLib.source_remove"
        ) as remove:
            observer._unit_ready(None, None, (1, path, name, ticket))
            self.assertEqual(observer._resnapshot_timer, 77)
            observer._cancel_resnapshot()
        self.assertTrue(observer._unit_running[path])
        self.assertEqual(events, [])
        schedule.assert_called_once()
        self.assertIs(schedule.call_args.args[1].__self__, observer)
        self.assertEqual(schedule.call_args.args[1].__name__, "_resnapshot")
        remove.assert_called_once_with(77)

    def test_invalidated_unit_properties_do_not_publish_a_cached_exit(self) -> None:
        events = []
        observer = self._observer([])
        observer.on_change = events.append
        path = "/unit"
        observer._unit_running[path] = True
        with patch(
            "atk_control.game_detection.GLib.timeout_add_seconds",
            return_value=78,
        ) as schedule, patch(
            "atk_control.game_detection.GLib.source_remove"
        ):
            observer._unit_properties_changed(path, None, ["ActiveState"])
            self.assertEqual(observer._resnapshot_timer, 78)
            observer._cancel_resnapshot()
        self.assertTrue(observer._unit_running[path])
        self.assertEqual(events, [])
        schedule.assert_called_once()

    def test_persistent_scope_errors_back_off_until_a_healthy_snapshot(self) -> None:
        observer = self._observer([])
        with patch("atk_control.game_detection.GLib.timeout_add_seconds", return_value=79) as schedule, \
                patch.object(observer, "_initialize"):
            for delay in (2, 4, 8, 16, 32, 60, 60):
                observer._schedule_resnapshot()
                observer._schedule_resnapshot()
                schedule.assert_called_once_with(delay, observer._resnapshot, 1)
                schedule.reset_mock()
                self.assertFalse(observer._resnapshot(1))
            observer._unit_pending["/unit"] = object()
            observer._units_ready(observer._manager, None, (1, 1))
            observer._schedule_resnapshot()
            schedule.assert_called_once_with(60, observer._resnapshot, 1)
            schedule.reset_mock()
            observer._resnapshot(1)
            observer._unit_pending.clear()
            observer._units_ready(observer._manager, None, (1, 1))
            observer._schedule_resnapshot()
            schedule.assert_called_once_with(2, observer._resnapshot, 1)

    def test_scope_list_failure_is_unavailable_and_schedules_resnapshot(self) -> None:
        class FailingManager:
            @staticmethod
            def call_finish(_result):
                raise GLib.Error("test")

        events = []
        observer = self._observer([])
        observer.on_change = events.append
        observer._manager = FailingManager()
        with patch(
            "atk_control.game_detection.GLib.timeout_add_seconds",
            return_value=79,
        ) as schedule, patch(
            "atk_control.game_detection.GLib.source_remove"
        ) as remove:
            observer._units_ready(observer._manager, None, (1, 1))
            self.assertEqual(observer._resnapshot_timer, 79)
            observer._cancel_resnapshot()
        self.assertEqual(events[-1].state, TITLE_UNAVAILABLE)
        self.assertEqual(observer._units, {})
        schedule.assert_called_once()
        remove.assert_called_once_with(79)


class SteamActivityTests(unittest.TestCase):
    def test_only_the_app_and_pid_prefix_is_retained(self) -> None:
        event = parse_activity_line(
            b'[2026-12-20 12:00:00] AppID 730 adding PID 1234 as a tracked process '
            b'"SECRET_COMMAND --flag value"\n'
        )
        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual((event.action, event.app_id, event.pid), ("adding", "730", 1234))
        self.assertNotIn("SECRET", repr(event))

    def test_exit_line_and_no_other_lines(self) -> None:
        event = parse_activity_line(
            b"[2026-12-20 12:00:00] AppID 730 no longer tracking PID 1234, exit code 0\n"
        )
        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual(event.action, "no longer tracking")
        for line in (
            b"No timestamp AppID 730 adding PID 1234\n",
            b"[2026-12-20 12:00:00] AppID 730 adding PID\n",
            b"[2026-12-20 12:00:00] AppID 730 Remove -1 from running list\n",
            b"[2026-12-20 12:00:00] AppID 0 adding PID 1\n",
        ):
            self.assertIsNone(parse_activity_line(line))

    def test_snap_log_follows_native_roots_and_deduplicates_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            snap = home / "snap/steam/common/.local/share/Steam"
            native = home / ".local/share/Steam"
            snap.mkdir(parents=True)
            snap_log = snap / "logs" / LOG_FILENAME
            self.assertEqual(steam_log_candidates(home=home, env={}), (snap_log,))
            native.mkdir(parents=True)
            (home / ".steam").mkdir()
            (home / ".steam/steam").symlink_to(snap)
            self.assertEqual(
                steam_log_candidates(home=home, env={}),
                (native / "logs" / LOG_FILENAME, snap_log),
            )
            self.assertEqual(steam_log_candidates(home=home, env={"FLATPAK_ID": "atk"}), ())

    def test_flatpak_has_no_native_steam_log(self) -> None:
        self.assertEqual(steam_log_candidates(env={"FLATPAK_ID": "atk"}), ())


@unittest.skipUnless(hasattr(os, "pidfd_open"), "pidfd is required")
class SteamProcessLogObserverTests(unittest.TestCase):
    def _run(self, callback, timeout: float = 5.0) -> None:
        loop = GLib.MainLoop()

        def stop() -> bool:
            loop.quit()
            return False

        source = GLib.timeout_add(int(timeout * 1000), stop)
        GLib.idle_add(lambda: (callback(loop), False)[1])
        loop.run()
        if source:
            GLib.source_remove(source)

    def test_observer_uses_snap_when_native_log_is_absent(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            (home / ".local/share/Steam").mkdir(parents=True)
            log = home / "snap/steam/common/.local/share/Steam/logs" / LOG_FILENAME
            log.parent.mkdir(parents=True)
            log.touch()
            events = []
            observer = SteamProcessLogObserver(events.append)
            with patch("atk_control.game_steam_log.steam_log_candidates",
                       return_value=steam_log_candidates(home=home, env={})):
                try:
                    observer.start()
                    self.assertEqual(observer._path, log)
                    self.assertEqual(events[-1].state, TITLE_WATCHING)
                finally:
                    observer.stop()

    def test_missing_discovered_log_allows_scope_fallback(self) -> None:
        events = []
        observer = SteamProcessLogObserver(events.append)
        self.addCleanup(observer.stop)
        with tempfile.TemporaryDirectory() as folder, patch(
            "atk_control.game_steam_log.steam_log_candidates", return_value=(Path(folder) / "absent",)
        ):
            observer.start()
        self.assertEqual(events[-1].state, TITLE_UNAVAILABLE)

    def test_pidfd_preflight_failure_is_unavailable(self) -> None:
        events = []
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "gameprocess_log.txt"
            log.write_bytes(b"")
            observer = SteamProcessLogObserver(events.append, path=log)
            self.addCleanup(observer.stop)
            with patch(
                "atk_control.game_steam_log._process_tracking_available",
                return_value=False,
            ):
                observer.start()
        self.assertEqual(events[-1].state, TITLE_UNAVAILABLE)
        self.assertFalse(any(event.state == TITLE_WATCHING for event in events))

    def test_preexisting_logged_process_is_a_baseline_not_a_launch(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        log = Path(temp.name) / "gameprocess_log.txt"
        events: list[TitleObservation] = []
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(5)"]
        )
        def stop_child() -> None:
            child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=2)

        self.addCleanup(stop_child)
        log.write_bytes(
            (
                f"[2026-12-20 12:00:00] AppID 730 adding PID {child.pid} "
                'as a tracked process "SECRET"\n'
            ).encode()
        )
        observer = SteamProcessLogObserver(
            events.append,
            path=log,
            wanted_app_ids=lambda: frozenset({"730"}),
        )
        self.addCleanup(observer.stop)
        observer.start()
        self.assertTrue(
            any(
                event.state == TITLE_WATCHING
                and event.running == frozenset({"730"})
                for event in events
            ),
            events,
        )
        self.assertFalse(any("SECRET" in event.reason for event in events))

    def test_truncation_breaks_continuity_before_new_baseline(self) -> None:
        events = []
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "log"
            path.write_bytes(b"history")
            observer = SteamProcessLogObserver(events.append, path=path)
            self.addCleanup(observer.stop)
            observer.start()
            path.write_bytes(b"")
            observer._sync(initial=False)
            observer.stop()
        self.assertEqual([e.state for e in events[-2:]], [TITLE_UNKNOWN, TITLE_WATCHING])

    def test_oversized_lines_are_skipped_across_chunks(self) -> None:
        observer = SteamProcessLogObserver(lambda _: None)
        with patch("atk_control.game_steam_log.MAX_LINE_BYTES", 4), patch.object(
            observer, "_parse_line"
        ) as parse:
            observer._consume(b"12345\nabc")
            observer._consume(b"def")
            observer._consume(b"g\nok\n")
            parse.assert_called_once_with(b"ok")

    def test_new_log_activity_requires_a_live_same_user_process(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        log = Path(temp.name) / "gameprocess_log.txt"
        log.write_bytes(b"")
        events: list[TitleObservation] = []
        observer = SteamProcessLogObserver(
            events.append,
            path=log,
            wanted_app_ids=lambda: frozenset({"730"}),
        )
        child = subprocess.Popen(
            [sys.executable, "-c", f"import time; time.sleep({CONFIRM_SECONDS + 1.2})"]
        )
        self.addCleanup(child.wait)
        loop = GLib.MainLoop()

        def run() -> bool:
            observer.start()

            def append() -> bool:
                with log.open("ab") as handle:
                    handle.write(
                        (
                            f'[2026-12-20 12:00:00] AppID 730 adding PID {child.pid} '
                            'as a tracked process "SECRET"\n'
                        ).encode()
                    )
                return False

            GLib.timeout_add(250, append)
            return False

        def finish() -> bool:
            loop.quit()
            return False

        GLib.timeout_add(10, run)
        GLib.timeout_add(int((CONFIRM_SECONDS + 2.6) * 1000), finish)
        loop.run()
        observer.stop()
        child.wait(timeout=5)
        self.assertTrue(
            any(obs.state == TITLE_WATCHING and obs.running == frozenset({"730"}) for obs in events),
            events,
        )
        self.assertTrue(
            any(
                obs.state == TITLE_WATCHING and obs.running == frozenset()
                for obs in events[2:]
            ),
            events,
        )
        self.assertFalse(any("SECRET" in obs.reason for obs in events))

    def test_unrelated_and_invalid_pids_are_ignored(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        log = Path(temp.name) / "gameprocess_log.txt"
        log.write_bytes(b"")
        events: list[TitleObservation] = []
        observer = SteamProcessLogObserver(
            events.append,
            path=log,
            wanted_app_ids=lambda: frozenset({"730"}),
        )
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(2)"]
        )
        self.addCleanup(child.wait)
        loop = GLib.MainLoop()
        def run() -> bool:
            observer.start()

            def append() -> bool:
                with log.open("ab") as handle:
                    handle.write(
                        (
                            f'[2026-12-20 12:00:00] AppID 999 adding PID {child.pid} '
                            'as a tracked process "SECRET"\n'
                            f'[2026-12-20 12:00:00] AppID 730 adding PID 2147483647 '
                            'as a tracked process "SECRET"\n'
                        ).encode()
                    )
                return False

            GLib.timeout_add(250, append)
            return False

        GLib.timeout_add(10, run)
        GLib.timeout_add(1700, lambda: (loop.quit(), False)[1])
        loop.run()
        observer.stop()
        child.wait(timeout=5)
        self.assertFalse(
            any(obs.running for obs in events),
            "an unrelated or nonexistent PID was reported as running",
        )

    def test_file_created_after_observer_start_is_the_new_baseline(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        log = folder / "gameprocess_log.txt"
        events: list[TitleObservation] = []
        observer = SteamProcessLogObserver(events.append, path=log)
        loop = GLib.MainLoop()

        def create() -> bool:
            log.write_bytes(b"")
            return False

        def start() -> bool:
            observer.start()
            GLib.timeout_add(200, create)
            return False

        GLib.timeout_add(10, start)
        GLib.timeout_add(1000, lambda: (loop.quit(), False)[1])
        loop.run()
        observer.stop()
        self.assertIn(TITLE_CONNECTING, [obs.state for obs in events])
        self.assertIn(TITLE_WATCHING, [obs.state for obs in events])


class _FakeObserver:
    def __init__(self, callback) -> None:
        self.callback = callback
        self.source_label = "fake"
        self.started = 0
        self.stopped = 0
        self.running = False

    def start(self) -> None:
        self.started += 1
        self.running = True

    def stop(self) -> None:
        self.stopped += 1
        self.running = False

    def emit(self, state: str, running=frozenset(), eligible=frozenset()) -> None:
        self.callback(TitleObservation(state, frozenset(running), eligible=frozenset(eligible)))


class TitleDetectionControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.observers: list[_FakeObserver] = []
        self.foreign: list[_FakeObserver] = []
        self.rule = TitleDetectionRule(
            enabled=True,
            enrollment_id="e1",
            links=(
                TitleLink(STEAM_PROVIDER, "730", "Counter-Strike 2", 2),
                TitleLink(STEAM_PROVIDER, "1091500", "Cyberpunk 2077", 3),
            ),
        )
        self.views: list[object] = []
        self.wanted: list[frozenset[str]] = []
        self.manager = TitleDetectionController(
            rule_provider=lambda: self.rule,
            on_change=self.views.append,
            observer_factories=(self._factory, self._foreign_factory),
        )

    def _factory(self, callback, wanted):
        observer = _FakeObserver(callback)
        self.observers.append(observer)
        self.wanted.append(wanted())
        return observer

    def _foreign_factory(self, callback, wanted):
        observer = _FakeObserver(callback)
        self.foreign.append(observer)
        return observer

    def test_opt_in_observation_tracks_linked_games_and_never_switches(self) -> None:
        self.assertFalse(self.manager.view.enabled)
        self.manager.set_link(True)
        self.manager.refresh_rule()
        self.assertEqual(len(self.observers), 1)
        self.assertEqual(self.wanted[0], frozenset({"730", "1091500"}))
        observer = self.observers[0]
        observer.emit(TITLE_CONNECTING)
        self.assertEqual(self.manager.view.state, TITLE_CONNECTING)
        observer.emit(TITLE_WATCHING)
        self.assertEqual(self.manager.view.match.games, ())
        observer.emit(TITLE_WATCHING, {"730"})
        self.assertEqual(self.manager.view.match.slots, frozenset({2}))
        self.assertEqual(self.manager.view.match.titles, ("Counter-Strike 2",))
        observer.emit(TITLE_UNKNOWN)
        self.assertEqual(self.manager.view.state, TITLE_UNKNOWN)
        self.assertFalse(self.manager.view.match.games)

    def test_source_loss_clears_eligible_evidence(self):
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING, {"730"}, eligible={"730"})
        self.assertEqual(self.manager.view.eligible, frozenset({"730"}))
        observer.emit(TITLE_UNKNOWN)
        self.assertFalse(self.manager.view.eligible)

    def test_no_linked_steam_games_means_no_observer(self) -> None:
        self.rule = TitleDetectionRule(
            enabled=True, enrollment_id="e1", links=(TitleLink("manual", "730", "Game", 2),)
        )
        self.manager.set_link(True)
        self.manager.refresh_rule()
        self.assertFalse(self.manager.view.observing)
        self.assertEqual(self.observers, [])

    def test_diagnostics_exclude_unrequested_titles(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        self.observers[0].emit(TITLE_WATCHING, {"440"})
        self.assertFalse(self.manager.view.running)
        self.observers[0].emit(TITLE_WATCHING, {"730", "440"})
        self.assertEqual(self.manager.view.running, {"730"})

    def test_disabled_rule_does_not_start_a_source(self) -> None:
        self.rule = TitleDetectionRule()
        self.manager.set_link(True)
        self.manager.refresh_rule()
        self.assertEqual(self.observers, [])
        self.assertEqual(self.manager.view.state, TITLE_OFF)
        self.assertFalse(self.manager.view.observing)

    def test_already_running_title_is_baseline_not_a_fresh_match(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING, {"730"})
        self.assertEqual(self.manager.view.state, TITLE_WATCHING)
        self.assertEqual(self.manager.view.running, frozenset({"730"}))
        self.assertEqual(self.manager.view.match.games, ())
        observer.emit(TITLE_WATCHING, {"730", "1091500"})
        self.assertEqual(self.manager.view.match.slots, frozenset({3}))
        observer.emit(TITLE_WATCHING)
        observer.emit(TITLE_WATCHING, {"730"})
        self.assertEqual(self.manager.view.match.slots, frozenset({2}))
        observer.emit(TITLE_UNKNOWN)
        observer.emit(TITLE_WATCHING, {"730"})
        self.assertEqual(self.manager.view.match.games, ())

    def test_link_loss_and_rule_disable_stop_the_observer(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING, {"730"})
        self.manager.set_link(False)
        self.assertFalse(observer.running)
        self.assertEqual(self.manager.view.state, "disconnected")
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer.emit(TITLE_WATCHING, {"730"})
        self.rule = TitleDetectionRule()
        self.manager.refresh_rule()
        self.assertFalse(observer.running)
        self.assertEqual(self.manager.view.state, TITLE_OFF)

    def test_unavailable_source_falls_back_only_before_it_was_observed(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        self.observers[0].emit(TITLE_UNAVAILABLE)
        self.assertEqual(len(self.foreign), 1)
        self.foreign[0].emit(TITLE_WATCHING)
        self.foreign[0].emit(TITLE_WATCHING, {"730"})
        self.assertEqual(self.manager.view.match.slots, frozenset({2}))
        self.foreign[0].emit(TITLE_UNAVAILABLE)
        self.assertEqual(self.manager.view.state, TITLE_UNAVAILABLE)
        self.assertEqual(len(self.foreign), 1)

    def test_link_change_restarts_and_old_callbacks_cannot_leak(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        old = self.observers[0]
        old.emit(TITLE_WATCHING, {"730"})
        self.rule = TitleDetectionRule(
            enabled=True,
            enrollment_id="e2",
            links=(TitleLink(STEAM_PROVIDER, "1091500", "Cyberpunk 2077", 3),),
        )
        self.manager.refresh_rule()
        old.emit(TITLE_WATCHING, {"730"})
        self.assertEqual(len(self.observers), 2)
        self.assertEqual(self.manager.view.match.games, ())
        self.assertEqual(self.manager.view.state, TITLE_CONNECTING)

    def test_no_sources_reports_unavailable(self) -> None:
        manager = TitleDetectionController(
            rule_provider=lambda: self.rule,
            on_change=lambda _view: None,
            observer_factories=(),
        )
        manager.set_link(True)
        manager.refresh_rule()
        self.assertEqual(manager.view.state, TITLE_UNAVAILABLE)

    def test_sources_without_observation_do_not_change_hardware(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING)
        observer.emit(TITLE_WATCHING, {"730", "1091500"})
        self.assertTrue(self.manager.view.match.conflict)
        # The controller exposes both targets and never chooses one itself.
        self.assertEqual(self.manager.view.match.slots, frozenset({2, 3}))

    def test_assignment_only_change_preserves_the_current_match(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING)
        observer.emit(TITLE_WATCHING, {"730", "1091500"})
        self.assertTrue(self.manager.view.match.conflict)
        self.rule = TitleDetectionRule(
            enabled=True,
            enrollment_id="e1",
            links=(
                TitleLink(STEAM_PROVIDER, "730", "Counter-Strike 2", 2),
                TitleLink(STEAM_PROVIDER, "1091500", "Cyberpunk 2077", 2),
            ),
        )
        self.manager.refresh_rule()
        self.assertEqual(len(self.observers), 1)
        self.assertTrue(observer.running)
        self.assertEqual(self.manager.view.match.slots, frozenset({2}))
        self.assertFalse(self.manager.view.match.conflict)

    def test_removing_a_link_filters_without_discarding_live_evidence(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING)
        observer.emit(TITLE_WATCHING, {"730", "1091500"})
        self.rule = TitleDetectionRule(
            enabled=True,
            enrollment_id="e1",
            links=(TitleLink(STEAM_PROVIDER, "1091500", "Cyberpunk 2077", 3),),
        )
        self.manager.refresh_rule()
        self.assertEqual(len(self.observers), 1)
        self.assertTrue(observer.running)
        self.assertEqual(self.manager.view.running, frozenset({"1091500"}))
        self.assertEqual(self.manager.view.match.slots, frozenset({3}))

    def test_newly_detected_link_restarts_with_a_fresh_baseline(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING, {"730"})
        self.rule = TitleDetectionRule(
            enabled=True,
            enrollment_id="e1",
            links=(
                TitleLink(STEAM_PROVIDER, "730", "Counter-Strike 2", 2),
                TitleLink(STEAM_PROVIDER, "440", "Team Fortress 2", 4),
            ),
        )
        self.manager.refresh_rule()
        self.assertEqual(len(self.observers), 2)
        self.assertFalse(observer.running)
        self.assertEqual(self.manager.view.match.games, ())

    def test_automatic_mode_change_does_not_restart_the_observer(self) -> None:
        self.manager.set_link(True)
        self.manager.refresh_rule()
        observer = self.observers[0]
        observer.emit(TITLE_WATCHING)
        observer.emit(TITLE_WATCHING, {"730"})
        emitted = len(self.views)
        self.rule = TitleDetectionRule(
            enabled=True,
            automatic=True,
            enrollment_id="e1",
            links=self.rule.links,
        )
        self.manager.refresh_rule()
        self.assertEqual(len(self.observers), 1)
        self.assertTrue(observer.running)
        self.assertEqual(self.manager.view.match.slots, frozenset({2}))
        self.assertTrue(self.manager.view.automatic)
        self.assertGreater(len(self.views), emitted)


class SteamScopePrivateBusTests(unittest.TestCase):
    def test_scope_observer_follows_a_fake_systemd_manager(self) -> None:
        dbus_run_session = shutil.which("dbus-run-session")
        if dbus_run_session is None:
            self.skipTest("dbus-run-session is not installed")
        result = subprocess.run(
            [
                dbus_run_session,
                "--",
                sys.executable,
                str(Path(__file__).with_name("steam_scope_private_helper.py")),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(
            result.returncode,
            0,
            "private Steam scope observer check failed\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("observed watching 2070,730", result.stdout)
        self.assertIn("observed unavailable", result.stdout)


@unittest.skipUnless(hasattr(os, "pidfd_open"), "pidfd is required")
class GameDetectionCliTests(unittest.TestCase):
    def test_flatpak_declines_host_detection_before_reading_library(self) -> None:
        with patch.dict(os.environ, {"FLATPAK_ID": "test"}), patch.object(
            GameProfileStore, "load", side_effect=AssertionError("library accessed")
        ), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["detect-games", "--source", "scopes"]), 1)

    def test_invalid_watch_duration_is_rejected(self) -> None:
        for value in ("nan", "inf", "4294968"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.main(["detect-games", "--duration", value])

    def test_detect_games_uses_a_log_without_opening_a_mouse(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        config = root / "config"
        config.mkdir()
        log = root / "gameprocess_log.txt"
        log.write_bytes(b"")
        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config)})
        environment.start()
        self.addCleanup(environment.stop)
        store = GameProfileStore.load()
        enrollment = store.create_enrollment(
            DeviceIdentity(
                protocol="v1",
                vendor_id=0x373B,
                product_id=0x1040,
                cid=2,
                mid=54,
                link="receiver",
                receiver_pid=0x1040,
                rf_id="AA BB CC",
            )
        )
        self.assertIsNotNone(enrollment)
        assert enrollment is not None
        self.assertTrue(
            store.merge_scan(
                [
                    GameCandidate(
                        id="steam:test:730",
                        title="Test Game",
                        source="Steam",
                        provider="steam",
                        provider_id="730",
                        context="test",
                    )
                ]
            )
        )
        self.assertTrue(store.set_game_links(enrollment, 2, ["steam:test:730"]))

        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(3)"]
        )

        def stop_child() -> None:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)

        self.addCleanup(stop_child)

        def append_line() -> None:
            time.sleep(0.4)
            with log.open("ab") as handle:
                handle.write(
                    (
                        f'[2026-12-20 12:00:00] AppID 730 adding PID {child.pid} '
                        'as a tracked process "SECRET"\n'
                    ).encode()
                )
        threading.Thread(target=append_line, daemon=True).start()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch("atk_control.cli._open", side_effect=AssertionError("mouse opened")),
            patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config)}),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            result = cli.main(
                [
                    "detect-games",
                    "--source",
                    "log",
                    "--log",
                    str(log),
                    "--duration",
                    "2.1",
                ]
            )
        self.assertEqual(result, 0, stderr.getvalue())
        self.assertIn("started: Test Game (730)", stdout.getvalue())
        self.assertNotIn("SECRET", stdout.getvalue())
        self.assertIn("steam-log", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
