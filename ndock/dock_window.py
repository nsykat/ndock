"""Phase 2 RGBA frosted dark-glass dock window: magnification, bounce, Genie & auto-hide."""
from __future__ import annotations

import math
import time
from typing import Dict, List, Optional, Tuple

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from ndock import __app_name__
from ndock.geometry import sync_icon_geometries
from ndock.icon_cache import IconCache
from ndock.items import DockItem, load_default_items
from ndock.matcher import match_window_to_item
from ndock.settings import Settings
from ndock.tracker import WindowTracker
from ndock.visibility import compute_should_hide, parabolic_scale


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
        self._pointer_x: Optional[float] = None
        self._hovered: bool = False
        self._item_rects: List[Tuple[int, int, int, int, DockItem]] = []
        self._sync_pending = False

        # Animation state (timer runs only while animating -> 0% CPU when idle)
        self._hide_progress: float = 0.0   # 0.0 = shown, 1.0 = tucked
        self._hide_target: float = 0.0
        self._zoom_progress: float = 0.0   # 0.0 = flat, 1.0 = magnified
        self._zoom_target: float = 0.0
        self._bounce_until: Dict[str, float] = {}
        self._anim_id: int = 0
        self._hide_timer_id: int = 0
        self._win_pos: Tuple[int, int] = (0, 0)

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
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self._area.connect("draw", self._on_draw)
        self._area.connect("motion-notify-event", self._on_motion)
        self._area.connect("enter-notify-event", self._on_enter)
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
    def _max_zoom(self) -> float:
        if not bool(self.settings.get("magnification", True)):
            return 1.0
        return max(1.0, min(1.8, float(self.settings.get("zoom_percent", 145)) / 100.0))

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
    def _zoom_headroom(self) -> int:
        extra = int(round(self._icon_size * (self._max_zoom - 1.0)))
        return max(16, extra + 18)  # extra room for zoom + bounce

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
                self._bounce_until.pop(matched.item_id, None)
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
        self._evaluate_visibility()
        self._area.queue_draw()

    def _pill_width(self) -> int:
        isz = self._icon_size
        sp = self._spacing
        items = self._all_items
        inner_w = 0
        for i, it in enumerate(items):
            if i > 0:
                inner_w += sp
            inner_w += 10 if it.kind == "separator" else isz
        extra_w = int(round(isz * (self._max_zoom - 1.0) * 1.6))
        return max(80, inner_w + self._pad_x * 2 + extra_w)

    def _dock_dimensions(self) -> Tuple[int, int]:
        pill_w = self._pill_width()
        pill_h = self._icon_size + self._pad_y * 2 + 8
        return pill_w + 16, pill_h + self._zoom_headroom + 8

    def _reposition(self) -> None:
        win_w, win_h = self._dock_dimensions()
        self._area.set_size_request(win_w, win_h)
        self.resize(win_w, win_h)
        screen = self.get_screen()
        x = (screen.get_width() - win_w) // 2
        y = screen.get_height() - win_h - 2
        self._win_pos = (max(0, x), max(0, y))
        self.move(self._win_pos[0], self._win_pos[1])
        self._update_input_shape()
        self._area.queue_draw()

    def _pill_rect(self) -> Tuple[int, int, int, int]:
        win_w, win_h = self._dock_dimensions()
        pill_h = self._icon_size + self._pad_y * 2 + 8
        isz = self._icon_size
        sp = self._spacing
        items = self._all_items
        inner_w = sum(10 if it.kind == "separator" else isz for it in items) + max(0, len(items) - 1) * sp
        base_pill_w = max(80, inner_w + self._pad_x * 2)
        px = (win_w - base_pill_w) // 2
        py = win_h - pill_h - 6
        return px, py, base_pill_w, pill_h

    def _update_input_shape(self) -> None:
        gdk_win = self.get_window()
        if gdk_win is None:
            return
        win_w, win_h = self._dock_dimensions()
        px, py, pw, ph = self._pill_rect()
        if self._hide_progress > 0.85:
            # Thin bottom trigger strip so cursor at bottom edge wakes the dock immediately
            reg = cairo.Region(cairo.RectangleInt(px, win_h - 6, pw, 6))
        else:
            slide = int(round(self._hide_progress * (ph + 8)))
            reg = cairo.Region(cairo.RectangleInt(max(0, px - 12), max(0, py + slide - 6), min(win_w, pw + 24), ph + 12))
        try:
            gdk_win.input_shape_combine_region(reg, 0, 0)
        except Exception:
            pass

    def _evaluate_visibility(self) -> None:
        mode = str(self.settings.get("visibility", "smart"))
        px, py, pw, ph = self._pill_rect()
        dock_rect = (self._win_pos[0] + px, self._win_pos[1] + py, pw, ph)
        active = self.tracker.get_active_window()
        act_rect = None
        act_max = False
        act_min = False
        if active is not None:
            try:
                gx, gy, gw, gh = active.get_geometry()
                act_rect = (gx, gy, gw, gh)
                act_max = active.is_maximized()
                act_min = active.is_minimized()
            except Exception:
                act_rect = None

        should_hide = compute_should_hide(mode, self._hovered, dock_rect, act_rect, act_max, act_min)
        target = 1.0 if should_hide else 0.0
        if target != self._hide_target:
            if should_hide and not self._hovered:
                if self._hide_timer_id:
                    GLib.source_remove(self._hide_timer_id)
                delay = max(100, int(self.settings.get("hide_delay_ms", 400)))
                self._hide_timer_id = GLib.timeout_add(delay, self._commit_hide)
            else:
                if self._hide_timer_id:
                    GLib.source_remove(self._hide_timer_id)
                    self._hide_timer_id = 0
                self._hide_target = 0.0
                self._start_anim()

    def _commit_hide(self) -> bool:
        self._hide_timer_id = 0
        if not self._hovered:
            self._hide_target = 1.0
            self._start_anim()
        return False

    def _start_anim(self) -> None:
        if self._anim_id:
            return
        self._anim_id = GLib.timeout_add(16, self._tick_anim)

    def _tick_anim(self) -> bool:
        dirty = False
        now = time.monotonic()

        # Smooth slide easing for auto-hide
        if abs(self._hide_progress - self._hide_target) > 0.01:
            self._hide_progress += (self._hide_target - self._hide_progress) * 0.24
            dirty = True
        else:
            self._hide_progress = self._hide_target

        # Smooth hover zoom easing
        if abs(self._zoom_progress - self._zoom_target) > 0.01:
            self._zoom_progress += (self._zoom_target - self._zoom_progress) * 0.28
            dirty = True
        else:
            self._zoom_progress = self._zoom_target

        # Clean expired launch bounces
        expired = [k for k, t in self._bounce_until.items() if now >= t]
        for k in expired:
            self._bounce_until.pop(k, None)
        if self._bounce_until:
            dirty = True

        self._update_input_shape()
        self._area.queue_draw()

        if not dirty:
            self._anim_id = 0
            return False
        return True

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        isz = self._icon_size
        sp = self._spacing
        items = self._all_items
        px, py, base_pw, ph = self._pill_rect()
        slide = self._hide_progress * (ph + 6)
        now = time.monotonic()

        # Compute per-item parabolic magnification scale
        scales: List[float] = []
        base_x = px + self._pad_x
        radius_px = isz * 2.8
        eff_max = 1.0 + (self._max_zoom - 1.0) * self._zoom_progress
        cur_cx = base_x
        for it in items:
            w = 10 if it.kind == "separator" else isz
            center = cur_cx + w / 2.0
            if it.kind == "separator" or self._pointer_x is None or eff_max <= 1.01:
                scales.append(1.0)
            else:
                scales.append(parabolic_scale(self._pointer_x - center, radius_px, eff_max))
            cur_cx += w + sp

        # Re-center expanded pill horizontally
        total_w = sum(10 if it.kind == "separator" else isz * s for it, s in zip(items, scales)) + max(0, len(items) - 1) * sp
        pill_w = total_w + self._pad_x * 2
        win_w, _win_h = self._dock_dimensions()
        pill_x = (win_w - pill_w) / 2.0
        pill_y = py + slide
        radius = min(19.0, ph * 0.30)

        # Soft drop shadow + frosted dark-glass pill
        _rounded_rect(cr, pill_x, pill_y + 2.5, pill_w, ph, radius)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.32)
        cr.fill()

        _rounded_rect(cr, pill_x, pill_y, pill_w, ph, radius)
        grad = cairo.LinearGradient(0, pill_y, 0, pill_y + ph)
        grad.add_color_stop_rgba(0.0, 0.09, 0.13, 0.24, 0.80)
        grad.add_color_stop_rgba(1.0, 0.04, 0.07, 0.14, 0.88)
        cr.set_source(grad)
        cr.fill_preserve()
        cr.set_source_rgba(0.73, 0.90, 0.99, 0.26)
        cr.set_line_width(1.2)
        cr.stroke()

        # Draw items anchored along bottom baseline of pill
        baseline_y = pill_y + self._pad_y + isz - 1
        cur_x = pill_x + self._pad_x
        self._item_rects.clear()

        for idx, (it, sc) in enumerate(zip(items, scales)):
            if it.kind == "separator":
                sx = cur_x + 4.5
                cr.set_source_rgba(0.73, 0.90, 0.99, 0.25)
                cr.set_line_width(1.0)
                cr.move_to(sx, baseline_y - isz + 6)
                cr.line_to(sx, baseline_y - 6)
                cr.stroke()
                cur_x += 10 + sp
                continue

            draw_sz = int(round(isz * sc))
            bounce_off = 0.0
            if it.item_id in self._bounce_until:
                phase = (self._bounce_until[it.item_id] - now) * 7.5
                bounce_off = abs(math.sin(phase)) * 12.0

            ix = cur_x
            iy = baseline_y - draw_sz - bounce_off

            win_fb = None
            if it.windows:
                try:
                    win_fb = it.windows[0].get_icon()
                except Exception:
                    win_fb = None
            icon_name = "user-trash" if it.kind == "trash" else it.icon
            pb = self.icons.get(icon_name, draw_sz, fallback=win_fb)
            if pb is not None:
                Gdk.cairo_set_source_pixbuf(cr, pb, ix, iy)
                cr.paint()

            if it.is_running:
                dot_y = baseline_y + 5.5
                cx = ix + draw_sz / 2.0
                if len(it.windows) > 1:
                    for ox in (-3.2, 3.2):
                        cr.arc(cx + ox, dot_y, 2.0, 0, 2 * math.pi)
                        cr.set_source_rgba(0.56, 0.85, 1.0, 0.95 if it.active else 0.70)
                        cr.fill()
                else:
                    cr.arc(cx, dot_y, 2.2 if it.active else 1.9, 0, 2 * math.pi)
                    cr.set_source_rgba(0.35, 0.78, 1.0, 1.0) if it.active else cr.set_source_rgba(0.88, 0.93, 0.99, 0.72)
                    cr.fill()

            self._item_rects.append((int(ix), int(iy), draw_sz, draw_sz + 8, it))
            cur_x += draw_sz + sp

        # Sync Compiz macOS Genie targets whenever visible
        if self._hide_progress < 0.25:
            sync_icon_geometries(self._win_pos[0], self._win_pos[1], self._item_rects)

        return True

    def _hit_test(self, x: float, y: float) -> Tuple[int, Optional[DockItem]]:
        for idx, (rx, ry, rw, rh, it) in enumerate(self._item_rects):
            if rx - 4 <= x <= rx + rw + 4 and ry - 6 <= y <= ry + rh + 4:
                return idx, it
        return -1, None

    def _on_enter(self, *_args) -> bool:
        self._hovered = True
        self._zoom_target = 1.0
        self._evaluate_visibility()
        self._start_anim()
        return False

    def _on_motion(self, _w: Gtk.Widget, ev: Gdk.EventMotion) -> bool:
        self._hovered = True
        self._pointer_x = ev.x
        self._zoom_target = 1.0
        idx, _ = self._hit_test(ev.x, ev.y)
        self._hovered_idx = idx
        self._start_anim()
        self._area.queue_draw()
        return False

    def _on_leave(self, *_args) -> bool:
        self._hovered = False
        self._pointer_x = None
        self._hovered_idx = -1
        self._zoom_target = 0.0
        self._evaluate_visibility()
        self._start_anim()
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
                if bool(self.settings.get("bounce_on_launch", True)):
                    self._bounce_until[it.item_id] = time.monotonic() + 2.4
                    self._start_anim()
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

    def _set_visibility(self, mode: str) -> None:
        self.settings.set("visibility", mode)
        self._evaluate_visibility()
        self._start_anim()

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

        # Quick visibility mode submenu
        vis_sub = Gtk.Menu()
        cur_vis = str(self.settings.get("visibility", "smart"))
        for vkey, vlabel in (
            ("smart", "Smart Auto-Hide (Default)"),
            ("always", "Always Show"),
            ("autohide", "Always Hide"),
        ):
            cmi = Gtk.CheckMenuItem(label=vlabel)
            cmi.set_active(cur_vis == vkey)
            cmi.connect("activate", lambda _w, k=vkey: self._set_visibility(k))
            vis_sub.append(cmi)
        vis_root = Gtk.MenuItem(label="Visibility")
        vis_root.set_submenu(vis_sub)
        menu.append(vis_root)

        mag_mi = Gtk.CheckMenuItem(label="Hover Magnification")
        mag_mi.set_active(bool(self.settings.get("magnification", True)))
        mag_mi.connect("toggled", lambda w: (self.settings.set("magnification", w.get_active()), self._area.queue_draw()))
        menu.append(mag_mi)

        menu.append(Gtk.SeparatorMenuItem())
        _add("Refresh Dock", self._sync_windows)
        _add("Quit NDock", lambda: self.get_application().quit())
        menu.attach_to_widget(self, None)
        menu.show_all()
        menu.popup_at_pointer(ev)
