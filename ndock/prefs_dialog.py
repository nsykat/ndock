"""Live dark-glass NDock Settings / Preferences dialog (controls every option)."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from ndock.settings import Settings


class NDockPrefsDialog(Gtk.Dialog):
    def __init__(
        self,
        parent: Gtk.Window | None,
        settings: Settings,
        on_apply: Callable[[], None],
        on_import_plank: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(
            title="NDock Settings",
            transient_for=parent,
            flags=Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self.settings = settings
        self._on_apply = on_apply
        self.set_default_size(480, 420)
        self.set_border_width(12)
        self.get_style_context().add_class("ndock-root")

        nb = Gtk.Notebook()
        nb.append_page(self._build_appearance(), Gtk.Label(label="Appearance"))
        nb.append_page(self._build_behavior(on_import_plank), Gtk.Label(label="Behavior"))
        self.get_content_area().pack_start(nb, True, True, 0)

        close_btn = self.add_button("Done", Gtk.ResponseType.CLOSE)
        close_btn.connect("clicked", lambda *_: self.destroy())
        self.show_all()

    def _build_appearance(self) -> Gtk.Widget:
        grid = Gtk.Grid(column_spacing=14, row_spacing=12)
        grid.set_border_width(14)

        grid.attach(Gtk.Label(label="Theme (restart to apply):", xalign=0), 0, 0, 1, 1)
        theme_cb = Gtk.ComboBoxText()
        theme_cb.append("nos-dark", "NOS Dark Frosted Glass")
        theme_cb.append("system", "Follow System GTK Theme")
        theme_cb.set_active_id(str(self.settings.get("theme", "nos-dark")))
        theme_cb.connect("changed", lambda w: self.settings.set("theme", w.get_active_id() or "nos-dark"))
        grid.attach(theme_cb, 1, 0, 1, 1)

        grid.attach(Gtk.Label(label="Icon Size (px):", xalign=0), 0, 1, 1, 1)
        sz_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 32, 96, 2)
        sz_scale.set_value(int(self.settings.get("icon_size", 48)))
        sz_scale.set_hexpand(True)
        sz_scale.connect("value-changed", lambda w: (self.settings.set("icon_size", int(w.get_value())), self._on_apply()))
        grid.attach(sz_scale, 1, 1, 1, 1)

        mag_chk = Gtk.CheckButton(label="Enable Hover Magnification")
        mag_chk.set_active(bool(self.settings.get("magnification", True)))
        mag_chk.connect("toggled", lambda w: (self.settings.set("magnification", w.get_active()), self._on_apply()))
        grid.attach(mag_chk, 0, 2, 2, 1)

        grid.attach(Gtk.Label(label="Magnification Zoom (%):", xalign=0), 0, 3, 1, 1)
        zoom_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 100, 180, 5)
        zoom_scale.set_value(int(self.settings.get("zoom_percent", 145)))
        zoom_scale.set_hexpand(True)
        zoom_scale.connect("value-changed", lambda w: (self.settings.set("zoom_percent", int(w.get_value())), self._on_apply()))
        grid.attach(zoom_scale, 1, 3, 1, 1)

        grid.attach(Gtk.Label(label="Dock Position:", xalign=0), 0, 4, 1, 1)
        pos_cb = Gtk.ComboBoxText()
        pos_cb.append("bottom", "Bottom (Default)")
        pos_cb.append("left", "Left Edge")
        pos_cb.append("right", "Right Edge")
        pos_cb.set_active_id(str(self.settings.get("position", "bottom")))
        pos_cb.connect("changed", lambda w: (self.settings.set("position", w.get_active_id() or "bottom"), self._on_apply()))
        grid.attach(pos_cb, 1, 4, 1, 1)

        grid.attach(Gtk.Label(label="Folder Stack Popup:", xalign=0), 0, 5, 1, 1)
        fpop_cb = Gtk.ComboBoxText()
        fpop_cb.append("grid", "Frosted Grid Popup (macOS)")
        fpop_cb.append("menu", "Classic List Menu")
        fpop_cb.set_active_id(str(self.settings.get("folder_popup_style", "grid")))
        fpop_cb.connect("changed", lambda w: self.settings.set("folder_popup_style", w.get_active_id() or "grid"))
        grid.attach(fpop_cb, 1, 5, 1, 1)

        tip_chk = Gtk.CheckButton(label="Show hover app name tooltip pill")
        tip_chk.set_active(bool(self.settings.get("show_tooltip", True)))
        tip_chk.connect("toggled", lambda w: (self.settings.set("show_tooltip", w.get_active()), self._on_apply()))
        grid.attach(tip_chk, 0, 6, 2, 1)

        bdg_chk = Gtk.CheckButton(label="Show red notification / unread badges")
        bdg_chk.set_active(bool(self.settings.get("show_badges", True)))
        bdg_chk.connect("toggled", lambda w: (self.settings.set("show_badges", w.get_active()), self._on_apply()))
        grid.attach(bdg_chk, 0, 7, 2, 1)

        return grid

    def _build_behavior(self, on_import_plank: Callable[[], None] | None) -> Gtk.Widget:
        grid = Gtk.Grid(column_spacing=14, row_spacing=12)
        grid.set_border_width(14)

        grid.attach(Gtk.Label(label="Dock Visibility:", xalign=0), 0, 0, 1, 1)
        vis_cb = Gtk.ComboBoxText()
        vis_cb.append("smart", "Smart Auto-Hide (Default)")
        vis_cb.append("always", "Always Show")
        vis_cb.append("autohide", "Always Hide")
        vis_cb.set_active_id(str(self.settings.get("visibility", "smart")))
        vis_cb.connect("changed", lambda w: (self.settings.set("visibility", w.get_active_id() or "smart"), self._on_apply()))
        grid.attach(vis_cb, 1, 0, 1, 1)

        grid.attach(Gtk.Label(label="Auto-Hide Delay (ms):", xalign=0), 0, 1, 1, 1)
        delay_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 100, 1500, 50)
        delay_scale.set_value(int(self.settings.get("hide_delay_ms", 400)))
        delay_scale.set_hexpand(True)
        delay_scale.connect("value-changed", lambda w: self.settings.set("hide_delay_ms", int(w.get_value())))
        grid.attach(delay_scale, 1, 1, 1, 1)

        unp_chk = Gtk.CheckButton(label="Show unpinned running apps on dock")
        unp_chk.set_active(bool(self.settings.get("show_unpinned", True)))
        unp_chk.connect("toggled", lambda w: (self.settings.set("show_unpinned", w.get_active()), self._on_apply()))
        grid.attach(unp_chk, 0, 2, 2, 1)

        min_chk = Gtk.CheckButton(label="Show minimized windows section (thumbnail tiles)")
        min_chk.set_active(bool(self.settings.get("show_minimized_section", True)))
        min_chk.connect("toggled", lambda w: (self.settings.set("show_minimized_section", w.get_active()), self._on_apply()))
        grid.attach(min_chk, 0, 3, 2, 1)

        sp_chk = Gtk.CheckButton(label="Show hover preview card for single open windows")
        sp_chk.set_active(bool(self.settings.get("show_single_preview", False)))
        sp_chk.connect("toggled", lambda w: self.settings.set("show_single_preview", w.get_active()))
        grid.attach(sp_chk, 0, 4, 2, 1)

        poof_chk = Gtk.CheckButton(label="Drag pinned icon off dock to remove (poof animation)")
        poof_chk.set_active(bool(self.settings.get("poof_remove", True)))
        poof_chk.connect("toggled", lambda w: self.settings.set("poof_remove", w.get_active()))
        grid.attach(poof_chk, 0, 5, 2, 1)

        bnc_chk = Gtk.CheckButton(label="Bounce icon when launching app")
        bnc_chk.set_active(bool(self.settings.get("bounce_on_launch", True)))
        bnc_chk.connect("toggled", lambda w: self.settings.set("bounce_on_launch", w.get_active()))
        grid.attach(bnc_chk, 0, 6, 2, 1)

        lock_chk = Gtk.CheckButton(label="Lock dock items (prevent drag reorder / removal)")
        lock_chk.set_active(bool(self.settings.get("lock_items", False)))
        lock_chk.connect("toggled", lambda w: self.settings.set("lock_items", w.get_active()))
        grid.attach(lock_chk, 0, 7, 2, 1)

        if on_import_plank is not None:
            imp_btn = Gtk.Button(label="Import Launchers from Plank")
            imp_btn.connect("clicked", lambda *_: on_import_plank())
            grid.attach(imp_btn, 0, 8, 2, 1)

        return grid
