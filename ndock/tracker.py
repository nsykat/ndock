"""Live X11 window tracker using libwnck-3 directly (zero bamfdaemon)."""
from __future__ import annotations

from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, Gtk, Wnck


_IGNORED_TYPES = {
    Wnck.WindowType.DESKTOP,
    Wnck.WindowType.DOCK,
    Wnck.WindowType.SPLASHSCREEN,
    Wnck.WindowType.TOOLBAR,
    Wnck.WindowType.MENU,
    Wnck.WindowType.UTILITY,
}


class WindowTracker:
    def __init__(self, on_change: Callable[[], None]) -> None:
        self._on_change = on_change
        self._screen: Optional[Wnck.Screen] = Wnck.Screen.get_default()
        self._conn_ids: List[int] = []
        if self._screen is not None:
            self._screen.force_update()
            for sig in ("window-opened", "window-closed", "active-window-changed"):
                self._conn_ids.append(self._screen.connect(sig, self._handle_event))
            for win in self._screen.get_windows():
                self._watch_window(win)

    def _watch_window(self, win: Wnck.Window) -> None:
        for sig in ("state-changed", "name-changed", "icon-changed", "class-changed", "geometry-changed"):
            try:
                win.connect(sig, lambda *_: self._on_change())
            except Exception:
                pass

    def _handle_event(self, _screen: Wnck.Screen, *args) -> None:
        if args and isinstance(args[0], Wnck.Window):
            self._watch_window(args[0])
        self._on_change()

    def get_windows(self) -> List[Wnck.Window]:
        if self._screen is None:
            return []
        out: List[Wnck.Window] = []
        for win in self._screen.get_windows():
            if win.get_window_type() in _IGNORED_TYPES:
                continue
            if win.is_skip_tasklist():
                continue
            out.append(win)
        return out

    def get_active_window(self) -> Optional[Wnck.Window]:
        if self._screen is None:
            return None
        win = self._screen.get_active_window()
        if win is None:
            return None
        try:
            if win.get_window_type() in _IGNORED_TYPES or win.is_skip_tasklist():
                return None
            rn = (win.get_class_instance_name() or "").lower()
            if rn == "nfile-desktop":
                return None
        except Exception:
            return None
        return win

    @staticmethod
    def window_info(win: Wnck.Window) -> tuple[str, str, str]:
        try:
            res_name = win.get_class_instance_name() or ""
        except Exception:
            res_name = ""
        try:
            res_class = win.get_class_group_name() or ""
        except Exception:
            res_class = ""
        try:
            title = win.get_name() or ""
        except Exception:
            title = ""
        return res_name, res_class, title

    def toggle_windows(self, windows: List[Wnck.Window]) -> None:
        if not windows:
            return
        ts = Gtk.get_current_event_time() or Gdk.CURRENT_TIME
        active = self.get_active_window()
        if len(windows) == 1:
            w = windows[0]
            if w.is_minimized():
                w.unminimize(ts)
                w.activate(ts)
            elif active is w:
                w.minimize()
            else:
                w.activate(ts)
            return

        # Multiple windows: restore any minimized, or focus next window in stack
        for w in windows:
            if w.is_minimized():
                w.unminimize(ts)
                w.activate(ts)
                return
        if active in windows:
            nxt = windows[(windows.index(active) + 1) % len(windows)]
            nxt.activate(ts)
        else:
            windows[0].activate(ts)

    @staticmethod
    def close_windows(windows: List[Wnck.Window]) -> None:
        ts = Gtk.get_current_event_time() or Gdk.CURRENT_TIME
        for w in windows:
            try:
                w.close(ts)
            except Exception:
                pass
