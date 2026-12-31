"""Unit tests for NDock Settings."""
import os
import tempfile

from ndock.settings import DEFAULT_SETTINGS, Settings


def test_settings_defaults_and_persistence():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "settings.json")
        s = Settings(path=path)
        assert s.get("visibility") == "smart"
        assert s.get("position") == "bottom"
        assert s.get("icon_size") == DEFAULT_SETTINGS["icon_size"]

        s.set("visibility", "always")
        s.set("icon_size", 56)

        s2 = Settings(path=path)
        assert s2.get("visibility") == "always"
        assert s2.get("icon_size") == 56
