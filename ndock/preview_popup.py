"""Windows 11-style dark-glass hover preview popup for multi-window dock items."""
from __future__ import annotations

from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

try:
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11
except Exception:
    GdkX11 = None  # type: ignore[assignment]

from ndock.items import DockItem

_THUMB_W = 196
_THUMB_H = 122
_THUMB_CACHE: dict[int, GdkPixbuf.Pixbuf] = {}


def prune_thumb_cache(alive_xids: set[int]) -> None:
    """Drop cached thumbnails for closed windows to prevent memory growth."""
    for xid in list(_THUMB_CACHE.keys()):
        if xid not in alive_xids:
            _THUMB_CACHE.pop(xid, None)


def snapshot_window_thumb(win) -> Optional[GdkPixbuf.Pixbuf]:
    """Capture a scaled X11 thumbnail if visible and store it in _THUMB_CACHE."""
    try:
        xid = int(win.get_xid())
    except Exception:
        return None
    try:
        if win.is_minimized():
            return _THUMB_CACHE.get(xid)
        display = Gdk.Display.get_default()
        if display is None:
            return _THUMB_CACHE.get(xid)
        raw = None
        if GdkX11 is not None:
            try:
                display.error_trap_push()
                gw = GdkX11.X11Window.foreign_new_for_display(display, xid)
                if gw is not None:
                    w = gw.get_width()
                    h = gw.get_height()
                    if w > 1 and h > 1:
                        raw = Gdk.pixbuf_get_from_window(gw, 0, 0, w, h)
                display.error_trap_pop_ignored()
            except Exception:
                raw = None
        # Fallback: crop active/visible window geometry from default root window
        # (works reliably for Chrome/Electron/EGL windows where foreign grab fails).
        if raw is None:
            root = Gdk.get_default_root_window()
            if root is not None:
                gx, gy, gw_w, gw_h = win.get_geometry()
                rw = root.get_width()
                rh = root.get_height()
                cx = max(0, int(gx))
                cy = max(0, int(gy))
                cw = min(int(gw_w), rw - cx)
                ch = min(int(gw_h), rh - cy)
                if cw > 10 and ch > 10:
                    try:
                        display.error_trap_push()
                        raw = Gdk.pixbuf_get_from_window(root, cx, cy, cw, ch)
                        display.error_trap_pop_ignored()
                    except Exception:
                        raw = None
        if raw is None:
            return _THUMB_CACHE.get(xid)
        rw_px = raw.get_width()
        rh_px = raw.get_height()
        if rw_px <= 1 or rh_px <= 1:
            return _THUMB_CACHE.get(xid)
        scale = min(_THUMB_W / rw_px, _THUMB_H / rh_px)
        nw = max(1, int(round(rw_px * scale)))
        nh = max(1, int(round(rh_px * scale)))
        pb = raw.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
        if pb is not None:
            _THUMB_CACHE[xid] = pb
        return pb
    except Exception:
        return _THUMB_CACHE.get(xid)


def _capture_window_thumb(win) -> Optional[GdkPixbuf.Pixbuf]:
    return snapshot_window_thumb(win)


class WindowPreviewPopup(Gtk.Window):
    def __init__(
        self,
        on_activate: Callable[[object], None],
        on_close: Callable[[object], None],
        on_hover_change: Callable[[bool], None],
    ) -> None:
        super().__init__(type=Gtk.WindowType.POPUP)
        self._on_activate = on_activate
        self._on_close = on_close
        self._on_hover_change = on_hover_change
        self._hide_timer: int = 0

        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_app_paintable(True)
        self.get_style_context().add_class("ndock-preview-win")

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.connect("enter-notify-event", self._on_enter)
        self.connect("leave-notify-event", self._on_leave)

        self._outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._outer.get_style_context().add_class("ndock-preview-outer")
        self._outer.set_border_width(10)
        self.add(self._outer)

    def _on_enter(self, *_args) -> bool:
        if self._hide_timer:
            GLib.source_remove(self._hide_timer)
            self._hide_timer = 0
        self._on_hover_change(True)
        return False

    def _on_leave(self, _w, ev: Gdk.EventCrossing) -> bool:
        if ev.detail == Gdk.NotifyType.INFERIOR:
            return False
        self._on_hover_change(False)
        return False

    def show_for_item(self, item: DockItem, anchor_x: int, anchor_top_y: int) -> None:
        for ch in self._outer.get_children():
            self._outer.remove(ch)

        windows: List[object] = list(item.windows)
        if not windows:
            self.hide()
            return

        for win in windows[:6]:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.get_style_context().add_class("ndock-preview-card")
            card.set_size_request(_THUMB_W + 12, -1)

            # Header row: icon + title + close button
            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            try:
                wicon = win.get_icon()
                if wicon is not None:
                    wicon = wicon.scale_simple(16, 16, GdkPixbuf.InterpType.BILINEAR)
                    hdr.pack_start(Gtk.Image.new_from_pixbuf(wicon), False, False, 0)
            except Exception:
                pass

            try:
                wtitle = win.get_name() or item.name
            except Exception:
                wtitle = item.name
            lbl = Gtk.Label(label=wtitle, xalign=0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_max_width_chars(20)
            lbl.get_style_context().add_class("ndock-preview-title")
            hdr.pack_start(lbl, True, True, 0)

            close_btn = Gtk.Button(label="×")
            close_btn.get_style_context().add_class("ndock-preview-close")
            close_btn.set_tooltip_text("Close window")
            close_btn.connect("clicked", lambda _b, w=win: (self._on_close(w), self.hide()))
            hdr.pack_end(close_btn, False, False, 0)
            card.pack_start(hdr, False, False, 0)

            # Thumbnail button (click to focus/restore)
            thumb_btn = Gtk.Button()
            thumb_btn.get_style_context().add_class("ndock-preview-thumb-btn")
            thumb_btn.set_size_request(_THUMB_W, _THUMB_H)
            pb = _capture_window_thumb(win)
            if pb is not None:
                thumb_btn.add(Gtk.Image.new_from_pixbuf(pb))
            else:
                fb_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                fb_box.set_valign(Gtk.Align.CENTER)
                fb_box.set_halign(Gtk.Align.CENTER)
                try:
                    wicon_lg = win.get_icon()
                    if wicon_lg is not None:
                        fb_box.pack_start(
                            Gtk.Image.new_from_pixbuf(
                                wicon_lg.scale_simple(42, 42, GdkPixbuf.InterpType.BILINEAR)
                            ),
                            False, False, 0,
                        )
                except Exception:
                    fb_box.pack_start(Gtk.Image.new_from_icon_name("window-symbolic", Gtk.IconSize.DIALOG), False, False, 0)
                st = Gtk.Label(label="Minimized" if getattr(win, "is_minimized", lambda: False)() else wtitle)
                st.set_ellipsize(Pango.EllipsizeMode.END)
                st.set_max_width_chars(18)
                st.get_style_context().add_class("ndock-preview-sub")
                fb_box.pack_start(st, False, False, 0)
                thumb_btn.add(fb_box)

            thumb_btn.connect("clicked", lambda _b, w=win: (self._on_activate(w), self.hide()))
            card.pack_start(thumb_btn, True, True, 0)
            self._outer.pack_start(card, False, False, 0)

        self.resize(1, 1)
        self.show_all()
        pw, ph = self.get_preferred_size()[1].width, self.get_preferred_size()[1].height
        self.resize(pw, ph)
        screen = self.get_screen()
        sw = screen.get_width()
        px = max(8, min(sw - pw - 8, anchor_x - pw // 2))
        py = max(8, anchor_top_y - ph - 10)
        self.move(px, py)
