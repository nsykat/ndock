"""Single-instance GTK 3 application skeleton for NDock (Phase 0)."""
from __future__ import annotations

import os
import signal
import sys
from typing import List

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from ndock import __app_id__, __app_name__, __version__
from ndock.settings import Settings


def _load_css(settings: Settings) -> None:
    if settings.get("theme", "nos-dark") == "system":
        return
    css_path = os.path.join(os.path.dirname(__file__), "style", "ndock-dark.css")
    if not os.path.isfile(css_path):
        return
    provider = Gtk.CssProvider()
    try:
        provider.load_from_path(css_path)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
    except Exception:
        pass


class _SkeletonDockWindow(Gtk.ApplicationWindow):
    """Minimal RGBA dock pill window placeholder (expanded in Phase 1)."""

    def __init__(self, app: Gtk.Application, settings: Settings) -> None:
        super().__init__(application=app, title=__app_name__)
        self.settings = settings
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_app_paintable(True)
        self.set_keep_above(True)
        self.stick()

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self._area = Gtk.DrawingArea()
        self._area.set_size_request(320, 68)
        self._area.connect("draw", self._on_draw)
        self.add(self._area)
        self.move((screen.get_width() - 320) // 2, screen.get_height() - 80)

    def _on_draw(self, _w: Gtk.Widget, cr) -> bool:
        cr.set_operator(0)  # CLEAR
        cr.paint()
        cr.set_operator(2)  # OVER
        x, y, w, h, r = 8.0, 8.0, 304.0, 52.0, 16.0
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -1.5708, 0)
        cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
        cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
        cr.arc(x + r, y + r, r, 3.1416, 4.7124)
        cr.close_path()
        cr.set_source_rgba(0.06, 0.09, 0.16, 0.78)
        cr.fill_preserve()
        cr.set_source_rgba(0.73, 0.90, 0.99, 0.28)
        cr.set_line_width(1.2)
        cr.stroke()
        return True


class NDockApplication(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=__app_id__,
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.settings = Settings()
        self._win: _SkeletonDockWindow | None = None

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        _load_css(self.settings)

    def do_activate(self) -> None:
        if self._win is None:
            self._win = _SkeletonDockWindow(self, self.settings)
            self._win.show_all()
        else:
            self._win.present()


def main(argv: List[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    if "--version" in args:
        print(f"NDock {__version__}")
        return 0
    GLib.set_prgname(__app_id__)
    GLib.set_application_name(__app_id__)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = NDockApplication()
    return int(app.run([a for a in args if a not in ("--replace", "--prefs")]))
