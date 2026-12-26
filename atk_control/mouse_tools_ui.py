"""Device dialogs, imported only when opened."""
from __future__ import annotations

from pathlib import Path

from gi.repository import Adw, GLib, Gtk

from . import diagnostics
from . import mouse_tools as tools
from .game_preview import snapshot_from_state, snapshot_is_stale, validate_snapshot


def open_tool(window, action: str):
    dialog = Adw.Dialog()
    dialog.set_title({"snapshot": "Settings snapshot", "verify": "Verify your mouse",
                      "diagnostics": "Diagnostics"}[action])
    dialog.set_content_width(560)
    dialog.set_content_height(620 if action == "snapshot" else 510)
    toolbar = Adw.ToolbarView()
    toolbar.add_top_bar(Adw.HeaderBar())
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    body.set_margin_start(18)
    body.set_margin_end(18)
    body.set_margin_top(12)
    body.set_margin_bottom(18)
    scroll.set_child(body)
    toolbar.set_content(scroll)
    dialog.set_child(toolbar)
    if action == "snapshot":
        _snapshot(window, dialog, body)
    elif action == "verify":
        _verify(window, dialog, body)
    else:
        from .input_tests import build_tests

        build_tests(window, dialog, body)
    dialog.present(window)
    return dialog


def _button(label, callback, primary=False):
    button = Gtk.Button(label=label)
    if primary:
        button.add_css_class("suggested-action")
    button.connect("clicked", callback)
    return button


def _verify(window, dialog, body):
    state = window._state
    generation = window._worker_generation()
    body.append(window._label(
        "Readings from this connection when you opened the check. A missing reading can mean "
        "the mouse does not provide it. This check never changes settings.", "row-sub", wrap=True))
    for name, value in tools.verification(state):
        missing = "Not checked" if name in ("Receiver", "USB cable") else "Unavailable"
        row = Gtk.Box(spacing=10)
        row.append(Gtk.Image.new_from_icon_name("emblem-ok-symbolic" if value else "list-remove-symbolic"))
        row.append(window._label(name, "row-title"))
        label = window._label(value or missing, "row-sub", xalign=1, wrap=True)
        label.set_hexpand(True)
        row.append(label)
        body.append(row)
    body.append(window._label(
        "Save one report per connection. To check the other link, reconnect and open this check again.",
        "row-sub", wrap=True))

    def save(_button):
        dialog.close()
        if not window._connected or window._worker_generation() != generation:
            window.toast("Connection changed. Open the check again.")
            return
        window._save_report()

    if window._report_include_raw():
        body.append(window._label("Raw register data is selected on the Device page.", "warning", wrap=True))
    body.append(_button("Save support report", save, True))


def _export(window, record, model):
    picker = Gtk.FileDialog()
    picker.set_title("Export saved settings")
    picker.set_initial_name(f'ATK-profile-{record["profile"]}.txt')

    def selected(source, result):
        try:
            target = source.save_finish(result)
        except GLib.Error as exc:
            if not exc.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                window.toast("Could not open the file chooser.")
            return
        if target is None or not target.get_path():
            window.toast("Choose a local file.")
            return
        try:
            path = diagnostics._write_export(Path(target.get_path()), tools.export_text(model, record), unique=False)
            window.toast(f"Exported {path.name}")
        except OSError as exc:
            window.toast(f"Could not export settings: {exc}")

    picker.save(window, None, selected)


def _snapshot(window, dialog, body):
    state = window._state
    if not tools.settings_ready(state):
        body.append(window._label("Connect a mouse with a readable profile, DPI and polling rate "
                                  "to save or compare settings.", "row-sub", wrap=True))
        return
    enrollment = getattr(window._profile_service, "active_id", None)
    path = tools.snapshot_path(state, enrollment)
    body.append(window._label(f"{state.connected_name} · Profile {state.profile}", "title-3", wrap=True))
    if not enrollment:
        body.append(window._label("No confirmed mouse identity. Identical models using this connection "
                                  "share a saved copy for this profile.", "warning", wrap=True))
    try:
        saved = tools.load_snapshot(path, state)
        current = validate_snapshot(snapshot_from_state(state), slot=state.profile)
        stamp = tools.saved_at(saved) if saved else None
    except (OSError, ValueError, OverflowError, RecursionError):
        body.append(window._label("Could not read the snapshot or current settings. "
                                  "The saved file was left unchanged.", "row-sub", wrap=True))
        return
    status = window._label(f"Last saved · {stamp}" if saved else "No snapshot saved yet.", "row-sub", wrap=True)
    body.append(status)
    body.append(window._label("Current values are from when you opened this view. "
                              "Some settings may be shared across profiles.", "row-sub", wrap=True))
    actions = Gtk.Box(spacing=8)
    body.append(actions)
    if saved:
        warning = snapshot_is_stale(saved, state)
        if warning:
            body.append(window._label(warning, "warning", wrap=True))

    def save(button):
        if saved and button.get_label() != "Confirm replacement":
            status.set_text("Replace your saved copy with the values shown here?")
            button.set_label("Confirm replacement")
            return
        try:
            tools.save_snapshot(path, state)
        except (ValueError, OSError) as exc:
            status.set_text(f"Could not save settings: {exc}")
            return
        dialog.close()
        window.toast("Settings snapshot saved locally.")

    actions.append(_button("Replace snapshot" if saved else "Save snapshot", save, True))
    if saved:
        actions.append(_button("Export saved copy", lambda _: _export(window, saved, state.connected_name)))
    grid = Gtk.Grid(column_spacing=12, row_spacing=10, column_homogeneous=True)
    body.append(grid)
    old = tools.fields(saved) if saved else {}
    now = tools.fields(current)
    rows = [("Setting", "Saved", "Current")]
    rows.extend((key, old.get(key, "—"), now.get(key, "—")) for key in dict.fromkeys([*now, *old]))
    unchanged = []
    for i, (key, before, after) in enumerate(rows):
        for column, value in enumerate((key, before, after)):
            if not saved and column == 1:
                continue
            label = window._label(value, "row-title" if not i else "row-sub",
                                  xalign=1 if column else 0, wrap=True)
            if i and saved and before != after and column == 2:
                label.add_css_class("accent")
            grid.attach(label, column, i, 2 if not saved and not column else 1, 1)
            if i and before == after:
                unchanged.append(label)
    if saved:
        diff = Gtk.CheckButton(label="Show changes only")
        body.insert_child_after(diff, actions)
        empty = window._label("All recorded settings match.", "row-sub")
        empty.set_visible(False)
        body.append(empty)

        def filter_rows(toggle):
            only = toggle.get_active()
            for label in unchanged:
                label.set_visible(not only)
            empty.set_visible(only and old == now)

        diff.connect("toggled", filter_rows)
