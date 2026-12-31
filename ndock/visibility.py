"""Visibility state machine: Smart Auto-Hide (default), Always Show, Always Hide."""
from __future__ import annotations

from typing import Tuple


def rects_overlap(
    a: Tuple[int, int, int, int],
    b: Tuple[int, int, int, int],
) -> bool:
    """Return True if two (x, y, w, h) rectangles overlap."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    if aw <= 0 or ah <= 0 or bw <= 0 or bh <= 0:
        return False
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def compute_should_hide(
    mode: str,
    hovered: bool,
    dock_rect: Tuple[int, int, int, int],
    active_win_rect: Tuple[int, int, int, int] | None,
    active_is_maximized: bool = False,
    active_is_minimized: bool = False,
) -> bool:
    """Pure visibility rule for easy unit testing."""
    if hovered:
        return False
    if mode == "always":
        return False
    if mode == "autohide":
        return True
    # "smart" (Intellihide — default): hide only if active normal window overlaps dock
    if active_win_rect is None or active_is_minimized:
        return False
    if active_is_maximized:
        return True
    return rects_overlap(dock_rect, active_win_rect)


def parabolic_scale(dist_px: float, radius_px: float, max_zoom: float) -> float:
    """Smooth macOS cosine bell curve scale factor >= 1.0."""
    if radius_px <= 0 or max_zoom <= 1.0:
        return 1.0
    if abs(dist_px) >= radius_px:
        return 1.0
    import math
    t = abs(dist_px) / radius_px
    return 1.0 + (max_zoom - 1.0) * 0.5 * (1.0 + math.cos(math.pi * t))
