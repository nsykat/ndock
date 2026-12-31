"""Crisp macOS-style dark-glass hover tooltip pill for NDock icons."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk


class DockTooltipPopup(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(type=Gtk.WindowType.POPUP)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_app_paintable(True)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self.get_style_context().add_class("ndock-tooltip-win")

        css = Gtk.CssProvider()
        css.load_from_data(
            b"""
            window.ndock-tooltip-win {
                background-color: rgba(15, 23, 42, 0.90);
                border: 1px solid rgba(186, 230, 253, 0.24);
                border-radius: 9px;
            }
            window.ndock-tooltip-win label {
                color: #f8fafc;
                font-size: 9.5pt;
                font-weight: 600;
                padding: 4px 10px;
            }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self._label = Gtk.Label(label="")
        self.add(self._label)
        self._last_text = ""

    def show_at(self, text: str, anchor_x: int, anchor_y: int, position: str = "bottom") -> None:
        if not text:
            self.hide()
            return
        if text != self._last_text:
            self._label.set_text(text)
            self._last_text = text
        self.show_all()
        pw = self.get_preferred_size()[1].width
        ph = self.get_preferred_size()[1].height
        screen = self.get_screen()
        sw = screen.get_width()
        sh = screen.get_height()
        if position == "left":
            px = min(sw - pw - 6, anchor_x + 12)
            py = max(6, min(sh - ph - 6, anchor_y - ph // 2))
        elif position == "right":
            px = max(6, anchor_x - pw - 12)
            py = max(6, min(sh - ph - 6, anchor_y - ph // 2))
        else:
            px = max(6, min(sw - pw - 6, anchor_x - pw // 2))
            py = max(6, anchor_y - ph - 10)
        self.move(px, py)
