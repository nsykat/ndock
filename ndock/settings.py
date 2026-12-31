"""JSON settings storage for NDock (~/.config/ndock/settings.json)."""
from __future__ import annotations

import json
import os
from typing import Any, Dict

DEFAULT_SETTINGS: Dict[str, Any] = {
    "theme": "nos-dark",          # "nos-dark" | "nos-light" | "system"
    "position": "bottom",         # "bottom" | "left" | "right"
    "visibility": "smart",        # "smart" (default) | "always" | "autohide"
    "icon_size": 48,              # 32..96 px
    "magnification": True,
    "zoom_percent": 145,          # 100..180 %
    "hide_delay_ms": 400,
    "show_unpinned": True,
    "bounce_on_launch": True,
    "lock_items": False,
    "show_tooltip": True,         # Hover app name pill above icon
    "show_single_preview": False, # Show preview card even for 1 window
    "show_badges": True,          # Red urgency / unread (N) badge pill
    "show_minimized_section": True, # Minimized window thumbnail tiles right of separator
    "folder_popup_style": "grid", # "grid" | "menu"
    "poof_remove": True,          # Drag pinned icon off dock to unpin with poof
    "monitor": "primary",         # "primary" | "pointer"
    "language": "auto",           # "auto" | "en" | "bn"
    "items": [],                  # ordered list of pinned item specs
}


def default_settings_path() -> str:
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(xdg, "ndock", "settings.json")


class Settings:
    def __init__(self, path: str | None = None) -> None:
        self.path = path or default_settings_path()
        self.data: Dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                self.data.update(loaded)
        except Exception:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, DEFAULT_SETTINGS.get(key, default))

    def set(self, key: str, value: Any, autosave: bool = True) -> None:
        self.data[key] = value
        if autosave:
            self.save()

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except Exception:
            pass
