"""Frosted dark-glass 2x2 Folder Stack renderer with real thumbnails & MIME icons."""
from __future__ import annotations

import math
import os
import subprocess
from typing import Dict, List, Optional, Tuple

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, Gtk

from ndock.icon_cache import IconCache

_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_ENTRY_ICON_CACHE: Dict[Tuple[str, int], GdkPixbuf.Pixbuf] = {}


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def list_folder_entries(path: str, limit: int = 24) -> List[str]:
    if not path or not os.path.isdir(path):
        return []
    try:
        names = [f for f in os.listdir(path) if not f.startswith(".")]
        names.sort(key=lambda n: (not os.path.isdir(os.path.join(path, n)), n.casefold()))
        return names[:limit]
    except OSError:
        return []


def _get_entry_pixbuf(icons: IconCache, full: str, size: int) -> Optional[GdkPixbuf.Pixbuf]:
    key = (full, max(24, size))
    if key in _ENTRY_ICON_CACHE:
        return _ENTRY_ICON_CACHE[key]

    pb: Optional[GdkPixbuf.Pixbuf] = None
    if os.path.isdir(full):
        pb = icons.get("folder", 48)
    elif full.lower().endswith(_IMG_EXTS) and os.path.isfile(full):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(full, 48, 48, True)
        except Exception:
            pb = None

    if pb is None:
        # Query real MIME icon at 48px so WhiteSur serves full-color glossy icons
        try:
            gf = Gio.File.new_for_path(full)
            info = gf.query_info(Gio.FILE_ATTRIBUTE_STANDARD_ICON, Gio.FileQueryInfoFlags.NONE, None)
            gicon = info.get_icon()
            theme = Gtk.IconTheme.get_default()
            if gicon is not None and theme is not None:
                ii = theme.lookup_by_gicon(gicon, 48, Gtk.IconLookupFlags.FORCE_SIZE)
                if ii is not None:
                    pb = ii.load_icon()
        except Exception:
            pb = None

    if pb is None:
        pb = icons.get("folder" if os.path.isdir(full) else "application-x-generic", 48)

    if pb is not None:
        if len(_ENTRY_ICON_CACHE) > 256:
            _ENTRY_ICON_CACHE.clear()
        _ENTRY_ICON_CACHE[key] = pb
    return pb


def draw_folder_stack(
    cr: cairo.Context,
    icons: IconCache,
    folder_path: str,
    x: float,
    y: float,
    size: int,
) -> None:
    """Render empty folders as full-color macOS folder icon; non-empty as frosted 2x2 stack."""
    entries = list_folder_entries(folder_path, limit=4)
    if not entries:
        pb = icons.get("folder", size)
        if pb is not None:
            Gdk.cairo_set_source_pixbuf(cr, pb, x, y)
            cr.paint()
        return

    # Frosted dark-glass squircle tile
    r = max(6.0, size * 0.22)
    _rounded_rect(cr, x + 1, y + 1, size - 2, size - 2, r)
    grad = cairo.LinearGradient(0, y, 0, y + size)
    grad.add_color_stop_rgba(0.0, 0.14, 0.20, 0.34, 0.86)
    grad.add_color_stop_rgba(1.0, 0.06, 0.10, 0.18, 0.90)
    cr.set_source(grad)
    cr.fill_preserve()
    cr.set_source_rgba(0.73, 0.90, 0.99, 0.34)
    cr.set_line_width(1.1)
    cr.stroke()

    pad = max(4.0, size * 0.12)
    gap = max(2.0, size * 0.06)
    cell = max(10.0, (size - pad * 2 - gap) / 2.0)
    positions = [
        (x + pad, y + pad),
        (x + pad + cell + gap, y + pad),
        (x + pad, y + pad + cell + gap),
        (x + pad + cell + gap, y + pad + cell + gap),
    ]
    for name, (cx, cy) in zip(entries, positions):
        full = os.path.join(folder_path, name)
        pb = _get_entry_pixbuf(icons, full, int(cell))
        if pb is not None:
            pw, ph = pb.get_width(), pb.get_height()
            if pw > 0 and ph > 0:
                sc = min(cell / pw, cell / ph)
                dw, dh = pw * sc, ph * sc
                ox = cx + (cell - dw) / 2.0
                oy = cy + (cell - dh) / 2.0
                cr.save()
                cr.translate(ox, oy)
                cr.scale(sc, sc)
                Gdk.cairo_set_source_pixbuf(cr, pb, 0, 0)
                cr.paint()
                cr.restore()


def show_folder_stack_menu(widget: Gtk.Widget, folder_path: str, ev: Gdk.EventButton) -> None:
    """Open a clean dark-glass list menu of folder contents on click."""
    menu = Gtk.Menu()
    entries = list_folder_entries(folder_path, limit=20)
    if entries:
        for name in entries:
            full = os.path.join(folder_path, name)
            mi = Gtk.MenuItem(label=name)
            mi.connect("activate", lambda _w, p=full: _open_path(p))
            menu.append(mi)
        menu.append(Gtk.SeparatorMenuItem())
    open_mi = Gtk.MenuItem(label="Open Folder in File Manager")
    open_mi.connect("activate", lambda *_: _open_path(folder_path))
    menu.append(open_mi)
    menu.attach_to_widget(widget, None)
    menu.show_all()
    menu.popup_at_pointer(ev)


def _open_path(path: str) -> None:
    try:
        Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
    except Exception:
        for cmd in ("nfile", "xdg-open"):
            try:
                subprocess.Popen([cmd, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except FileNotFoundError:
                continue
