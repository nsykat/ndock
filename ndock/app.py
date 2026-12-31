"""Single-instance GTK 3 application for NDock (Phase 1 Core Dock MVP)."""
from __future__ import annotations

import os
import signal
import sys
from typing import List

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from ndock import __app_id__, __version__
from ndock.dock_window import DockWindow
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


class NDockApplication(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=__app_id__,
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.settings = Settings()
        self._win: DockWindow | None = None
        self._open_prefs_on_start = False

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        _load_css(self.settings)

    def do_activate(self) -> None:
        if self._win is None:
            self._win = DockWindow(self, self.settings)
            self._win.show_all()
        else:
            self._win.present()
        if self._open_prefs_on_start:
            self._open_prefs_on_start = False
            self._win.open_prefs()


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
    app._open_prefs_on_start = "--prefs" in args
    return int(app.run([a for a in args if a not in ("--replace", "--prefs")]))
