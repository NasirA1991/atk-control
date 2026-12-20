"""Interactive design study. Synthetic activity and profiles only, no HID access."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))

# Reuse the gallery's isolated config and native GTK capture path.
from aliases import labels  # noqa: E402
from generate_screenshots import (  # noqa: E402
    Adw,
    DemoWorker,
    GLib,
    Gtk,
    MainWindow,
    _capture_window,
)
from gi.repository import Gdk, Pango  # noqa: E402
from icons import steam_candidate, steam_pixbuf  # noqa: E402
from profile_view import preview_rows, sample  # noqa: E402


class Preview(MainWindow):
    ids = ("730", "570", "1145360", "620", "440")
    initials = ("CS", "D2", "H", "P2", "TF", "AS", "NF", "TW", "DB", "RC", "SL", "DR", "SR")

    sources = (
        "Steam",
        "Steam",
        "Steam",
        "Steam",
        "Steam",
        "Faugus",
        "Lutris",
        "Heroic",
        "Epic Games Launcher",
        "Bottles",
        "Minigalaxy",
        "RetroArch",
        "Dolphin",
    )

    def _install_css(self):
        super()._install_css()
        colors = ("#94501f", "#963b49", "#366755", "#33649c", "#77559a")
        style = ".game-icon {border-radius: 7px; color: white; font-weight: 800; font-size: 12px;}"
        style += "".join(f".tile{i} {{background-color: {c};}}" for i, c in enumerate(colors))
        style += ".beta-tag {font-size: 11px; border-radius: 6px; padding: 1px 5px; background-color: alpha(currentColor,0.12);}"
        provider = Gtk.CssProvider()
        provider.load_from_data(style.encode())
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def tile(self, i, pixels):
        if i in self.local:
            tile = Gtk.Image.new_from_paintable(self.local[i])
            tile.set_pixel_size(pixels)
            tile.set_overflow(Gtk.Overflow.HIDDEN)
        else:
            tile = Gtk.Label(label=self.initials[i])
            tile.add_css_class(f"tile{i % 5}")
        tile.add_css_class("game-icon")
        tile.set_size_request(pixels, pixels)
        tile.set_valign(Gtk.Align.CENTER)
        tile.set_tooltip_text(self.titles[i])
        return tile

    def _build_actions(self):
        # No live support report or external actions in this demo.
        pass

    # Saved values and titles are fictional fixtures, not a real device read.
    desktop_name = "Everyday"
    names = ("Competitive", "Adventure", "Creative")
    titles = (
        "Counter-Strike 2",
        "Dota 2",
        "Hades",
        "Portal 2",
        "Team Fortress 2",
        "Amber Summit",
        "Night Flight",
        "Tidal Winds",
        "Deep Blue",
        "Red Circuit",
        "Silver Lake",
        "Desert Rally",
        "Solar Run",
    )

    def show_profiles(self):
        self.demo_state, self.demo_caps = sample("--a9" in sys.argv)
        button = Gtk.Button()
        button.add_css_class("nav-button")
        row = Gtk.Box(spacing=8)
        row.append(Gtk.Image.new_from_icon_name("applications-games-symbolic"))
        row.append(Gtk.Label(label="Game Profiles"))
        badge = Gtk.Label(label="Beta")
        badge.add_css_class("beta-tag")
        row.append(badge)
        button.set_child(row)
        self._set_a11y_label(button, "Game Profiles, Beta")
        self.nav_buttons["preferences"].get_parent().insert_child_after(
            button, self.nav_buttons["device"]
        )
        self.nav_buttons["games"] = button
        self.stack.add_named(self._build_games(), "games")
        self._select_page("games", remember=False)

    def show_names(self):
        # Isolate the study from maintenance and hardware actions.
        self.stack.remove(self.stack.get_child_by_name("device"))
        page, root = self._page("Device", "")
        self.stack.add_named(page, "device")
        card, body = self._card("Onboard profiles")
        root.append(card)
        self.entries = []
        for slot, name in enumerate([self.desktop_name, *self.names], 1):
            entry = Gtk.Entry(text=name, placeholder_text=f"Profile {slot}", width_chars=24)
            self._setting_row(
                f"Profile {slot}", "Active" if slot == self.demo_state.profile else "", entry, body
            )
            self.entries.append(entry)
            entry.connect("changed", self.validate_names)
        self.save_names = Gtk.Button(label="Save names")
        self.save_names.add_css_class("suggested-action")
        self.save_names.connect("clicked", self.apply_names)
        self.note = self._label("", "row-sub", wrap=True)
        self.note.set_hexpand(True)
        line = Gtk.Box(spacing=10)
        line.append(self.note)
        line.append(self.save_names)
        body.append(line)
        card, body = self._card("Tray menu preview")
        root.append(card)
        self.tray_labels = []
        for slot in range(1, 5):
            row = Gtk.Box(spacing=12)
            row.append(
                Gtk.Image.new_from_icon_name(
                    "object-select-symbolic" if slot == self.demo_state.profile else None
                )
            )
            item = self._label("", "row-title")
            row.append(item)
            body.append(row)
            self.tray_labels.append(item)
        for label in (self.left[1], self.right[1], self.sidebar_link):
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(16)
        self.receiver_text = self.sidebar_link.get_text().splitlines()[0]
        self.apply_names()

    def validate_names(self, *_):
        try:
            values = labels(entry.get_text() for entry in self.entries)
        except ValueError as error:
            self.note.set_text(str(error))
            self.save_names.set_sensitive(False)
            return
        self.note.set_text("Names stay in ATK Control. Clear a name to reset it.")
        self.save_names.set_sensitive(values != [self.desktop_name, *self.names])

    def apply_names(self, *_):
        values = labels(entry.get_text() for entry in self.entries)
        self.desktop_name, *self.names = values
        for slot, (entry, item, value) in enumerate(zip(self.entries, self.tray_labels, values), 1):
            entry.set_text(value)
            item.set_text(f"{slot}  ·  {value}")
        active = self.demo_state.profile
        self.sidebar_link.set_text(f"{self.receiver_text}\n{active} · {values[active - 1]}")
        self.metric_values["profile"].set_text(values[active - 1])
        self.left[1].set_text(self.desktop_name)
        index = self.target.get_selected()
        self.target.handler_block(self.selection_handler)
        try:
            self.target.set_model(Gtk.StringList.new(self.names))
            self.target.set_selected(index)
        finally:
            self.target.handler_unblock(self.selection_handler)
        self.validate_names()
        self.refresh()

    def _build_games(self):
        self.local = {}
        # Only five explicit examples, never a scan. Published captures use initials.
        if "--local-icons" in sys.argv and "--capture" not in sys.argv:
            cache = Path.home() / ".steam/steam/appcache/librarycache"
            for i, key in enumerate(self.ids):
                icon = steam_pixbuf(steam_candidate(cache, key))
                if icon is not None:
                    self.local[i] = Gdk.Texture.new_for_pixbuf(icon)
        self.running = False
        self.assignments = [0, 0, 1] + [None] * (len(self.titles) - 3)
        page, root = self._page("Game Profiles", "")
        label = self._label
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=15)
        hero.add_css_class("hero-card")
        strip = Gtk.Box(spacing=18)
        self.left, self.right = [], []
        for column, icon in (
            (self.left, "computer-symbolic"),
            (self.right, "applications-games-symbolic"),
        ):
            if column is self.right:
                strip.append(Gtk.Image(icon_name="go-next-symbolic"))
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
            head = Gtk.Box(spacing=7)
            head.append(Gtk.Image(icon_name=icon))
            column.append(label("", "row-title"))
            head.append(column[-1])
            cell.append(head)
            for css in ("metric-value", "row-sub"):
                column.append(label("", css))
                cell.append(column[-1])
            strip.append(cell)
        hero.append(strip)
        root.append(hero)
        self.left[1].set_text(self.desktop_name)
        card, body = self._card()
        self.target = Gtk.DropDown.new_from_strings(list(self.names))
        self._setting_row("Use profile", "", self.target, body)
        body.append(Gtk.Separator())
        self.games = Gtk.Button()
        self.games.connect("clicked", self.choose)
        self.hint = label("", "row-sub", wrap=True)
        self.hint.set_max_width_chars(32)
        group = Gtk.Box(spacing=7)
        self.tiles = [self.tile(i, 26) for i in range(len(self.titles))]
        for tile in self.tiles:
            group.append(tile)
        self.group = group
        group.append(self.games)
        row = self._setting_row("Linked games", "", group, body)
        row.get_first_child().append(self.hint)
        body.append(Gtk.Separator())
        self.details = Gtk.Button(label="View settings")
        self.details.connect("clicked", self.review)
        self._setting_row("Mouse settings", "", self.details, body)
        root.append(card)
        footer = Gtk.Box(spacing=16)
        self.action = Gtk.Button(valign=Gtk.Align.CENTER)
        self.action.add_css_class("suggested-action")
        self.action.connect("clicked", self.toggle)
        self.status = label("", "row-sub", wrap=True)
        self.status.set_hexpand(True)
        footer.append(self.status)
        footer.append(self.action)
        root.append(footer)
        self.selection_handler = self.target.connect("notify::selected", self.refresh)
        self.refresh()
        return page

    def sheet(self, title, subtitle):
        dialog = Adw.Dialog(title=title, content_width=510)
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_start(20)
        box.set_margin_end(20)
        box.set_margin_bottom(22)
        if subtitle:
            box.append(self._label(subtitle, "row-sub", wrap=True))
        toolbar.set_content(box)
        dialog.set_child(toolbar)
        self.dialog = dialog
        return box

    def review(self, *_):
        index = self.target.get_selected()
        box = self.sheet(self.names[index], f"Profile {index + 2} on this mouse")
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        values = preview_rows(self.demo_state, self.demo_caps, index)
        for title, features in (
            ("DPI and report rate", ("dpi", "polling")),
            ("Buttons", ("buttons",)),
            ("Sensor", ("sensor_mode", "lift_off")),
            ("Click response", ("debounce",)),
            ("Motion", ("motion_sync",)),
            ("Lighting", ("lighting",)),
        ):
            value = "  ·  ".join(values[k] for k in features if k in values)
            if not value:
                continue
            item = Adw.ActionRow(title=title)
            item.add_suffix(self._label(value, "row-sub"))
            rows.append(item)
        box.append(rows)
        box.append(
            self._label("Switch to this profile to edit its settings.", "row-sub", wrap=True)
        )
        self.dialog.present(self)

    def choose(self, *_):
        index = self.target.get_selected()
        box = self.sheet(f"Games for {self.names[index]}", "")
        search = Gtk.SearchEntry(placeholder_text="Search games or launchers")
        box.append(search)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        flags = []
        order = sorted(
            range(len(self.titles)), key=lambda i: (self.assignments[i] != index, self.titles[i])
        )
        for i in order:
            title, owner = self.titles[i], self.assignments[i]
            check = Gtk.CheckButton(active=owner == index)
            line = Gtk.Box(spacing=12)
            line.set_margin_start(8)
            line.append(self.tile(i, 32))
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            text.append(self._label(title, "row-title"))
            text.append(self._label(self.sources[i], "row-sub"))
            line.append(text)
            check.set_child(line)
            self._set_a11y_label(check, title + ", " + self.sources[i])
            check.set_margin_top(11)
            check.set_margin_bottom(11)
            check.set_margin_start(12)
            flags.append(check)
            rows.append(check)
        scroll = Gtk.ScrolledWindow(min_content_height=350, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(rows)
        box.append(scroll)
        info = self._label("", "row-sub", wrap=True)
        box.append(info)

        def update(*_):
            moved = [
                self.titles[n]
                for n, flag in zip(order, flags)
                if flag.get_active() and self.assignments[n] not in (None, index)
            ]
            info.set_text("Move " + ", ".join(moved) + " from another profile?" if moved else "")

            info.set_visible(bool(moved))

        def apply(*_):
            for n, flag in zip(order, flags):
                if flag.get_active():
                    self.assignments[n] = index
                elif self.assignments[n] == index:
                    self.assignments[n] = None
            self.refresh()
            self.dialog.close()

        for flag in flags:
            flag.connect("toggled", update)
        update()

        def matches(row):
            i = order[row.get_index()]
            return (
                search.get_text().casefold() in (self.titles[i] + " " + self.sources[i]).casefold()
            )

        rows.set_filter_func(matches)
        search.connect("search-changed", lambda *_: rows.invalidate_filter())
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", apply)
        actions = Gtk.Box(spacing=10, homogeneous=True)
        add = Gtk.Button(label="Add game manually")
        add.connect("clicked", lambda *_: self.manual(apply))
        self.add_game = add
        actions.append(add)
        actions.append(save)
        box.append(actions)
        rows.set_placeholder(self._label("No matches. Add a game manually.", "row-sub", xalign=0.5))
        self.dialog.present(self)

    def manual(self, apply):
        parent = self.dialog
        index = self.target.get_selected()
        box = self.sheet("Add game", "")
        child = self.dialog
        self.dialog = parent
        original = parent.get_child()
        content = child.get_child()
        child.set_child(None)
        parent.set_child(content)
        parent.set_title("Add game")
        parent.set_content_height(244)

        def back(*_):
            parent.set_child(original)
            parent.set_content_height(-1)
            parent.set_title(f"Games for {self.names[index]}")

        title = Gtk.Entry(placeholder_text="Game or application name", max_length=48)
        self._set_a11y_label(title, "Game or application name")
        box.append(title)
        selected = self._label("Optional", "row-sub", wrap=True)
        browse = Gtk.Button(label="Browse…")
        row = self._setting_row("Game file or shortcut", "", browse, box)
        row.get_first_child().append(selected)

        def picked(dialog, result):
            try:
                item = dialog.open_finish(result)
            except GLib.Error:
                return
            name = item.get_basename()
            if name:
                selected.set_text(name)
                if not title.get_text().strip():
                    title.set_text(Path(name).stem)

        browse.connect(
            "clicked",
            lambda *_: Gtk.FileDialog(title="Choose a game file").open(self, None, picked),
        )
        explanation = self._label(
            "Use the tray to switch profiles for this game.", "row-sub", wrap=True
        )
        box.append(explanation)
        save = Gtk.Button(label="Add game", sensitive=False)
        save.add_css_class("suggested-action")

        def validate(*_):
            name = title.get_text().strip()
            duplicate = any(
                name.casefold() == t.casefold() and source == "Manual"
                for t, source in zip(self.titles, self.sources)
            )
            save.set_sensitive(bool(name) and name.isprintable() and not duplicate)
            explanation.set_text(
                "This game is already in your list."
                if duplicate
                else "Use the tray to switch profiles for this game."
            )

        def commit(*_):
            name = title.get_text().strip()
            self.titles += (name,)
            self.sources += ("Manual",)
            self.initials += ("".join(word[0] for word in name.split())[:2].upper(),)
            self.assignments.append(index)
            tile = self.tile(len(self.tiles), 26)
            self.group.insert_child_after(tile, self.tiles[-1])
            self.tiles.append(tile)
            apply()

        title.connect("changed", validate)
        save.connect("clicked", commit)
        controls = Gtk.Box(spacing=10, homogeneous=True)
        cancel = Gtk.Button(label="Back")
        cancel.connect("clicked", back)
        controls.append(cancel)
        controls.append(save)
        box.append(controls)
        self.manual_entry, self.manual_save = title, save

    def toggle(self, *_):
        self.running = not self.running
        self.refresh()

    def refresh(self, *_):
        index = self.target.get_selected()
        chosen = [t for t, owner in zip(self.titles, self.assignments) if owner == index]
        self.left[0].set_text("Return to" if self.running else "Desktop")
        self.right[0].set_text("Preview" if self.running else "In game")
        self.right[1].set_text(self.names[index])
        for label in (self.left[1], self.right[1], self.sidebar_link):
            label.set_tooltip_text(label.get_text())
        state = self.demo_state
        values = preview_rows(state, self.demo_caps, index)
        current = {"dpi": f"{state.dpi:,} DPI", "polling": f"{state.polling_rate:,} Hz"}
        for column, data in ((self.left, current), (self.right, values)):
            column[2].set_text("  ·  ".join(data[k] for k in current if k in values))
        allowed = state.can_write("profile")
        self.action.set_sensitive(allowed)
        self.details.set_sensitive(bool(values))
        self.games.set_label(f"{len(chosen)} game{'s' if len(chosen) != 1 else ''}  ›")
        count = 0
        for tile, owner in zip(self.tiles, self.assignments):
            tile.set_visible(owner == index and count < 2)
            count += owner == index
        self.hint.set_text(
            (
                "  ·  ".join(chosen)
                if len(chosen) <= 2
                else ", ".join(chosen[:2]) + f" +{len(chosen) - 2}"
            )
            or "Manual switching only"
        )
        name = chosen[0] if chosen else "Manual session"
        self.status.set_text(
            f"Previewing {name}"
            if self.running
            else "Preview only. Your mouse settings stay the same."
            if chosen
            else "Link a game or switch manually."
        )
        self.action.set_label("End preview" if self.running else "Preview switch")
        for widget in (self.target, self.games):
            widget.set_sensitive(allowed and not self.running)


def main():
    capture = "--capture" in sys.argv
    app = Adw.Application(application_id="io.github.atkcontrol.GamePreview")
    failures = []

    def activate(application):
        worker = DemoWorker(lambda *_: None, lambda *_: None)
        window = Preview(worker, initial_page="preferences")
        window.set_title("ATK Control · Design preview")
        application.add_window(window)
        window.set_default_size(1020, 740)
        window.set_resizable(not capture)
        window.on_link(True, None)
        window.show_profiles()
        window.on_state(window.demo_state, set(), window.demo_caps)
        window.show_names()
        window.nav_buttons["games"].connect(
            "clicked", lambda _: window._select_page("games", remember=False)
        )
        for key, button in window.nav_buttons.items():
            if key in ("games", "device"):
                continue
            button.set_can_target(False)
            button.set_focusable(False)
        window.present()
        if capture:
            if "--a9" in sys.argv:
                window.set_resizable(True)
                GLib.timeout_add(250, window.review)
            shots = iter(
                ["a9"]
                if "--a9" in sys.argv
                else ["desktop", "playing", "methods", "manual", "settings", "device"]
            )

            def save():
                try:
                    name = next(shots)
                    _capture_window(
                        window, HERE / f"{name}.png", (window.get_width(), window.get_height())
                    )
                    if name == "settings":
                        window.dialog.close()
                        window._select_page("device", remember=False)
                        return True
                    if name == "device":
                        previous = list(window.assignments)
                        window.entries[1].set_text("Arena")
                        window.save_names.emit("clicked")
                        assert window.right[1].get_text() == "Arena"
                        assert window.tray_labels[1].get_text() == "2  ·  Arena"
                        assert window.assignments == previous
                    if name == "desktop":
                        window.toggle()
                        return True
                    if name == "playing":
                        window.toggle()
                        assert window.left[1].get_text() == "Everyday"
                        window.set_resizable(True)
                        window.choose()
                        return True
                    if name == "methods":
                        window.add_game.emit("clicked")
                        window.manual_entry.set_text("Orbit Rally")
                        return True
                    if name == "manual":
                        window.manual_save.emit("clicked")
                        assert window.titles[-1] == "Orbit Rally" and window.assignments[-1] == 0
                        GLib.timeout_add(250, window.review)
                        return True
                except Exception as error:
                    failures.append(error)
                application.quit()
                return False

            GLib.timeout_add(650, save)

    app.connect("activate", activate)
    app.run([])
    if failures:
        raise failures[0]


if __name__ == "__main__":
    main()
