#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:?Usage: build-ndock-deb.sh <version> [out_dir]}"
OUT_DIR="${2:-dist}"
PKG_ROOT="/tmp/ndock-pkg-${VERSION}"

rm -rf "${PKG_ROOT}"
mkdir -p \
  "${PKG_ROOT}/DEBIAN" \
  "${PKG_ROOT}/usr/bin" \
  "${PKG_ROOT}/usr/lib/ndock" \
  "${PKG_ROOT}/usr/share/applications" \
  "${PKG_ROOT}/usr/share/metainfo" \
  "${PKG_ROOT}/usr/share/icons/hicolor/scalable/apps"

cp -r ndock "${PKG_ROOT}/usr/lib/ndock/"
find "${PKG_ROOT}/usr/lib/ndock" -type d -name "__pycache__" -exec rm -rf {} +
install -m 755 bin/ndock "${PKG_ROOT}/usr/bin/ndock"
install -m 644 data/org.nos.NDock.desktop "${PKG_ROOT}/usr/share/applications/org.nos.NDock.desktop"
install -m 644 data/org.nos.NDock.metainfo.xml "${PKG_ROOT}/usr/share/metainfo/org.nos.NDock.metainfo.xml"
install -m 644 data/icons/hicolor/scalable/apps/org.nos.NDock.svg "${PKG_ROOT}/usr/share/icons/hicolor/scalable/apps/org.nos.NDock.svg"

SIZE_KB=$(du -sk "${PKG_ROOT}" | awk '{print $1}')

cat << EOF > "${PKG_ROOT}/DEBIAN/control"
Package: ndock
Version: ${VERSION}
Section: x11
Priority: optional
Architecture: all
Installed-Size: ${SIZE_KB}
Depends: python3 (>= 3.9), python3-gi, python3-cairo, gir1.2-gtk-3.0, gir1.2-wnck-3.0
Recommends: gir1.2-gdkpixbuf-2.0, gvfs
Maintainer: SOFTOPARKBD <support@nsykat.com>
Homepage: https://github.com/nsykat/ndock
Description: Lightweight macOS-style dark frosted-glass dock for NOS and Linux desktops
 Zero-bamfdaemon dock and taskbar built with Python 3, GTK 3, Cairo, and
 libwnck-3, featuring Smart Auto-Hide, Folder Stacks, Trash, and live
 window tracking.
EOF

mkdir -p "${OUT_DIR}"
dpkg-deb --build --root-owner-group "${PKG_ROOT}" "${OUT_DIR}/ndock_${VERSION}_all.deb"
rm -rf "${PKG_ROOT}"
ls -lh "${OUT_DIR}/ndock_${VERSION}_all.deb"
