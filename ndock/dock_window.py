"""Phase 2 RGBA frosted dark-glass dock window: magnification, bounce, Genie & auto-hide."""
from __future__ import annotations

import math
import os
import re
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from ndock import __app_name__
from ndock.docklets.folder_stack import draw_folder_stack, show_folder_stack_menu
from ndock.docklets.stack_popup import FolderStackPopup
from ndock.docklets.trash import trash_icon_name
from ndock.geometry import sync_icon_geometries
from ndock.icon_cache import IconCache
from ndock.items import DockItem, import_plank_items, load_default_items, parse_desktop_file
from ndock.matcher import match_window_to_item
from ndock.menus import build_dock_menu, popup_menu_at
from ndock.prefs_dialog import NDockPrefsDialog
from ndock.preview_popup import WindowPreviewPopup, prune_thumb_cache, snapshot_window_thumb
from ndock.settings import Settings
from ndock.tooltip_popup import DockTooltipPopup
from ndock.tracker import WindowTracker
from ndock.visibility import compute_should_hide, parabolic_scale

_URI_TARGETS = [Gtk.TargetEntry.new("text/uri-list", 0, 1)]
_BADGE_RE = re.compile(r"(?:\((\d{1,3})\)|^\[(\d{1,3})\])")


def _badge_for_item(it: DockItem) -> Optional[str]:
    """Return 'N' unread count, '' for dot urgency, or None."""
    urgent = False
    for w in it.windows:
        try:
            title = w.get_name() or ""
            m = _BADGE_RE.search(title)
            if m:
                n = int(m.group(1) or m.group(2))
                if n > 0:
                    return "99+" if n > 99 else str(n)
            if w.needs_attention() or w.or_transient_needs_attention():
                urgent = True
        except Exception:
            continue
    return "" if urgent else None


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
        # Smooth macOS drag-to-reorder & drag-off-to-remove (poof) state
        self._drag_item: Optional[DockItem] = None
        self._drag_start_x: float = 0.0
        self._drag_start_y: float = 0.0
        self._drag_grab_off: float = 0.0
        self._drag_cur_x: float = 0.0
        self._drag_cur_y: float = 0.0
        self._drag_moved: bool = False
        self._drag_poof_armed: bool = False
        self._slot_offsets: Dict[str, float] = {}  # visual ease offset per item_id
        self._poofs: List[Tuple[float, float, float]] = []  # (x, y, start_monotonic)
        self._minimized_items: List[DockItem] = []
        # Live macOS drag-resize state (drag inner edge of dock pill)
        self._resizing: bool = False
        self._resize_start_y: float = 0.0
        self._resize_start_size: int = 48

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
        screen.connect("size-changed", lambda *_: self._schedule_resize_reposition())
        screen.connect("monitors-changed", lambda *_: self._schedule_resize_reposition())
        self._resize_timer_id: int = 0
        self._preview_timer_id: int = 0
        self._preview_hide_id: int = 0
        self._preview_hovered: bool = False
        self._preview_item: Optional[DockItem] = None
        self._preview = WindowPreviewPopup(
            on_activate=lambda w: self.tracker.toggle_windows([w]),
            on_close=lambda w: self.tracker.close_windows([w]),
            on_hover_change=self._on_preview_hover,
        )
        self._tooltip = DockTooltipPopup()
        self._stack_popup = FolderStackPopup(self.icons)

        self._area = Gtk.DrawingArea()
        self._area.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.SCROLL_MASK
        )
        self._area.connect("draw", self._on_draw)
        self._area.connect("motion-notify-event", self._on_motion)
        self._area.connect("enter-notify-event", self._on_enter)
        self._area.connect("leave-notify-event", self._on_leave)
        self._area.connect("button-press-event", self._on_press)
        self._area.connect("button-release-event", self._on_release)
        self._area.connect("scroll-event", self._on_scroll)
        self._area.drag_dest_set(Gtk.DestDefaults.ALL, _URI_TARGETS, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        self._area.connect("drag-data-received", self._on_drag_data_received)
        self._area.set_has_tooltip(True)
        self._area.connect("query-tooltip", self._on_query_tooltip)
        self.add(self._area)

        self.tracker = WindowTracker(self._schedule_sync)
        self._sync_windows()
        self.connect("realize", lambda *_: self._update_input_shape())
        # Light periodic snapshot of the single active unminimized window
        # so hover preview cards show real screenshots even after minimizing.
        GLib.timeout_add(2500, self._snapshot_active_window)

    def _snapshot_active_window(self) -> bool:
        try:
            active = self.tracker.get_active_window()
            if active is not None and not active.is_minimized():
                snapshot_window_thumb(active)
        except Exception:
            pass
        return True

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
    def _position(self) -> str:
        p = str(self.settings.get("position", "bottom")).lower()
        return p if p in ("bottom", "left", "right") else "bottom"

    @property
    def _is_vertical(self) -> bool:
        return self._position in ("left", "right")

    @property
    def _all_items(self) -> List[DockItem]:
        out: List[DockItem] = list(self.pinned)
        if self.unpinned:
            out.append(DockItem(item_id="__sep__", kind="separator", name="", pinned=False))
            out.extend(self.unpinned)
        if self._minimized_items:
            out.append(DockItem(item_id="__sep_min__", kind="separator", name="", pinned=False))
            out.extend(self._minimized_items)
        return out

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
        # Collect minimized windows for optional macOS right-hand thumbnail mini-section
        min_items: List[DockItem] = []
        if bool(self.settings.get("show_minimized_section", True)):
            for win in self.tracker.get_windows():
                try:
                    if not win.is_minimized():
                        continue
                    xid = int(win.get_xid())
                    title = win.get_name() or "Window"
                except Exception:
                    continue
                mi = DockItem(
                    item_id=f"min:{xid}",
                    kind="minimized",
                    name=title,
                    icon="window-symbolic",
                    pinned=False,
                )
                mi.windows = [win]
                min_items.append(mi)
                if len(min_items) >= 4:
                    break
        self._minimized_items = min_items
        # Keep cached thumbnails pruned & warm for currently visible windows
        alive_xids: set[int] = set()
        for win in self.tracker.get_windows():
            try:
                alive_xids.add(int(win.get_xid()))
            except Exception:
                pass
            if win is active_win:
                snapshot_window_thumb(win)
        prune_thumb_cache(alive_xids)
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
        pill_len = self._pill_width()
        pill_thick = self._icon_size + self._pad_y * 2 + 8
        if self._is_vertical:
            return pill_thick + self._zoom_headroom + 8, pill_len + 16
        return pill_len + 16, pill_thick + self._zoom_headroom + 8

    def _schedule_resize_reposition(self) -> None:
        if self._resize_timer_id:
            GLib.source_remove(self._resize_timer_id)

        def _after_resize() -> bool:
            self._resize_timer_id = 0
            self._hide_target = 0.0
            self._hide_progress = 0.0
            self._reposition()
            self.show_all()
            self._evaluate_visibility()
            self._area.queue_draw()
            return False

        self._resize_timer_id = GLib.timeout_add(120, _after_resize)

    def _screen_bounds(self) -> Tuple[int, int, int, int]:
        display = self.get_display()
        if display is not None:
            try:
                mon = display.get_primary_monitor() or display.get_monitor(0)
                if mon is not None:
                    geo = mon.get_geometry()
                    if geo.width > 0 and geo.height > 0:
                        return geo.x, geo.y, geo.width, geo.height
            except Exception:
                pass
        screen = self.get_screen()
        return 0, 0, screen.get_width(), screen.get_height()

    def _reposition(self) -> None:
        win_w, win_h = self._dock_dimensions()
        self._area.set_size_request(win_w, win_h)
        self.resize(win_w, win_h)
        sx, sy, sw, sh = self._screen_bounds()
        pos = self._position
        if pos == "left":
            x = sx + 2
            y = sy + (sh - win_h) // 2
        elif pos == "right":
            x = sx + sw - win_w - 2
            y = sy + (sh - win_h) // 2
        else:
            x = sx + (sw - win_w) // 2
            y = sy + sh - win_h - 2
        self._win_pos = (max(sx, x), max(sy, y))
        self.move(self._win_pos[0], self._win_pos[1])
        self._update_input_shape()
        self._area.queue_draw()

    def _pill_rect(self) -> Tuple[int, int, int, int]:
        win_w, win_h = self._dock_dimensions()
        pill_thick = self._icon_size + self._pad_y * 2 + 8
        isz = self._icon_size
        sp = self._spacing
        items = self._all_items
        inner_len = sum(10 if it.kind == "separator" else isz for it in items) + max(0, len(items) - 1) * sp
        base_pill_len = max(80, inner_len + self._pad_x * 2)
        pos = self._position
        if pos == "left":
            return 6, (win_h - base_pill_len) // 2, pill_thick, base_pill_len
        if pos == "right":
            return win_w - pill_thick - 6, (win_h - base_pill_len) // 2, pill_thick, base_pill_len
        px = (win_w - base_pill_len) // 2
        py = win_h - pill_thick - 6
        return px, py, base_pill_len, pill_thick

    def _update_input_shape(self) -> None:
        gdk_win = self.get_window()
        if gdk_win is None:
            return
        win_w, win_h = self._dock_dimensions()
        px, py, pw, ph = self._pill_rect()
        pos = self._position
        if self._hide_progress > 0.85:
            if pos == "left":
                reg = cairo.Region(cairo.RectangleInt(0, py, 6, ph))
            elif pos == "right":
                reg = cairo.Region(cairo.RectangleInt(win_w - 6, py, 6, ph))
            else:
                reg = cairo.Region(cairo.RectangleInt(px, win_h - 6, pw, 6))
        else:
            if pos == "left":
                slide = int(round(self._hide_progress * (pw + 8)))
                reg = cairo.Region(cairo.RectangleInt(max(0, px - slide - 6), max(0, py - 12), min(win_w, pw + 12), min(win_h, ph + 24)))
            elif pos == "right":
                slide = int(round(self._hide_progress * (pw + 8)))
                reg = cairo.Region(cairo.RectangleInt(max(0, px + slide - 6), max(0, py - 12), min(win_w, pw + 12), min(win_h, ph + 24)))
            else:
                slide = int(round(self._hide_progress * (ph + 8)))
                reg = cairo.Region(cairo.RectangleInt(max(0, px - 12), max(0, py + slide - 6), min(win_w, pw + 24), ph + 12))
        try:
            gdk_win.input_shape_combine_region(reg, 0, 0)
        except Exception:
            pass

    def _should_hide_now(self) -> bool:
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
                act_max = active.is_maximized() or active.is_fullscreen()
                act_min = active.is_minimized()
            except Exception:
                act_rect = None
        if compute_should_hide(mode, self._hovered, dock_rect, act_rect, act_max, act_min):
            return True
        if mode == "smart" and not self._hovered and active is not None:
            # Handle Wine / app child dialogs or popups while a main window of the
            # same app (or a maximized/fullscreen window) overlaps the dock.
            try:
                act_ws = self.tracker._screen.get_active_workspace() if self.tracker._screen else None
                act_pid = active.get_pid()
                for win in self.tracker.get_normal_windows():
                    if win.is_minimized():
                        continue
                    if act_ws is not None and win.get_workspace() not in (None, act_ws):
                        continue
                    if (win.get_class_instance_name() or "").lower() == "nfile-desktop":
                        continue
                    is_max_or_fs = win.is_maximized() or win.is_fullscreen()
                    same_app = bool(act_pid and win.get_pid() == act_pid)
                    if is_max_or_fs or same_app:
                        gx, gy, gw, gh = win.get_geometry()
                        if is_max_or_fs or compute_should_hide(
                            mode, False, dock_rect, (gx, gy, gw, gh), False, False
                        ):
                            return True
            except Exception:
                pass
        return False

    def _evaluate_visibility(self) -> None:
        should_hide = self._should_hide_now()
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
        if not self._hovered and self._should_hide_now():
            self._hide_target = 1.0
            self._start_anim()
        else:
            self._hide_target = 0.0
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

        # Smooth icon reorder slide easing (macOS glide)
        for key in list(self._slot_offsets.keys()):
            val = self._slot_offsets[key]
            if abs(val) > 0.4:
                self._slot_offsets[key] = val * 0.72
                dirty = True
            else:
                self._slot_offsets.pop(key, None)

        # Clean expired launch bounces
        expired = [k for k, t in self._bounce_until.items() if now >= t]
        for k in expired:
            self._bounce_until.pop(k, None)
        if self._bounce_until:
            dirty = True

        # Clean expired poof bursts (380ms)
        self._poofs = [p for p in self._poofs if (now - p[2]) < 0.38]
        if self._poofs:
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

            is_dragged = self._drag_moved and it is self._drag_item
            ease_off = self._slot_offsets.get(it.item_id, 0.0)
            if is_dragged:
                draw_sz = int(round(isz * 1.12))
                ix = self._drag_cur_x - self._drag_grab_off
                iy = baseline_y - draw_sz - 6.0
                # Soft elevated shadow under dragged icon
                _rounded_rect(cr, ix + 4, baseline_y - 4, draw_sz - 8, 5, 2.5)
                cr.set_source_rgba(0.0, 0.0, 0.0, 0.36)
                cr.fill()
            else:
                ix = cur_x + ease_off
                iy = baseline_y - draw_sz - bounce_off

            if it.kind == "folder" and it.folder_path:
                if not is_dragged:
                    draw_folder_stack(cr, self.icons, it.folder_path, ix, iy, draw_sz)
            elif it.kind == "minimized" and it.windows:
                mwin = it.windows[0]
                mpb = snapshot_window_thumb(mwin)
                cr.save()
                _rounded_rect(cr, ix, iy + 4, draw_sz, draw_sz - 6, 7)
                cr.set_source_rgba(0.08, 0.12, 0.22, 0.92)
                cr.fill_preserve()
                cr.clip()
                if mpb is not None:
                    sc_t = max(draw_sz / max(1, mpb.get_width()), (draw_sz - 6) / max(1, mpb.get_height()))
                    tw = max(1, int(round(mpb.get_width() * sc_t)))
                    th = max(1, int(round(mpb.get_height() * sc_t)))
                    scaled = mpb.scale_simple(tw, th, GdkPixbuf.InterpType.BILINEAR)
                    if scaled is not None:
                        Gdk.cairo_set_source_pixbuf(cr, scaled, ix + (draw_sz - tw) / 2, iy + 4 + (draw_sz - 6 - th) / 2)
                        cr.paint()
                cr.restore()
                _rounded_rect(cr, ix, iy + 4, draw_sz, draw_sz - 6, 7)
                cr.set_source_rgba(0.73, 0.90, 0.99, 0.32)
                cr.set_line_width(1.0)
                cr.stroke()
            else:
                win_fb = None
                if it.windows:
                    try:
                        win_fb = it.windows[0].get_icon()
                    except Exception:
                        win_fb = None
                icon_name = trash_icon_name() if it.kind == "trash" else it.icon
                pb = self.icons.get(icon_name, draw_sz, fallback=win_fb)
                if pb is not None and not is_dragged:
                    Gdk.cairo_set_source_pixbuf(cr, pb, ix, iy)
                    cr.paint()

            # Red macOS notification / unread count badge pill
            if bool(self.settings.get("show_badges", True)) and not is_dragged and it.kind == "app" and it.windows:
                badge = _badge_for_item(it)
                if badge is not None:
                    if badge == "":
                        cr.arc(ix + draw_sz - 5, iy + 6, 5.0, 0, 2 * math.pi)
                        cr.set_source_rgba(0.94, 0.27, 0.27, 0.98)
                        cr.fill_preserve()
                        cr.set_source_rgba(1.0, 1.0, 1.0, 0.85)
                        cr.set_line_width(1.1)
                        cr.stroke()
                    else:
                        bw = max(16, len(badge) * 7 + 8)
                        bh = 16
                        bx = ix + draw_sz - bw + 2
                        by = iy - 1
                        _rounded_rect(cr, bx, by, bw, bh, 8)
                        cr.set_source_rgba(0.94, 0.27, 0.27, 0.98)
                        cr.fill_preserve()
                        cr.set_source_rgba(1.0, 1.0, 1.0, 0.82)
                        cr.set_line_width(1.0)
                        cr.stroke()
                        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                        cr.set_font_size(9.5)
                        ext = cr.text_extents(badge)
                        cr.set_source_rgba(1.0, 1.0, 1.0, 1.0)
                        cr.move_to(bx + (bw - ext.width) / 2.0 - ext.x_bearing, by + (bh - ext.height) / 2.0 - ext.y_bearing)
                        cr.show_text(badge)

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

        # Draw dragged icon last so it glides cleanly on top of neighbors
        drag_draw_info = None
        for idx, (it, sc) in enumerate(zip(items, scales)):
            if it.kind == "separator":
                continue
            if self._drag_moved and it is self._drag_item:
                drag_draw_info = (it, int(round(isz * 1.12)), self._drag_cur_x - self._drag_grab_off, baseline_y - int(round(isz * 1.12)) - 6.0)
                break
        if drag_draw_info is not None:
            dit, dsz, dix, diy = drag_draw_info
            win_fb = None
            if dit.windows:
                try:
                    win_fb = dit.windows[0].get_icon()
                except Exception:
                    win_fb = None
            dpb = self.icons.get("user-trash" if dit.kind == "trash" else dit.icon, dsz, fallback=win_fb)
            if dpb is not None:
                if self._drag_poof_armed:
                    cr.save()
                    cr.paint_with_alpha(0.0)
                    Gdk.cairo_set_source_pixbuf(cr, dpb, dix, diy - 18)
                    cr.paint_with_alpha(0.45)
                    cr.restore()
                else:
                    Gdk.cairo_set_source_pixbuf(cr, dpb, dix, diy)
                    cr.paint()

        # Render active macOS drag-off poof cloud bursts
        for px_f, py_f, t0 in self._poofs:
            prog = min(1.0, (now - t0) / 0.38)
            alpha = 1.0 - prog
            for ring in range(6):
                ang = ring * (2 * math.pi / 6.0) + prog * 0.6
                dist = 6.0 + prog * 28.0
                rx = px_f + math.cos(ang) * dist
                ry = py_f + math.sin(ang) * dist
                cr.arc(rx, ry, max(2.0, (1.0 - prog) * 9.0), 0, 2 * math.pi)
                cr.set_source_rgba(0.90, 0.96, 1.0, alpha * 0.85)
                cr.fill()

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

    def _is_resize_zone(self, x: float, y: float) -> bool:
        px, py, pw, ph = self._pill_rect()
        slide = self._hide_progress * (ph + 6)
        top_y = py + slide
        if px <= x <= px + pw and abs(y - top_y) <= 7:
            return True
        return False

    def _set_cursor(self, name: Optional[str]) -> None:
        gdk_win = self.get_window()
        if gdk_win is None:
            return
        if name is None:
            gdk_win.set_cursor(None)
        else:
            try:
                cur = Gdk.Cursor.new_from_name(self.get_display(), name)
                gdk_win.set_cursor(cur)
            except Exception:
                pass

    def _on_motion(self, _w: Gtk.Widget, ev: Gdk.EventMotion) -> bool:
        self._hovered = True
        self._pointer_x = ev.x
        self._zoom_target = 1.0

        # Live macOS dock resize when dragging top edge of pill
        if self._resizing:
            dy = self._resize_start_y - ev.y_root
            new_sz = max(32, min(96, int(round(self._resize_start_size + dy * 0.7))))
            if new_sz != self._icon_size:
                self.settings.set("icon_size", new_sz, autosave=False)
                self._reposition()
            self._area.queue_draw()
            return True

        if self._is_resize_zone(ev.x, ev.y) and self._drag_item is None:
            self._set_cursor("ns-resize")
        else:
            self._set_cursor(None)

        idx, target_it = self._hit_test(ev.x, ev.y)
        if idx != self._hovered_idx:
            self._hovered_idx = idx
            self._schedule_preview(target_it)
            if (
                target_it is not None
                and target_it.name
                and bool(self.settings.get("show_tooltip", True))
                and self._drag_item is None
                and not self._resizing
            ):
                rx, ry, rw, rh, _ = self._item_rects[idx]
                pos = self._position
                if pos == "left":
                    self._tooltip.show_at(target_it.name, self._win_pos[0] + rx + rw, self._win_pos[1] + ry + rh // 2, "left")
                elif pos == "right":
                    self._tooltip.show_at(target_it.name, self._win_pos[0] + rx, self._win_pos[1] + ry + rh // 2, "right")
                else:
                    self._tooltip.show_at(target_it.name, self._win_pos[0] + rx + rw // 2, self._win_pos[1] + ry, "bottom")
            else:
                self._tooltip.hide()

        # Smooth macOS drag-to-reorder & drag-off poof removal (respects lock_items)
        if self._drag_item is not None and not bool(self.settings.get("lock_items", False)):
            self._drag_cur_x = ev.x
            self._drag_cur_y = ev.y
            can_poof = (
                bool(self.settings.get("poof_remove", True))
                and self._drag_item.pinned
                and self._drag_item.kind != "trash"
            )
            self._drag_poof_armed = can_poof and abs(ev.y - self._drag_start_y) >= 72
            if abs(ev.x - self._drag_start_x) > 6 or self._drag_poof_armed:
                self._drag_moved = True
                self._zoom_target = 0.0  # Keep neighbors steady while gliding
            if self._drag_moved and self._drag_item in self.pinned:
                old_idx = self.pinned.index(self._drag_item)
                step = self._icon_size + self._spacing
                # Midpoint crossing check (prevents jittery back-and-forth swaps)
                new_idx = old_idx
                for rx, _ry, rw, _rh, rit in self._item_rects:
                    if rit is self._drag_item or rit not in self.pinned:
                        continue
                    center = rx + rw / 2.0
                    ridx = self.pinned.index(rit)
                    if ridx < old_idx and ev.x < center:
                        new_idx = min(new_idx, ridx)
                    elif ridx > old_idx and ev.x > center:
                        new_idx = max(new_idx, ridx)
                if new_idx != old_idx:
                    # Seed smooth opposing slide offsets for displaced neighbors
                    shift = step if new_idx < old_idx else -step
                    lo, hi = min(old_idx, new_idx), max(old_idx, new_idx)
                    for k in range(lo, hi + 1):
                        if k != old_idx:
                            nid = self.pinned[k].item_id
                            self._slot_offsets[nid] = self._slot_offsets.get(nid, 0.0) - shift
                    moved_item = self.pinned.pop(old_idx)
                    self.pinned.insert(new_idx, moved_item)
                    self._save_pinned()

        self._start_anim()
        self._area.queue_draw()
        return False

    def _on_preview_hover(self, inside: bool) -> None:
        self._preview_hovered = inside
        if inside:
            if self._preview_hide_id:
                GLib.source_remove(self._preview_hide_id)
                self._preview_hide_id = 0
        else:
            self._schedule_preview_hide()

    def _schedule_preview(self, it: Optional[DockItem]) -> None:
        if self._preview_timer_id:
            GLib.source_remove(self._preview_timer_id)
            self._preview_timer_id = 0
        min_wins = 1 if bool(self.settings.get("show_single_preview", False)) else 2
        if it is None or it.kind == "minimized" or len(it.windows) < min_wins or self._drag_item is not None or self._resizing:
            self._schedule_preview_hide()
            return
        if self._preview_hide_id:
            GLib.source_remove(self._preview_hide_id)
            self._preview_hide_id = 0
        self._preview_item = it

        def _show() -> bool:
            self._preview_timer_id = 0
            if self._preview_item is None or not self._hovered or self._drag_item is not None:
                return False
            want_id = self._preview_item.item_id
            req_wins = 1 if bool(self.settings.get("show_single_preview", False)) else 2
            for rx, ry, rw, _rh, rit in self._item_rects:
                if rit.item_id == want_id and len(rit.windows) >= req_wins:
                    self._preview_item = rit
                    self._tooltip.hide()
                    ax = self._win_pos[0] + rx + rw // 2
                    ay = self._win_pos[1] + ry
                    self._preview.show_for_item(rit, ax, ay)
                    break
            return False

        self._preview_timer_id = GLib.timeout_add(260, _show)

    def _schedule_preview_hide(self) -> None:
        if self._preview_hide_id:
            return

        def _hide() -> bool:
            self._preview_hide_id = 0
            if not self._preview_hovered and (
                self._preview_item is None or self._hovered_idx == -1
            ):
                self._preview.hide()
                self._preview_item = None
            return False

        self._preview_hide_id = GLib.timeout_add(220, _hide)

    def _on_leave(self, *_args) -> bool:
        self._hovered = False
        self._pointer_x = None
        self._hovered_idx = -1
        self._zoom_target = 0.0
        self._tooltip.hide()
        self._schedule_preview_hide()
        self._evaluate_visibility()
        self._start_anim()
        return False

    def _on_query_tooltip(self, _w, x: int, y: int, _kb: bool, tooltip: Gtk.Tooltip) -> bool:
        _, it = self._hit_test(x, y)
        if it is None or not it.name or len(it.windows) > 1:
            return False
        tooltip.set_text(it.name)
        return True

    def _on_press(self, _w: Gtk.Widget, ev: Gdk.EventButton) -> bool:
        if ev.button == 1 and self._is_resize_zone(ev.x, ev.y):
            self._resizing = True
            self._resize_start_y = ev.y_root
            self._resize_start_size = self._icon_size
            self._zoom_target = 0.0
            self._set_cursor("ns-resize")
            return True
        _, it = self._hit_test(ev.x, ev.y)
        if ev.button == 1 and it is not None:
            if it.pinned:
                self._drag_item = it
                self._drag_start_x = ev.x
                self._drag_start_y = ev.y
                self._drag_cur_x = ev.x
                self._drag_cur_y = ev.y
                self._drag_poof_armed = False
                self._drag_grab_off = self._icon_size / 2.0
                for rx, _ry, rw, _rh, rit in self._item_rects:
                    if rit is it:
                        self._drag_grab_off = ev.x - rx
                        break
                self._drag_moved = False
                return True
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

    def _on_release(self, _w: Gtk.Widget, ev: Gdk.EventButton) -> bool:
        if ev.button == 1 and self._resizing:
            self._resizing = False
            self._set_cursor(None)
            self.settings.save()
            self._zoom_target = 1.0
            self._start_anim()
            return True
        if ev.button == 1 and self._drag_item is not None:
            it = self._drag_item
            moved = self._drag_moved
            poofed = self._drag_poof_armed
            self._drag_item = None
            self._drag_moved = False
            self._drag_poof_armed = False
            if poofed and it in self.pinned and it.kind != "trash":
                self._poofs.append((ev.x, max(24.0, ev.y), time.monotonic()))
                self.pinned.remove(it)
                self._save_pinned()
                self._sync_windows()
                self._zoom_target = 1.0
                self._start_anim()
                return True
            if moved:
                # Ease dropped icon cleanly into its resting slot
                for rx, _ry, _rw, _rh, rit in self._item_rects:
                    if rit is it:
                        cur_draw_x = self._drag_cur_x - self._drag_grab_off
                        self._slot_offsets[it.item_id] = cur_draw_x - rx
                        break
                self._zoom_target = 1.0
                self._start_anim()
            elif it.kind == "folder" and it.folder_path:
                if str(self.settings.get("folder_popup_style", "grid")) == "grid":
                    ax = self._win_pos[0] + int(ev.x)
                    ay = self._win_pos[1] + self._pill_rect()[1]
                    for rx, ry, rw, _rh, rit in self._item_rects:
                        if rit is it:
                            ax = self._win_pos[0] + rx + rw // 2
                            ay = self._win_pos[1] + ry
                            break
                    self._tooltip.hide()
                    self._stack_popup.show_for_folder(it.folder_path, ax, ay)
                else:
                    show_folder_stack_menu(self, it.folder_path, ev)
            else:
                if it.is_running:
                    self.tracker.toggle_windows(it.windows)
                else:
                    if bool(self.settings.get("bounce_on_launch", True)):
                        self._bounce_until[it.item_id] = time.monotonic() + 2.4
                        self._start_anim()
                    it.launch()
            return True
        return False

    def _on_scroll(self, _w: Gtk.Widget, ev: Gdk.EventScroll) -> bool:
        _, it = self._hit_test(ev.x, ev.y)
        if it is not None and len(it.windows) > 1:
            self.tracker.toggle_windows(it.windows)
            return True
        return False

    def pin_path(self, path: str) -> bool:
        """Pin a folder or .desktop file live (used by `ndock --pin <path>`)."""
        changed = False
        insert_pos = max(0, len(self.pinned) - 1) if self.pinned and self.pinned[-1].kind == "trash" else len(self.pinned)
        if path.endswith(".desktop") and os.path.isfile(path):
            it = parse_desktop_file(path, pinned=True)
            if it is not None and all(x.item_id != it.item_id for x in self.pinned):
                self.pinned.insert(insert_pos, it)
                changed = True
        elif os.path.isdir(path):
            item_id = f"folder:{path}"
            if all(x.item_id != item_id for x in self.pinned):
                self.pinned.insert(insert_pos, DockItem(
                    item_id=item_id,
                    kind="folder",
                    name=os.path.basename(path.rstrip("/")) or path,
                    icon="folder",
                    folder_path=path,
                    pinned=True,
                ))
                changed = True
        if changed:
            self._save_pinned()
            self._sync_windows()
        return changed

    def _on_drag_data_received(self, _w, ctx, x: int, y: int, sel, _info, etime: int) -> None:
        uris = sel.get_uris() or []
        paths = [unquote(urlparse(u).path) for u in uris if u.startswith("file://")]
        if not paths:
            Gtk.drag_finish(ctx, False, False, etime)
            return
        _, target = self._hit_test(x, y)
        if target is not None and target.kind == "trash":
            target.launch_with_files(paths)
            Gtk.drag_finish(ctx, True, False, etime)
            return
        if target is not None and target.kind == "app" and not any(p.endswith(".desktop") for p in paths):
            target.launch_with_files(paths)
            Gtk.drag_finish(ctx, True, False, etime)
            return
        changed = False
        for p in paths:
            if self.pin_path(p):
                changed = True
        Gtk.drag_finish(ctx, changed, False, etime)

    def _add_folder_dialog(self) -> None:
        dlg = Gtk.FileChooserDialog(
            title="Add Folder to NDock",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Add to Dock", Gtk.ResponseType.OK)
        dlg.set_current_folder(os.path.expanduser("~"))
        resp = dlg.run()
        chosen = dlg.get_filename()
        dlg.destroy()
        if resp == Gtk.ResponseType.OK and chosen and os.path.isdir(chosen):
            item_id = f"folder:{chosen}"
            if all(x.item_id != item_id for x in self.pinned):
                insert_pos = max(0, len(self.pinned) - 1) if self.pinned and self.pinned[-1].kind == "trash" else len(self.pinned)
                self.pinned.insert(insert_pos, DockItem(
                    item_id=item_id,
                    kind="folder",
                    name=os.path.basename(chosen.rstrip("/")) or chosen,
                    icon="folder",
                    folder_path=chosen,
                    pinned=True,
                ))
                self._save_pinned()
                self._sync_windows()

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

    def open_prefs(self) -> None:
        def _apply() -> None:
            self._reposition()
            self._evaluate_visibility()
            self._sync_windows()
            self._area.queue_draw()

        def _imp() -> None:
            imported = import_plank_items()
            if imported:
                self.pinned = imported
                self._save_pinned()
                self._sync_windows()

        NDockPrefsDialog(self, self.settings, _apply, on_import_plank=_imp)

    def _show_menu(self, it: Optional[DockItem], ev: Gdk.EventButton) -> None:
        menu = build_dock_menu(
            item=it,
            settings=self.settings,
            parent_window=self,
            on_toggle_window=lambda w: self.tracker.toggle_windows([w]),
            on_close_windows=lambda ws: self.tracker.close_windows(ws),
            on_pin_item=lambda x: (setattr(x, "pinned", True), self.pinned.append(x), self._save_pinned(), self._sync_windows()),
            on_unpin_item=lambda x: (self.pinned.remove(x), self._save_pinned(), self._sync_windows()),
            on_set_visibility=self._set_visibility,
            on_toggle_mag=lambda val: (self.settings.set("magnification", val), self._area.queue_draw()),
            on_set_size=lambda sz: (self.settings.set("icon_size", sz), self._reposition()),
            on_add_folder=self._add_folder_dialog,
            on_open_prefs=self.open_prefs,
            on_refresh=self._sync_windows,
            on_quit=lambda: self.get_application().quit(),
        )
        popup_menu_at(self, menu, ev)
