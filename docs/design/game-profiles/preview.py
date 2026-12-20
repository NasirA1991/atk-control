"""Interactive design study. Synthetic activity and profiles only, no HID access."""

import sys
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))

# Reuse the gallery's isolated config and native GTK capture path.
from generate_screenshots import (  # noqa: E402
    Adw,
    DemoWorker,
    GLib,
    Gtk,
    MainWindow,
    _capture_window,
)


class Preview(MainWindow):
    def _build_actions(self):
        # No live support report or external actions in this demo.
        pass

    methods = (
        ("Manual", "Start and end sessions from the window or tray.", "input-mouse-symbolic"),
        ("Selected games", "Add a launch option to the games you choose.", "applications-games-symbolic"),
        ("GameMode", "Follow apps that request Feral GameMode.", "media-playback-start-symbolic"),
        ("game-performance", "Follow the CachyOS wrapper on a single-user PC.", "utilities-system-monitor-symbolic"),
    )

    def _build_preferences(self):
        self.running = False
        self.source = 1
        page, root = self._page("Game profiles", "")
        label = self._label
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=15)
        hero.add_css_class("hero-card")
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Image(icon_name="input-mouse-symbolic"))
        device = label("MAD R +   /   8K LINK", "eyebrow")
        device.set_hexpand(True)
        top.append(device)
        top.append(label("PREVIEW", "hero-badge"))
        hero.append(top)
        strip = Gtk.Box(spacing=18)
        self.left, self.right = [], []
        for column, icon, title in (
            (self.left, "computer-symbolic", "Desktop"),
            (self.right, "applications-games-symbolic", "Gaming"),
        ):
            if column is self.right:
                strip.append(Gtk.Image(icon_name="go-next-symbolic"))
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            cell.set_hexpand(True)
            head = Gtk.Box(spacing=7)
            head.append(Gtk.Image(icon_name=icon))
            head.append(label(title, "row-title"))
            cell.append(head)
            for css in ("metric-value", "row-sub"):
                column.append(label("", css))
                cell.append(column[-1])
            strip.append(cell)
        hero.append(strip)
        root.append(hero)

        card, body = self._card()
        self.method = Gtk.Button()
        self.method.connect("clicked", self.choose)
        self.hint = label("", "row-sub", wrap=True)
        row = self._setting_row("Start a session", "", self.method, body)
        row.get_first_child().append(self.hint)
        body.append(Gtk.Separator())
        self.mode = Gtk.DropDown.new_from_strings(["Onboard profile", "Report rate only"])
        self._setting_row("What changes", "", self.mode, body)
        body.append(Gtk.Separator())
        self.profiles = Gtk.DropDown.new_from_strings(["Profile 2", "Profile 3", "Profile 4"])
        self.rates = Gtk.DropDown.new_from_strings(["2,000 Hz", "4,000 Hz", "8,000 Hz"])
        self.rates.set_selected(1)
        self.profile_row = self._setting_row("While playing", "DPI and buttons can change with the profile.",
                                             self.profiles, body)
        self.rate_row = self._setting_row("While playing", "Higher rates use more battery power.",
                                          self.rates, body)
        root.append(card)
        test, controls = self._card()
        self.action = Gtk.Button()
        self.action.add_css_class("suggested-action")
        self.action.connect("clicked", self.toggle)
        self.status = label("", "row-sub", wrap=True)
        row = self._setting_row("Preview a session", "", self.action, controls)
        row.get_first_child().append(self.status)
        self.help = Gtk.Expander()
        self.guide = label("", "row-sub", wrap=True)
        self.guide.set_selectable(True)
        self.guide.set_margin_top(8)
        self.help.set_child(self.guide)
        controls.append(self.help)
        root.append(test)
        root.append(label("Keep ATK Control running. Switching windows won’t end a session.",
                          "row-sub", wrap=True))
        for widget in (self.profiles, self.rates, self.mode):
            widget.connect("notify::selected", self.refresh)
        self.refresh()
        return page

    def choose(self, *_):
        dialog = Adw.Dialog(title="Start a session", content_width=494)
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_start(20)
        box.set_margin_end(20)
        box.set_margin_bottom(22)
        box.append(self._label("Choose one method. You can always switch manually.",
                               "row-sub", wrap=True))
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")

        def pick(_row, index):
            self.source = index
            self.help.set_expanded(False)
            self.refresh()
            dialog.close()

        for i, (name, hint, icon) in enumerate(self.methods):
            option = Adw.ActionRow(title=name, subtitle=hint, activatable=True)
            option.add_prefix(Gtk.Image(icon_name=icon))
            if self.source == i:
                option.add_suffix(Gtk.Image(icon_name="object-select-symbolic"))
                option.update_property([Gtk.AccessibleProperty.DESCRIPTION], ["Selected"])
            option.connect("activated", pick, i)
            rows.append(option)
        box.append(rows)
        box.append(self._label("Example sources · Availability depends on your setup.",
                               "row-sub", wrap=True))
        toolbar.set_content(box)
        dialog.set_child(toolbar)
        dialog.present(self)
        self.dialog = dialog

    def toggle(self, *_):
        self.running = not self.running
        self.refresh()

    def refresh(self, *_):
        rate = bool(self.mode.get_selected())
        self.profile_row.set_visible(not rate)
        self.rate_row.set_visible(rate)
        target = (self.rates if rate else self.profiles).get_selected_item().get_string()
        base = "1,000 Hz" if rate else "Profile 1"
        source, hint, _ = self.methods[self.source]
        self.method.set_label(source + "  ›")
        self.hint.set_text(hint)
        self.left[0].set_text(base)
        self.right[0].set_text(target)
        self.left[1].set_text("Restore after play" if self.running else "Active now")
        self.right[1].set_text("Active in test" if self.running else "When a session starts")
        self.status.set_text(f"Simulated session · Return to {base} on exit." if self.running else
                             "Try the switch without changing your mouse.")
        self.action.set_label("End test" if self.running else "Start test")
        self.help.set_label(("Manual control", "Set up your launcher", "How GameMode works",
                             "How game-performance works")[self.source])
        self.guide.set_text((
            "Use Start gaming in the window or tray. End gaming returns to your previous setting.",
            "Planned for native Steam, Lutris and Heroic. Each selected game gets a launch "
            "prefix. Sandboxed launchers may need GameMode or manual control instead.",
            "GameMode also changes system performance. A game must request it. "
            "Test with a real launch before enabling automatic switching.",
            "The CachyOS wrapper may leave a power request visible to all users. "
            "Only use it on a trusted single-user computer after a successful test.",
        )[self.source])
        for widget in (self.method, self.mode, self.profiles, self.rates):
            widget.set_sensitive(not self.running)


def main():
    capture = "--capture" in sys.argv
    app = Adw.Application(application_id="io.github.atkcontrol.GamePreview")
    failures = []

    def activate(application):
        worker = DemoWorker(lambda *_: None, lambda *_: None)
        window = Preview(worker, initial_page="preferences")
        window.set_title("ATK Control · Design preview")
        application.add_window(window)
        window.set_default_size(1060, 820)
        window.set_resizable(not capture)
        window.on_link(True, None)
        window.on_state(replace(worker._demo_state(), profile=1, polling_rate=1000),
                        set(), worker.capabilities)
        # Only the proposed Preferences subpage is interactive.
        for button in window.nav_buttons.values():
            button.set_can_target(False)
            button.set_focusable(False)
        window.present()
        if capture:
            shots = iter(["desktop", "playing", "methods"])

            def save():
                try:
                    name = next(shots)
                    _capture_window(window, HERE / f"{name}.png", (window.get_width(), window.get_height()))
                    if name == "desktop":
                        window.mode.set_selected(1)
                        window.toggle()
                        return True
                    if name == "playing":
                        window.toggle()
                        assert window.left[0].get_text() == "1,000 Hz"
                        window.set_resizable(True)
                        window.choose()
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
