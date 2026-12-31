"""Dark-glass right-click context menus & multi-window switcher for NDock."""
from __future__ import annotations

from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

from ndock.docklets.trash import populate_trash_menu
from ndock.items import DockItem
from ndock.settings import Settings


def build_dock_menu(
    item: Optional[DockItem],
    settings: Settings,
    parent_window: Gtk.Window,
    on_toggle_window: Callable[[object], None],
    on_close_windows: Callable[[List[object]], None],
    on_pin_item: Callable[[DockItem], None],
    on_unpin_item: Callable[[DockItem], None],
    on_set_visibility: Callable[[str], None],
    on_toggle_mag: Callable[[bool], None],
    on_set_size: Callable[[int], None] | None = None,
    on_add_folder: Callable[[], None] | None = None,
    on_open_prefs: Callable[[], None] | None = None,
    on_refresh: Callable[[], None] = lambda: None,
    on_quit: Callable[[], None] = lambda: None,
) -> Gtk.Menu:
    menu = Gtk.Menu()

    def _add(label: str, cb, sensitive: bool = True) -> Gtk.MenuItem:
        mi = Gtk.MenuItem(label=label)
        mi.set_sensitive(sensitive)
        mi.connect("activate", lambda *_: cb())
        menu.append(mi)
        return mi

    if item is not None:
        if item.kind == "trash":
            _add("Open Trash", item.launch)
            menu.append(Gtk.SeparatorMenuItem())
            populate_trash_menu(menu, parent_window)
            menu.append(Gtk.SeparatorMenuItem())
        else:
            _add("Open New Window" if item.is_running else f"Open {item.name}", item.launch)

            # Open Windows switcher (when 2+ windows belong to this item)
            if len(item.windows) > 1:
                win_sub = Gtk.Menu()
                for w in item.windows:
                    try:
                        wtitle = w.get_name() or item.name
                    except Exception:
                        wtitle = item.name
                    if len(wtitle) > 42:
                        wtitle = wtitle[:41] + "…"
                    wmi = Gtk.MenuItem(label=wtitle)
                    wmi.connect("activate", lambda _w, win=w: on_toggle_window(win))
                    win_sub.append(wmi)
                root_w = Gtk.MenuItem(label=f"Windows ({len(item.windows)})")
                root_w.set_submenu(win_sub)
                menu.append(root_w)

            # Desktop Entry Actions (e.g. New Incognito Window, New Window, Preferences)
            if item.actions:
                menu.append(Gtk.SeparatorMenuItem())
                for act_label, act_exec in item.actions:
                    _add(act_label, lambda cmd=act_exec, it=item: it.launch_action(cmd))

            menu.append(Gtk.SeparatorMenuItem())
            if item.kind == "app" and not item.pinned and item.desktop_path:
                _add("Keep in Dock", lambda: on_pin_item(item))
            elif item.pinned and not bool(settings.get("lock_items", False)):
                _add("Remove from Dock", lambda: on_unpin_item(item))

            if item.is_running:
                menu.append(Gtk.SeparatorMenuItem())
                _add(
                    "Close All Windows" if len(item.windows) > 1 else "Close",
                    lambda: on_close_windows(list(item.windows)),
                )
            menu.append(Gtk.SeparatorMenuItem())

    # Dock settings quick submenus
    vis_sub = Gtk.Menu()
    cur_vis = str(settings.get("visibility", "smart"))
    for vkey, vlabel in (
        ("smart", "Smart Auto-Hide (Default)"),
        ("always", "Always Show"),
        ("autohide", "Always Hide"),
    ):
        cmi = Gtk.CheckMenuItem(label=vlabel)
        cmi.set_active(cur_vis == vkey)
        cmi.connect("activate", lambda _w, k=vkey: on_set_visibility(k))
        vis_sub.append(cmi)
    vis_root = Gtk.MenuItem(label="Visibility")
    vis_root.set_submenu(vis_sub)
    menu.append(vis_root)

    mag_mi = Gtk.CheckMenuItem(label="Hover Magnification")
    mag_mi.set_active(bool(settings.get("magnification", True)))
    mag_mi.connect("toggled", lambda w: on_toggle_mag(w.get_active()))
    menu.append(mag_mi)

    if on_set_size is not None:
        sz_sub = Gtk.Menu()
        cur_sz = int(settings.get("icon_size", 48))
        for label, px in (("Small  (36 px)", 36), ("Medium  (48 px)", 48), ("Large  (64 px)", 64), ("XL  (80 px)", 80)):
            cmi = Gtk.CheckMenuItem(label=label)
            cmi.set_active(abs(cur_sz - px) <= 4)
            cmi.connect("activate", lambda _w, s=px: on_set_size(s))
            sz_sub.append(cmi)
        sz_root = Gtk.MenuItem(label="Icon Size")
        sz_root.set_submenu(sz_sub)
        menu.append(sz_root)

    lock_mi = Gtk.CheckMenuItem(label="Lock Dock Items")
    lock_mi.set_active(bool(settings.get("lock_items", False)))
    lock_mi.connect("toggled", lambda w: settings.set("lock_items", w.get_active()))
    menu.append(lock_mi)

    menu.append(Gtk.SeparatorMenuItem())
    if on_add_folder is not None:
        _add("Add Folder to Dock…", on_add_folder)
    if on_open_prefs is not None:
        _add("NDock Settings…", on_open_prefs)
    _add("Refresh Dock", on_refresh)
    _add("Quit NDock", on_quit)
    return menu


def popup_menu_at(widget: Gtk.Widget, menu: Gtk.Menu, ev: Gdk.EventButton) -> None:
    menu.attach_to_widget(widget, None)
    menu.show_all()
    menu.popup_at_pointer(ev)
