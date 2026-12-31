"""Compiz macOS Genie target sync via libwnck-3 set_icon_geometry()."""
from __future__ import annotations

from typing import Iterable, Tuple

from ndock.items import DockItem


def sync_icon_geometries(
    win_x: int,
    win_y: int,
    item_rects: Iterable[Tuple[int, int, int, int, DockItem]],
) -> None:
    """Update _NET_WM_ICON_GEOMETRY on every mapped window owned by each DockItem."""
    for rx, ry, rw, rh, item in item_rects:
        if not item.windows:
            continue
        gx = int(win_x + rx)
        gy = int(win_y + ry)
        gw = max(16, int(rw))
        gh = max(16, int(rh))
        for w in item.windows:
            try:
                w.set_icon_geometry(gx, gy, gw, gh)
            except Exception:
                pass
