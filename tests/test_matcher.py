"""Unit tests for NDock multi-strategy window matcher."""
from ndock.items import DockItem
from ndock.matcher import match_window_to_item


def _sample_items():
    return [
        DockItem(item_id="org.nos.NFile", name="nfile", exec_cmd="nfile %U", startup_wm_class="org.nos.NFile"),
        DockItem(item_id="google-chrome", name="Google Chrome", exec_cmd="/usr/bin/google-chrome-stable %U", startup_wm_class="google-chrome"),
        DockItem(item_id="lxterminal", name="LXTerminal", exec_cmd="lxterminal", startup_wm_class=""),
    ]


def test_exact_startup_wm_class():
    items = _sample_items()
    hit = match_window_to_item(items, "org.nos.NFile", "org.nos.NFile", "Home — nfile")
    assert hit is not None and hit.item_id == "org.nos.NFile"


def test_exec_and_id_fallback():
    items = _sample_items()
    hit = match_window_to_item(items, "lxterminal", "LXTerminal", "nsykat@box: ~")
    assert hit is not None and hit.item_id == "lxterminal"


def test_chrome_loose_match():
    items = _sample_items()
    hit = match_window_to_item(items, "google-chrome", "Google-chrome", "New Tab - Google Chrome")
    assert hit is not None and hit.item_id == "google-chrome"


def test_unmatched_returns_none():
    items = _sample_items()
    assert match_window_to_item(items, "unknownapp", "UnknownApp", "Untitled") is None
