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

    def _build_preferences(self):
        self.running = False
        page, root = self._page("Game profiles", "")
        label = self._label
        self.hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.hero.add_css_class("hero-card")
        line = Gtk.Box(spacing=10)
        self.badge = label("", "eyebrow")
        self.badge.set_hexpand(True)
        line.append(self.badge)
        line.append(label("MAD R +   /   8K LINK", "hero-sub"))
        self.hero.append(line)
        self.summary = label("", "metric-value")
        self.hero.append(self.summary)
        self.detail = label("", "row-sub", wrap=True)
        self.hero.append(self.detail)
        root.append(self.hero)

        card, body = self._card()
        self.auto = Gtk.Switch(active=True)
        self._setting_row("Follow GameMode", "Switch when a game requests Feral GameMode.",
                          self.auto, body)
        body.append(Gtk.Separator())
        self.mode = Gtk.DropDown.new_from_strings(["Onboard profile", "Report rate only"])
        self._setting_row("What changes", "Use a profile already saved on the mouse.",
                          self.mode, body)
        self.mode_hint = self.mode.get_parent().get_first_child().get_last_child()
        body.append(Gtk.Separator())
        self.profiles = Gtk.DropDown.new_from_strings(["Profile 2", "Profile 3", "Profile 4"])
        self.rates = Gtk.DropDown.new_from_strings(["2,000 Hz", "4,000 Hz", "8,000 Hz"])
        self.rates.set_selected(1)
        self.profile_row = self._setting_row("While playing", "DPI and button assignments may also change.",
                                             self.profiles, body)
        self.rate_row = self._setting_row("While playing", "Higher rates use more battery power.",
                                          self.rates, body)
        root.append(card)

        help_card, help_body = self._card()
        self.action = Gtk.Button()
        self.action.add_css_class("suggested-action")
        self.action.connect("clicked", self.toggle)
        self._setting_row("Test the switch", "Preview only. Your mouse stays unchanged.",
                          self.action, help_body)
        self.help = Gtk.Expander(label="Set up Steam, Heroic or Lutris")
        guide = label("For Steam, add gamemoderun %command% to the game’s launch options "
                      "if gamemoderun is available there. For Heroic or Lutris, enable "
                      "GameMode in game settings. GameMode also changes system performance.",
                      "row-sub", wrap=True)
        guide.set_selectable(True)
        guide.set_margin_top(8)
        self.help.set_child(guide)
        help_body.append(self.help)
        root.append(help_card)
        root.append(label("Keep ATK Control running in the tray. Switching windows won’t end a session.",
                          "row-sub", wrap=True))
        for widget in (self.profiles, self.rates, self.mode):
            widget.connect("notify::selected", self.refresh)
        self.auto.connect("notify::active", self.refresh)
        self.refresh()
        return page

    def toggle(self, *_):
        self.running = not self.running
        self.refresh()

    def refresh(self, *_):
        rate = bool(self.mode.get_selected())
        self.profile_row.set_visible(not rate)
        self.rate_row.set_visible(rate)
        self.mode_hint.set_text("Keep the same DPI and buttons." if rate else
                                "Use a profile already saved on the mouse.")
        target = (self.rates if rate else self.profiles).get_selected_item().get_string()
        base = "1,000 Hz" if rate else "Profile 1"
        source = "GameMode" if self.auto.get_active() else "Manual"
        self.badge.set_text(("PLAYING" if self.running else "DESKTOP") + "   /   " + source.upper())
        self.summary.set_text(target if self.running else "Profile 1   ·   1,000 Hz")
        self.detail.set_text(f"Return to {base} when the session ends." if self.running else
                             f"Switch to {target} for games, then return to {base}.")
        self.action.set_label("End test" if self.running else "Start test")
        self.help.set_visible(self.auto.get_active())
        for widget in (self.auto, self.mode, self.profiles, self.rates):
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
        window.set_resizable(False)
        window.on_link(True, None)
        window.on_state(replace(worker._demo_state(), profile=1, polling_rate=1000),
                        set(), worker.capabilities)
        # Only the proposed Preferences subpage is interactive.
        for button in window.nav_buttons.values():
            button.set_can_target(False)
            button.set_focusable(False)
        window.present()
        if capture:
            shots = iter(["desktop", "playing"])

            def save():
                try:
                    name = next(shots)
                    _capture_window(window, HERE / f"{name}.png", (window.get_width(), window.get_height()))
                    if name == "desktop":
                        window.mode.set_selected(1)
                        window.toggle()
                        return True
                    window.toggle()
                    assert window.summary.get_text().endswith("1,000 Hz")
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
