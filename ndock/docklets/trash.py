"""Live Trash docklet with clean Restore Files submenu & Empty Trash (zero Vala bugs)."""
from __future__ import annotations

import os
import subprocess
from typing import List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, Gtk


def trash_files_dir() -> str:
    return os.path.expanduser("~/.local/share/Trash/files")


def list_trash_items() -> List[str]:
    tdir = trash_files_dir()
    if not os.path.isdir(tdir):
        return []
    try:
        return sorted(f for f in os.listdir(tdir) if not f.startswith("."))
    except OSError:
        return []


def trash_is_empty() -> bool:
    return len(list_trash_items()) == 0


def trash_icon_name() -> str:
    return "user-trash" if trash_is_empty() else "user-trash-full"


def empty_trash_with_confirm(parent: Gtk.Window) -> None:
    if trash_is_empty():
        return
    dlg = Gtk.MessageDialog(
        transient_for=parent,
        flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        message_type=Gtk.MessageType.WARNING,
        buttons=Gtk.ButtonsType.NONE,
        text="Empty the Trash?",
    )
    dlg.format_secondary_text("All items in the Trash will be permanently erased.")
    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button("Empty Trash", Gtk.ResponseType.OK)
    resp = dlg.run()
    dlg.destroy()
    if resp == Gtk.ResponseType.OK:
        troot = os.path.expanduser("~/.local/share/Trash")
        for sub in ("files", "info"):
            p = os.path.join(troot, sub)
            if not os.path.isdir(p):
                continue
            for fn in os.listdir(p):
                full = os.path.join(p, fn)
                try:
                    import shutil
                    if os.path.isdir(full) and not os.path.islink(full):
                        shutil.rmtree(full, ignore_errors=True)
                    else:
                        os.unlink(full)
                except OSError:
                    pass


def populate_trash_menu(menu: Gtk.Menu, parent: Gtk.Window) -> None:
    """Append clean GTK 3 Restore Files submenu + Empty Trash (never clips header)."""
    items = list_trash_items()
    if items:
        sub = Gtk.Menu()
        for fn in items[:25]:
            mi = Gtk.MenuItem(label=fn)
            mi.connect("activate", lambda _w, name=fn: _restore_item(name))
            sub.append(mi)
        root = Gtk.MenuItem(label=f"Restore Files ({len(items)})")
        root.set_submenu(sub)
        menu.append(root)

    empty_mi = Gtk.MenuItem(label="Empty Trash")
    empty_mi.set_sensitive(len(items) > 0)
    empty_mi.connect("activate", lambda *_: empty_trash_with_confirm(parent))
    menu.append(empty_mi)


def _restore_item(filename: str) -> None:
    try:
        gf = Gio.File.new_for_uri(f"trash:///{filename}")
        info = gf.query_info("trash::orig-path", Gio.FileQueryInfoFlags.NONE, None)
        orig = info.get_attribute_byte_string("trash::orig-path")
        if orig:
            dst = Gio.File.new_for_path(orig)
            gf.move(dst, Gio.FileCopyFlags.NONE, None, None, None)
            return
    except Exception:
        pass
    # Fallback: open Trash in file manager
    for cmd in ("nfile", "xdg-open"):
        try:
            subprocess.Popen([cmd, "trash:///"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except FileNotFoundError:
            continue
