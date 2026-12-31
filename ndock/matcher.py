"""Multi-strategy window <-> DockItem matcher (zero bamfdaemon dependency)."""
from __future__ import annotations

import os
from typing import Iterable, Optional

from ndock.items import DockItem


def _norm(val: str) -> str:
    return (val or "").strip().lower()


def _exec_basename(exec_cmd: str) -> str:
    if not exec_cmd:
        return ""
    first = exec_cmd.strip().split()[0]
    return _norm(os.path.basename(first))


def match_window_to_item(
    items: Iterable[DockItem],
    res_name: str,
    res_class: str,
    window_title: str = "",
) -> Optional[DockItem]:
    """Match an X11 window to an app DockItem via StartupWMClass, WM_CLASS, Exec, or ID."""
    rn = _norm(res_name)
    rc = _norm(res_class)
    title = _norm(window_title)
    app_items = [it for it in items if it.kind == "app"]

    # 1. Exact StartupWMClass match (highest priority — handles org.nos.NFile, Chrome, VS Code)
    for it in app_items:
        swm = _norm(it.startup_wm_class)
        if swm and (swm == rn or swm == rc):
            return it

    # 2. Exact desktop ID stem or exec basename match
    for it in app_items:
        did = _norm(it.item_id)
        eb = _exec_basename(it.exec_cmd)
        if rn and (rn == did or rn == eb):
            return it
        if rc and (rc == did or rc == eb):
            return it

    # 3. Loose stem match (e.g. "google-chrome" vs "chrome", "org.nos.nfile" vs "nfile")
    for it in app_items:
        did = _norm(it.item_id)
        short_id = did.rsplit(".", 1)[-1]
        eb = _exec_basename(it.exec_cmd)
        for token in (rn, rc):
            if not token or len(token) < 3:
                continue
            if token == short_id or token in did.split("-") or (eb and token == eb.split("-")[0]):
                return it

    # 4. Last-resort window title match only when unambiguous
    if title:
        for it in app_items:
            nm = _norm(it.name)
            if nm and len(nm) >= 4 and (title == nm or title.endswith(f"— {nm}") or title.endswith(f"- {nm}")):
                return it

    return None
