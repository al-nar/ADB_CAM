#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
APP_DIR="$ROOT_DIR/build/share/CAM_REC-Mirror"
PACKAGE_ROOT="$ROOT_DIR/build/deb-root"
PACKAGE_DIR="$ROOT_DIR/build/packages"
VERSION=${CAM_REC_DESKTOP_VERSION:-1.1.2}

if [[ ! -x "$APP_DIR/CAM_REC-Mirror" ]]; then
    printf 'Build the Linux mirror bundle before creating its installer.\n' >&2
    exit 1
fi

rm -rf "$PACKAGE_ROOT"
mkdir -p \
    "$PACKAGE_ROOT/opt/cam-rec-mirror" \
    "$PACKAGE_ROOT/DEBIAN" \
    "$PACKAGE_ROOT/usr/share/applications" \
    "$PACKAGE_ROOT/usr/share/doc/cam-rec-mirror"
cp -a "$APP_DIR/." "$PACKAGE_ROOT/opt/cam-rec-mirror/"
install -m 644 "$ROOT_DIR/cam-rec-mirror.svg" \
    "$PACKAGE_ROOT/opt/cam-rec-mirror/cam-rec-mirror.svg"

cat > "$PACKAGE_ROOT/DEBIAN/control" <<EOF
Package: cam-rec-mirror
Version: $VERSION
Section: video
Priority: optional
Architecture: amd64
Depends: libgtk-3-0, libglib2.0-0, libgstreamer1.0-0, libgstreamer-plugins-base1.0-0, gir1.2-gtk-3.0, gir1.2-gstreamer-1.0, libx11-6, libxext6, libxrender1, libxfixes3, libxcb1, libxkbcommon0, libfontconfig1, adwaita-icon-theme
Maintainer: CAM_REC
Description: Direct Android phone mirror for Linux desktops
 Binary GTK application for mirroring and controlling an Android phone.
EOF

cat > "$PACKAGE_ROOT/usr/share/applications/cam-rec-mirror.desktop" <<'EOF'
[Desktop Entry]
Name=CAM_REC Phone Mirror
Comment=Mirror and control your Android phone
Exec=/opt/cam-rec-mirror/CAM_REC-Mirror
Icon=/opt/cam-rec-mirror/cam-rec-mirror.svg
Terminal=true
Type=Application
Categories=AudioVideo;Video;Network;
StartupNotify=true
EOF

cat > "$PACKAGE_ROOT/usr/share/doc/cam-rec-mirror/README" <<'EOF'
CAM_REC Phone Mirror for Linux x86_64

Launch CAM_REC Phone Mirror from the applications menu. The terminal prints
the computer address, port, and temporary pairing PIN. Enter them in the
Android companion app and approve Android screen sharing.

The receiver runs until Ctrl+C is pressed in its terminal. Screen sharing can
be stopped from the Android app or its persistent notification.
EOF

chmod 755 "$PACKAGE_ROOT/opt/cam-rec-mirror/CAM_REC-Mirror"
install -d "$PACKAGE_DIR"
rm -f "$PACKAGE_DIR/cam-rec-mirror_${VERSION}_amd64.deb"
dpkg-deb --build --root-owner-group "$PACKAGE_ROOT" \
    "$PACKAGE_DIR/cam-rec-mirror_${VERSION}_amd64.deb"
printf 'Created %s\n' "$PACKAGE_DIR/cam-rec-mirror_${VERSION}_amd64.deb"
