"""Phase 1 RGBA frosted dark-glass dock window with libwnck-3 tracking."""
from __future__ import annotations

import math
from typing import List, Optional, Tuple

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from ndock import __app_name__
from ndock.icon_cache import IconCache
from ndock.items import DockItem, load_default_items
from ndock.matcher import match_window_to_item
from ndock.settings import Settings
from ndock.tracker import WindowTracker


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class DockWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, settings: Settings) -> None:
        super().__init__(application=app, title=__app_name__)
        self.settings = settings
        self.icons = IconCache()
        self.pinned: List[DockItem] = load_default_items(list(settings.get("items", [])))
        self.unpinned: List[DockItem] = []
        self._hovered_idx: int = -1
        self._item_rects: List[Tuple[int, int, int, int, DockItem]] = []
        self._sync_pending = False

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
        screen.connect("size-changed", lambda *_: self._reposition())
        screen.connect("monitors-changed", lambda *_: self._reposition())

        self._area = Gtk.DrawingArea()
        self._area.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self._area.connect("draw", self._on_draw)
        self._area.connect("motion-notify-event", self._on_motion)
        self._area.connect("leave-notify-event", self._on_leave)
        self._area.connect("button-press-event", self._on_press)
        self._area.set_has_tooltip(True)
        self._area.connect("query-tooltip", self._on_query_tooltip)
        self.add(self._area)

        self.tracker = WindowTracker(self._schedule_sync)
        self._sync_windows()
        self.connect("realize", lambda *_: self._update_input_shape())

    @property
    def _icon_size(self) -> int:
        return max(32, min(96, int(self.settings.get("icon_size", 48))))

    @property
    def _spacing(self) -> int:
        return 10

    @property
    def _pad_x(self) -> int:
        return 14

    @property
    def _pad_y(self) -> int:
        return 9

    @property
    def _all_items(self) -> List[DockItem]:
        if not self.unpinned:
            return list(self.pinned)
        sep = DockItem(item_id="__sep__", kind="separator", name="", pinned=False)
        return [*self.pinned, sep, *self.unpinned]

    def _schedule_sync(self) -> None:
        if self._sync_pending:
            return
        self._sync_pending = True

        def _run() -> bool:
            self._sync_pending = False
            self._sync_windows()
            return False

        GLib.idle_add(_run)

    def _sync_windows(self) -> None:
        for it in self.pinned:
            it.windows.clear()
            it.active = False

        unpinned_map: dict[str, DockItem] = {}
        active_win = self.tracker.get_active_window()
        show_unpinned = bool(self.settings.get("show_unpinned", True))

        for win in self.tracker.get_windows():
            rn, rc, title = self.tracker.window_info(win)
            matched = match_window_to_item(self.pinned, rn, rc, title)
            if matched is not None:
                matched.windows.append(win)
                if win is active_win:
                    matched.active = True
            elif show_unpinned:
                key = (rc or rn or f"xid:{win.get_xid()}").lower()
                if key not in unpinned_map:
                    unpinned_map[key] = DockItem(
                        item_id=f"win:{key}",
                        kind="app",
                        name=rc or rn or title or "Window",
                        icon=(rn or rc or "application-x-executable").lower(),
                        startup_wm_class=rc or rn,
                        pinned=False,
                    )
                unpinned_map[key].windows.append(win)
                if win is active_win:
                    unpinned_map[key].active = True

        self.unpinned = list(unpinned_map.values())
        self._reposition()
        self._area.queue_draw()

    def _dock_dimensions(self) -> Tuple[int, int]:
        isz = self._icon_size
        sp = self._spacing
        items = self._all_items
        inner_w = 0
        for i, it in enumerate(items):
            if i > 0:
                inner_w += sp
            inner_w += 10 if it.kind == "separator" else isz
        pill_w = max(80, inner_w + self._pad_x * 2)
        pill_h = isz + self._pad_y * 2 + 8  # +8 for running indicator dots
        return pill_w + 16, pill_h + 14  # outer margin for subtle shadow

    def _reposition(self) -> None:
        win_w, win_h = self._dock_dimensions()
        self._area.set_size_request(win_w, win_h)
        self.resize(win_w, win_h)
        screen = self.get_screen()
        x = (screen.get_width() - win_w) // 2
        y = screen.get_height() - win_h - 4
        self.move(max(0, x), max(0, y))
        self._update_input_shape()

    def _update_input_shape(self) -> None:
        gdk_win = self.get_window()
        if gdk_win is None:
            return
        win_w, win_h = self._dock_dimensions()
        pill_x, pill_y = 8, 6
        pill_w, pill_h = win_w - 16, win_h - 14
        reg = cairo.Region(cairo.RectangleInt(pill_x, pill_y, pill_w, pill_h))
        try:
            gdk_win.input_shape_combine_region(reg, 0, 0)
        except Exception:
            pass

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        win_w, win_h = self._dock_dimensions()
        pill_x, pill_y = 8.0, 6.0
        pill_w, pill_h = win_w - 16.0, win_h - 14.0
        radius = min(19.0, pill_h * 0.30)

        # Soft drop shadow
        _rounded_rect(cr, pill_x, pill_y + 2.5, pill_w, pill_h, radius)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.32)
        cr.fill()

        # Frosted dark-glass dock pill (NOS Sonoma style)
        _rounded_rect(cr, pill_x, pill_y, pill_w, pill_h, radius)
        grad = cairo.LinearGradient(0, pill_y, 0, pill_y + pill_h)
        grad.add_color_stop_rgba(0.0, 0.09, 0.13, 0.24, 0.80)
        grad.add_color_stop_rgba(1.0, 0.04, 0.07, 0.14, 0.88)
        cr.set_source(grad)
        cr.fill_preserve()
        cr.set_source_rgba(0.73, 0.90, 0.99, 0.26)
        cr.set_line_width(1.2)
        cr.stroke()

        # Draw icons + running dots
        isz = self._icon_size
        sp = self._spacing
        cur_x = pill_x + self._pad_x
        icon_y = pill_y + self._pad_y - 1
        self._item_rects.clear()

        for idx, it in enumerate(self._all_items):
            if it.kind == "separator":
                sx = cur_x + 4.5
                cr.set_source_rgba(0.73, 0.90, 0.99, 0.25)
                cr.set_line_width(1.0)
                cr.move_to(sx, icon_y + 6)
                cr.line_to(sx, icon_y + isz - 6)
                cr.stroke()
                cur_x += 10 + sp
                continue

            if idx == self._hovered_idx:
                _rounded_rect(cr, cur_x - 3, icon_y - 3, isz + 6, isz + 6, 12)
                cr.set_source_rgba(0.22, 0.74, 0.97, 0.16)
                cr.fill()

            win_fb = None
            if it.windows:
                try:
                    win_fb = it.windows[0].get_icon()
                except Exception:
                    win_fb = None
            icon_name = "user-trash" if it.kind == "trash" else it.icon
            pb = self.icons.get(icon_name, isz, fallback=win_fb)
            if pb is not None:
                Gdk.cairo_set_source_pixbuf(cr, pb, cur_x, icon_y)
                cr.paint()

            # Running indicator dots (brighter for active window, 2 dots for 2+ windows)
            if it.is_running:
                dot_y = icon_y + isz + 5.5
                cx = cur_x + isz / 2.0
                if len(it.windows) > 1:
                    for ox in (-3.2, 3.2):
                        cr.arc(cx + ox, dot_y, 2.0, 0, 2 * math.pi)
                        cr.set_source_rgba(0.56, 0.85, 1.0, 0.95 if it.active else 0.70)
                        cr.fill()
                else:
                    cr.arc(cx, dot_y, 2.2 if it.active else 1.9, 0, 2 * math.pi)
                    cr.set_source_rgba(0.35, 0.78, 1.0, 1.0) if it.active else cr.set_source_rgba(0.88, 0.93, 0.99, 0.72)
                    cr.fill()

            self._item_rects.append((int(cur_x), int(icon_y), int(isz), int(isz + 8), it))
            cur_x += isz + sp

        return True

    def _hit_test(self, x: float, y: float) -> Tuple[int, Optional[DockItem]]:
        for idx, (rx, ry, rw, rh, it) in enumerate(self._item_rects):
            if rx - 4 <= x <= rx + rw + 4 and ry - 4 <= y <= ry + rh + 4:
                return idx, it
        return -1, None

    def _on_motion(self, _w: Gtk.Widget, ev: Gdk.EventMotion) -> bool:
        idx, _ = self._hit_test(ev.x, ev.y)
        if idx != self._hovered_idx:
            self._hovered_idx = idx
            self._area.queue_draw()
        return False

    def _on_leave(self, *_args) -> bool:
        if self._hovered_idx != -1:
            self._hovered_idx = -1
            self._area.queue_draw()
        return False

    def _on_query_tooltip(self, _w, x: int, y: int, _kb: bool, tooltip: Gtk.Tooltip) -> bool:
        _, it = self._hit_test(x, y)
        if it is None or not it.name:
            return False
        tooltip.set_text(it.name)
        return True

    def _on_press(self, _w: Gtk.Widget, ev: Gdk.EventButton) -> bool:
        _, it = self._hit_test(ev.x, ev.y)
        if ev.button == 1 and it is not None:
            if it.is_running:
                self.tracker.toggle_windows(it.windows)
            else:
                it.launch()
            return True
        if ev.button == 3:
            self._show_menu(it, ev)
            return True
        return False

    def _save_pinned(self) -> None:
        specs: List[dict] = []
        for it in self.pinned:
            if it.kind == "trash":
                specs.append({"kind": "trash"})
            elif it.kind == "folder" and it.folder_path:
                specs.append({"kind": "folder", "path": it.folder_path, "name": it.name})
            elif it.kind == "app" and it.desktop_path:
                specs.append({"kind": "app", "desktop": it.desktop_path})
        self.settings.set("items", specs)

    def _show_menu(self, it: Optional[DockItem], ev: Gdk.EventButton) -> None:
        menu = Gtk.Menu()

        def _add(label: str, cb) -> None:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda *_: cb())
            menu.append(mi)

        if it is not None:
            _add("Open New Window" if it.is_running else "Open", it.launch)
            if it.kind == "app" and not it.pinned and it.desktop_path:
                _add("Keep in Dock", lambda: (setattr(it, "pinned", True), self.pinned.append(it), self._save_pinned(), self._sync_windows()))
            elif it.pinned:
                _add("Remove from Dock", lambda: (self.pinned.remove(it), self._save_pinned(), self._sync_windows()))
            if it.is_running:
                menu.append(Gtk.SeparatorMenuItem())
                _add("Close All" if len(it.windows) > 1 else "Close", lambda: self.tracker.close_windows(list(it.windows)))
            menu.append(Gtk.SeparatorMenuItem())

        _add("Refresh Dock", self._sync_windows)
        _add("Quit NDock", lambda: self.get_application().quit())
        menu.attach_to_widget(self, None)
        menu.show_all()
        menu.popup_at_pointer(ev)
