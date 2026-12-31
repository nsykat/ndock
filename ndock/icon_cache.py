"""Pre-scaled icon surface cache for smooth rendering (no disk I/O during paint)."""
from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gtk


class IconCache:
    def __init__(self) -> None:
        self._cache: Dict[Tuple[str, int], GdkPixbuf.Pixbuf] = {}
        self._theme = Gtk.IconTheme.get_default()
        if self._theme is not None:
            self._theme.connect("changed", lambda *_: self.clear())

    def clear(self) -> None:
        self._cache.clear()

    def get(self, icon_name: str, size: int, fallback: Optional[GdkPixbuf.Pixbuf] = None) -> Optional[GdkPixbuf.Pixbuf]:
        size = max(16, int(size))
        key = (icon_name or "", size)
        if key in self._cache:
            return self._cache[key]

        pb: Optional[GdkPixbuf.Pixbuf] = None
        if icon_name:
            if os.path.isabs(icon_name) and os.path.isfile(icon_name):
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_name, size, size, True)
                except Exception:
                    pb = None
            elif self._theme is not None:
                for cand in (icon_name, os.path.splitext(icon_name)[0]):
                    try:
                        pb = self._theme.load_icon(cand, size, Gtk.IconLookupFlags.FORCE_SIZE)
                        if pb is not None:
                            break
                    except Exception:
                        continue

        if pb is None and fallback is not None:
            try:
                pb = fallback.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)
            except Exception:
                pb = fallback

        if pb is None and self._theme is not None:
            try:
                pb = self._theme.load_icon("application-x-executable", size, Gtk.IconLookupFlags.FORCE_SIZE)
            except Exception:
                pb = None

        if pb is not None:
            self._cache[key] = pb
        return pb
