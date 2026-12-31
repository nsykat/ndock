"""Frosted-glass macOS Grid Stack popup for pinned folders in NDock."""
from __future__ import annotations

import os
import subprocess
from typing import List

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, Gtk, Pango

from ndock.icon_cache import IconCache

_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}
_MAX_ITEMS = 12
_COLS = 4
_TILE_ICON = 48


def _open_path(path: str) -> None:
    try:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def _open_in_fm(path: str) -> None:
    for cmd in (["nfile", path], ["xdg-open", path]):
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except Exception:
            continue


def _load_thumb(icons: IconCache, full: str, is_dir: bool) -> GdkPixbuf.Pixbuf | None:
    ext = os.path.splitext(full)[1].lower()
    if not is_dir and ext in _IMG_EXTS:
        try:
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(full, _TILE_ICON, _TILE_ICON, True)
        except Exception:
            pass
    try:
        gf = Gio.File.new_for_path(full)
        info = gf.query_info(Gio.FILE_ATTRIBUTE_STANDARD_ICON, Gio.FileQueryInfoFlags.NONE, None)
        gicon = info.get_icon()
        if gicon is not None:
            theme = Gtk.IconTheme.get_default()
            ti = theme.lookup_by_gicon(gicon, _TILE_ICON, Gtk.IconLookupFlags.FORCE_SIZE)
            if ti is not None:
                return ti.load_icon()
    except Exception:
        pass
    return icons.get("folder" if is_dir else "text-x-generic", _TILE_ICON)


class FolderStackPopup(Gtk.Window):
    """Dark frosted-glass grid popover mimicking macOS Dock folder stacks."""

    def __init__(self, icons: IconCache) -> None:
        super().__init__(type=Gtk.WindowType.POPUP)
        self.icons = icons
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_app_paintable(True)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self.get_style_context().add_class("ndock-stack-win")

        css = Gtk.CssProvider()
        css.load_from_data(
            b"""
            window.ndock-stack-win {
                background-color: rgba(13, 19, 36, 0.92);
                border: 1px solid rgba(186, 230, 253, 0.22);
                border-radius: 16px;
            }
            .ndock-stack-hdr {
                color: #f1f5f9;
                font-weight: 700;
                font-size: 11.5pt;
            }
            .ndock-stack-tile {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 10px;
                padding: 6px;
            }
            .ndock-stack-tile:hover {
                background: rgba(56, 189, 248, 0.18);
                border-color: rgba(56, 189, 248, 0.35);
            }
            .ndock-stack-name {
                color: #e2e8f0;
                font-size: 8.5pt;
            }
            .ndock-stack-open {
                background: rgba(30, 41, 59, 0.90);
                color: #7dd3fc;
                border: 1px solid rgba(125, 211, 252, 0.28);
                border-radius: 9px;
                padding: 5px 12px;
                font-weight: 600;
                font-size: 9pt;
            }
            .ndock-stack-open:hover {
                background: rgba(56, 189, 248, 0.25);
            }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._box.set_border_width(12)
        self.add(self._box)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.FOCUS_CHANGE_MASK)
        self.connect("button-press-event", self._on_press_outside)
        self.connect("key-press-event", self._on_key)
        self._active_path = ""

    def _on_key(self, _w, ev: Gdk.EventKey) -> bool:
        if ev.keyval == Gdk.KEY_Escape:
            self.hide_popup()
            return True
        return False

    def _on_press_outside(self, _w, ev: Gdk.EventButton) -> bool:
        alloc = self.get_allocation()
        if ev.x < 0 or ev.y < 0 or ev.x > alloc.width or ev.y > alloc.height:
            self.hide_popup()
            return True
        return False

    def hide_popup(self) -> None:
        try:
            seat = self.get_display().get_default_seat()
            if seat is not None:
                seat.ungrab()
        except Exception:
            pass
        self.hide()

    def show_for_folder(self, folder_path: str, anchor_x: int, anchor_top_y: int) -> None:
        if self.get_visible() and self._active_path == folder_path:
            self.hide_popup()
            return
        self._active_path = folder_path
        for ch in self._box.get_children():
            self._box.remove(ch)

        title = Gtk.Label(label=os.path.basename(folder_path.rstrip("/")) or folder_path, xalign=0)
        title.get_style_context().add_class("ndock-stack-hdr")
        self._box.pack_start(title, False, False, 0)

        try:
            entries: List[str] = sorted(
                (n for n in os.listdir(folder_path) if not n.startswith(".")),
                key=str.casefold,
            )[:_MAX_ITEMS]
        except OSError:
            entries = []

        if entries:
            grid = Gtk.Grid(column_spacing=8, row_spacing=8)
            for idx, name in enumerate(entries):
                full = os.path.join(folder_path, name)
                is_dir = os.path.isdir(full)
                btn = Gtk.Button()
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.get_style_context().add_class("ndock-stack-tile")
                btn.set_size_request(86, 86)
                tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                pb = _load_thumb(self.icons, full, is_dir)
                if pb is not None:
                    tb.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
                lbl = Gtk.Label(label=name)
                lbl.set_max_width_chars(11)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                lbl.set_justify(Gtk.Justification.CENTER)
                lbl.get_style_context().add_class("ndock-stack-name")
                tb.pack_start(lbl, False, False, 0)
                btn.add(tb)
                btn.connect("clicked", lambda _b, p=full: (self.hide_popup(), _open_path(p)))
                grid.attach(btn, idx % _COLS, idx // _COLS, 1, 1)
            self._box.pack_start(grid, True, True, 0)
        else:
            empty = Gtk.Label(label="Folder is empty")
            empty.get_style_context().add_class("ndock-stack-name")
            empty.set_margin_top(16)
            empty.set_margin_bottom(16)
            self._box.pack_start(empty, False, False, 0)

        open_btn = Gtk.Button(label="Open in nfile")
        open_btn.get_style_context().add_class("ndock-stack-open")
        open_btn.connect("clicked", lambda *_: (self.hide_popup(), _open_in_fm(folder_path)))
        self._box.pack_start(open_btn, False, False, 0)

        self.show_all()
        pw = self.get_preferred_size()[1].width
        ph = self.get_preferred_size()[1].height
        screen = self.get_screen()
        sw = screen.get_width()
        sh = screen.get_height()
        px = max(12, min(sw - pw - 12, anchor_x - pw // 2))
        py = max(12, min(sh - ph - 12, anchor_top_y - ph - 12))
        self.move(px, py)
        try:
            seat = self.get_display().get_default_seat()
            if seat is not None and self.get_window() is not None:
                seat.grab(self.get_window(), Gdk.SeatCapabilities.ALL, True, None, None, None, None)
        except Exception:
            pass
