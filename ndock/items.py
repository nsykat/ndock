"""Dock item models, .desktop file parsing, and default launcher loading."""
from __future__ import annotations

import os
import shlex
import subprocess
from configparser import ConfigParser
from dataclasses import dataclass, field
from typing import Any, List, Optional
from urllib.parse import unquote, urlparse


@dataclass
class DockItem:
    item_id: str
    kind: str = "app"  # "app" | "folder" | "trash" | "separator"
    name: str = ""
    icon: str = "application-x-executable"
    exec_cmd: str = ""
    desktop_path: Optional[str] = None
    startup_wm_class: str = ""
    pinned: bool = True
    folder_path: Optional[str] = None
    terminal: bool = False
    actions: List[tuple[str, str]] = field(default_factory=list)
    windows: List[Any] = field(default_factory=list)
    active: bool = False

    @property
    def is_running(self) -> bool:
        return len(self.windows) > 0

    def launch(self) -> None:
        if self.kind == "trash":
            self._open_uri("trash:///")
            return
        if self.kind == "folder" and self.folder_path:
            self._open_uri(self.folder_path)
            return
        self.launch_action(self.exec_cmd)

    def launch_action(self, exec_cmd: str, files: Optional[List[str]] = None) -> None:
        if not exec_cmd:
            return
        parts = _clean_exec(exec_cmd)
        if not parts:
            return
        if files:
            parts.extend(files)
        if self.terminal:
            parts = ["x-terminal-emulator", "-e", *parts]
        try:
            subprocess.Popen(
                parts,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass

    def launch_with_files(self, paths: List[str]) -> None:
        if self.kind == "trash":
            for p in paths:
                try:
                    subprocess.Popen(["gio", "trash", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except Exception:
                    pass
            return
        if self.kind == "app" and self.exec_cmd:
            self.launch_action(self.exec_cmd, files=paths)

    @staticmethod
    def _open_uri(target: str) -> None:
        for cmd in ("nfile", "xdg-open"):
            try:
                subprocess.Popen(
                    [cmd, target],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return
            except FileNotFoundError:
                continue


def _clean_exec(raw: str) -> List[str]:
    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()
    out: List[str] = []
    for tok in tokens:
        if tok in ("%u", "%U", "%f", "%F", "%i", "%c", "%k", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        out.append(tok)
    return out


def parse_desktop_file(path: str, pinned: bool = True) -> Optional[DockItem]:
    if not os.path.isfile(path):
        return None
    cp = ConfigParser(interpolation=None)
    try:
        cp.read(path, encoding="utf-8")
    except Exception:
        return None
    if not cp.has_section("Desktop Entry"):
        return None
    sec = cp["Desktop Entry"]
    if sec.get("NoDisplay", "").lower() == "true" and not pinned:
        return None
    base = os.path.splitext(os.path.basename(path))[0]
    name = sec.get("Name", base).strip()
    icon = sec.get("Icon", "application-x-executable").strip()
    exec_cmd = sec.get("Exec", "").strip()
    wm_class = sec.get("StartupWMClass", "").strip()
    terminal = sec.get("Terminal", "").lower() == "true"
    actions: List[tuple[str, str]] = []
    act_ids = [a.strip() for a in sec.get("Actions", "").split(";") if a.strip()]
    for aid in act_ids:
        sect_name = f"Desktop Action {aid}"
        if cp.has_section(sect_name):
            aname = cp[sect_name].get("Name", "").strip()
            aexec = cp[sect_name].get("Exec", "").strip()
            if aname and aexec:
                actions.append((aname, aexec))
    return DockItem(
        item_id=base,
        kind="app",
        name=name,
        icon=icon,
        exec_cmd=exec_cmd,
        desktop_path=path,
        startup_wm_class=wm_class,
        pinned=pinned,
        terminal=terminal,
        actions=actions,
    )


def _find_desktop_file(desktop_id: str) -> Optional[str]:
    dirs = [
        os.path.expanduser("~/.local/share/applications"),
        "/usr/local/share/applications",
        "/usr/share/applications",
    ]
    fname = desktop_id if desktop_id.endswith(".desktop") else f"{desktop_id}.desktop"
    for d in dirs:
        cand = os.path.join(d, fname)
        if os.path.isfile(cand):
            return cand
    return None


def import_plank_items() -> List[DockItem]:
    """Read existing Plank .dockitem launchers if present (sorted by filename)."""
    ldir = os.path.expanduser("~/.config/plank/dock1/launchers")
    if not os.path.isdir(ldir):
        return []
    out: List[DockItem] = []
    for fn in sorted(os.listdir(ldir)):
        if not fn.endswith(".dockitem"):
            continue
        full = os.path.join(ldir, fn)
        launcher = ""
        try:
            with open(full, "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip().startswith("Launcher="):
                        launcher = line.split("=", 1)[1].strip()
                        break
        except Exception:
            continue
        if not launcher:
            continue
        if launcher.startswith("docklet://trash"):
            out.append(DockItem(item_id="docklet-trash", kind="trash", name="Trash", icon="user-trash", pinned=True))
        elif launcher.startswith("docklet://"):
            continue  # Skip unknown docklets in Phase 1 (added in Phase 4)
        elif launcher.startswith("file://"):
            target = unquote(urlparse(launcher).path)
            if target.endswith(".desktop") and os.path.isfile(target):
                it = parse_desktop_file(target, pinned=True)
                if it is not None:
                    out.append(it)
            elif os.path.isdir(target):
                out.append(DockItem(
                    item_id=f"folder:{target}",
                    kind="folder",
                    name=os.path.basename(target.rstrip("/")) or target,
                    icon="folder",
                    folder_path=target,
                    pinned=True,
                ))
    return out


def load_default_items(saved_specs: List[dict]) -> List[DockItem]:
    """Load items from saved settings, or import Plank launchers, or use smart defaults."""
    if saved_specs:
        items: List[DockItem] = []
        for spec in saved_specs:
            kind = str(spec.get("kind", "app"))
            if kind == "trash":
                items.append(DockItem(item_id="docklet-trash", kind="trash", name="Trash", icon="user-trash", pinned=True))
            elif kind == "folder":
                fp = str(spec.get("path", ""))
                if fp and os.path.isdir(fp):
                    items.append(DockItem(
                        item_id=f"folder:{fp}",
                        kind="folder",
                        name=str(spec.get("name") or os.path.basename(fp.rstrip("/")) or fp),
                        icon="folder",
                        folder_path=fp,
                        pinned=True,
                    ))
            elif kind == "app":
                dp = str(spec.get("desktop", ""))
                if dp and os.path.isfile(dp):
                    it = parse_desktop_file(dp, pinned=True)
                    if it is not None:
                        items.append(it)
        if items:
            return items

    plank_items = import_plank_items()
    if plank_items:
        return plank_items

    fallback_ids = [
        "org.nos.NFile",
        "nos-launchpad",
        "google-chrome",
        "firefox",
        "chromium",
        "code",
        "vlc",
        "lxterminal",
        "xfce4-terminal",
        "org.gnome.Terminal",
        "nos-software-center",
    ]
    out: List[DockItem] = []
    seen: set[str] = set()
    for did in fallback_ids:
        dp = _find_desktop_file(did)
        if dp and dp not in seen:
            seen.add(dp)
            it = parse_desktop_file(dp, pinned=True)
            if it is not None:
                out.append(it)
    out.append(DockItem(item_id="docklet-trash", kind="trash", name="Trash", icon="user-trash", pinned=True))
    return out
