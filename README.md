# NDock

**Lightweight, zero-`bamfdaemon` macOS-style dark frosted-glass dock for [NOS](https://nos.nsykat.com/) and any Debian/Ubuntu/Linux Mint X11 desktop.**

![Version](https://img.shields.io/badge/version-0.1.0-0ea5e9?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20X11%20%7C%20GTK%203-1d4ed8?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0-22c55e?style=flat-square)

---

## Why NDock?

- **Zero `bamfdaemon` dependency** — uses `libwnck-3` + X11 EWMH directly (no 25s D-Bus timeout crashes on logout/re-login).
- **Default Smart Auto-Hide** — with **Always Show** and **Always Hide** selectable in Preferences.
- **Full-color frosted-glass Folder Stacks & clean Trash menu** — no black boxes or clipped Vala headers.
- **Compiz macOS Genie ready** — live `_NET_WM_ICON_GEOMETRY` updates for accurate minimize targets.
- **Standalone & NOS-ready** — works on any X11 GTK 3 desktop, with auto-detected NOS helpers.

## Status

- **Phase 0 (`v0.1.0`)**: Repo scaffold, custom filter-free `org.nos.NDock.svg` icon, CI/release `.deb` pipeline, single-instance RGBA dock pill skeleton.

## License

GPL-3.0-or-later — Part of the **NOS** ecosystem by **SOFTOPARKBD**.
