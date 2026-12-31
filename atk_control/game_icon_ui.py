"""GTK icon helpers for the Game Profiles page and dialogs."""

from __future__ import annotations

import logging
import weakref
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import game_icons  # noqa: E402

logger = logging.getLogger(__name__)


class GameIconLoader:
    """Load at most two local file icons concurrently and cache textures."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="atk-game-icon"
        )
        self._cache: OrderedDict[str, Gdk.Texture | None] = OrderedDict()
        self._pending: dict[str, list[Callable[[Gdk.Texture | None], None]]] = {}
        self._versions: dict[str, int] = {}
        self._generation = 0
        self._closed = False

    def request(
        self, icon: dict[str, str] | None, callback: Callable[[Gdk.Texture | None], None]
    ) -> None:
        if self._closed:
            callback(None)
            return
        if not icon or icon.get("kind") != "file":
            callback(None)
            return
        value = icon.get("value")
        if not isinstance(value, str) or not value:
            callback(None)
            return
        if value in self._cache:
            texture = self._cache[value]
            self._cache.move_to_end(value)
            callback(texture)
            return
        if value in self._pending:
            self._pending[value].append(callback)
            return
        self._pending[value] = [callback]
        generation = self._generation
        version = self._versions.get(value, 0)
        future = self._executor.submit(
            game_icons.load_icon_pixbuf, Path(value), size=32
        )
        def finished(completed) -> None:
            GLib.idle_add(self._finished, value, completed, generation, version)

        future.add_done_callback(finished)

    def _finished(self, key: str, future, generation: int, version: int) -> bool:
        if (
            self._closed
            or generation != self._generation
            or version != self._versions.get(key, 0)
        ):
            return False
        texture: Gdk.Texture | None = None
        try:
            pixbuf = future.result()
            if pixbuf is not None:
                texture = self._texture_from_pixbuf(pixbuf)
        except Exception as exc:  # a bad local image must keep the initials
            logger.debug("game icon could not be loaded: %s", exc)
            texture = None
        if (
            self._closed
            or generation != self._generation
            or version != self._versions.get(key, 0)
        ):
            return False
        callbacks = self._pending.pop(key, [])
        self._cache[key] = texture
        self._cache.move_to_end(key)
        while len(self._cache) > 256:
            self._cache.popitem(last=False)
        for callback in callbacks:
            if (
                self._closed
                or generation != self._generation
                or version != self._versions.get(key, 0)
            ):
                break
            try:
                callback(texture)
            except Exception:
                logger.exception("game icon callback failed")
        return False

    @staticmethod
    def _texture_from_pixbuf(pixbuf):
        return Gdk.Texture.new_for_pixbuf(pixbuf)

    def invalidate(self, value: str | None = None) -> None:
        """Drop one cached path, or all paths after a library rescan."""
        if value is None:
            self._generation += 1
            self._cache.clear()
            self._versions.clear()
            pending_lists = list(self._pending.values())
            self._pending.clear()
            for callbacks in pending_lists:
                for callback in callbacks:
                    try:
                        callback(None)
                    except Exception:
                        logger.exception("game icon callback failed during invalidation")
            return
        self._cache.pop(value, None)
        self._versions[value] = self._versions.get(value, 0) + 1
        callbacks = self._pending.pop(value, [])
        for callback in callbacks:
            try:
                callback(None)
            except Exception:
                logger.exception("game icon callback failed during invalidation")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._generation += 1
        self._pending.clear()
        self._cache.clear()
        self._versions.clear()
        self._executor.shutdown(wait=False, cancel_futures=True)


class GameAvatar:
    """A small fallback-initials avatar that upgrades to local artwork."""

    def __init__(
        self,
        title: str,
        game_id: str,
        icon: dict[str, str] | None,
        *,
        size: int = 32,
        loader: GameIconLoader | None = None,
    ) -> None:
        self.title = title
        self.size = size
        self.widget = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.widget.set_size_request(size, size)
        self.widget.set_halign(Gtk.Align.CENTER)
        self.widget.set_valign(Gtk.Align.CENTER)
        self.widget.set_tooltip_text(title)
        self._fallback = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._fallback.set_halign(Gtk.Align.CENTER)
        self._fallback.set_valign(Gtk.Align.CENTER)
        self._fallback.set_size_request(size, size)
        self._fallback.add_css_class("game-avatar")
        self._fallback.add_css_class(
            f"game-avatar-{game_icons.avatar_color_index(game_id)}"
        )
        fallback_label = Gtk.Label(label=game_icons.icon_initials(title))
        fallback_label.add_css_class("game-avatar-label")
        if size < 30:
            fallback_label.add_css_class("game-avatar-label-small")
        fallback_label.set_halign(Gtk.Align.CENTER)
        fallback_label.set_vexpand(True)
        fallback_label.set_valign(Gtk.Align.CENTER)
        self._fallback.append(fallback_label)
        self._image = Gtk.Image()
        self._image.set_pixel_size(size)
        self._image.set_halign(Gtk.Align.CENTER)
        self._image.set_valign(Gtk.Align.CENTER)
        self._image.set_visible(False)
        self.widget.append(self._fallback)
        self.widget.append(self._image)
        self._file_icon: dict[str, str] | None = None
        self._loader: GameIconLoader | None = None
        if self._show_theme_icon(icon):
            return
        if icon and icon.get("kind") == "file" and loader is not None:
            self._file_icon = icon
            self._loader = loader
            self.widget.connect("map", self._load_file_icon)

    def _show_theme_icon(self, icon: dict[str, str] | None) -> bool:
        if not icon or icon.get("kind") != "theme":
            return False
        name = icon.get("value")
        if not isinstance(name, str) or not name:
            return False
        display = Gdk.Display.get_default()
        if display is None:
            return False
        try:
            theme = Gtk.IconTheme.get_for_display(display)
            if not theme.has_icon(name):
                return False
        except Exception:
            return False
        self._image.set_from_icon_name(name)
        self._image.set_pixel_size(self.size)
        self._image.set_visible(True)
        self._fallback.set_visible(False)
        return True

    def set_texture(self, texture: Gdk.Texture | None) -> None:
        if texture is None:
            return
        self._image.set_from_paintable(texture)
        self._image.set_pixel_size(self.size)
        self._image.set_visible(True)
        self._fallback.set_visible(False)

    def _load_file_icon(self, *_args) -> None:
        icon = self._file_icon
        loader = self._loader
        if icon is None or loader is None:
            return
        self._file_icon = None
        reference = weakref.ref(self)
        loader.request(icon, partial(_apply_texture, reference))


def _apply_texture(
    reference: weakref.ReferenceType[GameAvatar], texture: Gdk.Texture | None
) -> None:
    avatar = reference()
    if avatar is not None:
        avatar.set_texture(texture)
