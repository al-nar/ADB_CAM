#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
APP_DIR="$ROOT_DIR/build/share/CAM_REC-Mirror"
PACKAGE_ROOT="$ROOT_DIR/build/deb-root"
PACKAGE_DIR="$ROOT_DIR/build/packages"
VERSION=${CAM_REC_DESKTOP_VERSION:-1.1.29}

if [[ ! -x "$APP_DIR/CAM_REC-Mirror" ]]; then
    printf 'Build the Linux mirror bundle before creating its installer.\n' >&2
    exit 1
fi

rm -rf "$PACKAGE_ROOT"
mkdir -p \
    "$PACKAGE_ROOT/opt/cam-rec-mirror" \
    "$PACKAGE_ROOT/usr/lib/cam-rec" \
    "$PACKAGE_ROOT/usr/bin" \
    "$PACKAGE_ROOT/DEBIAN" \
    "$PACKAGE_ROOT/usr/share/applications" \
    "$PACKAGE_ROOT/usr/share/doc/cam-rec-mirror"
cp -a "$APP_DIR/." "$PACKAGE_ROOT/opt/cam-rec-mirror/"
install -m 644 "$ROOT_DIR/cam-rec-mirror.svg" \
    "$PACKAGE_ROOT/opt/cam-rec-mirror/cam-rec-mirror.svg"

recorder_files=(
    adb-cam.sh
    circle-cam.py
    phone-camera-bridge.py
    phone-audio.py
    pc-credentials.py
    pc_pairing_qr.py
    pc_login_service.py
    pc_location.py
    pc_remote.py
    mirror-viewer.py
    mirror_viewer.py
    phone-file-manager.py
    phone-mirror.py
    rec-bar.py
    rec-controls.py
    rec-dialog.py
    rec-panel.py
    rec-ui.py
    ui_branding.py
    record-toggle.sh
    record-toggleclear.sh
)
for file in "${recorder_files[@]}"; do
    install -m 755 "$ROOT_DIR/$file" "$PACKAGE_ROOT/usr/lib/cam-rec/$file"
done
if [[ -f "$ROOT_DIR/direct-mirror.apk" ]]; then
    install -m 644 "$ROOT_DIR/direct-mirror.apk" \
        "$PACKAGE_ROOT/usr/lib/cam-rec/direct-mirror.apk"
fi
install -m 755 "$ROOT_DIR/packaging/cam-rec-setup-shortcut.sh" \
    "$PACKAGE_ROOT/usr/lib/cam-rec/setup-xfce-shortcut"
ln -s ../lib/cam-rec/record-toggle.sh "$PACKAGE_ROOT/usr/bin/record-toggle"
ln -s ../lib/cam-rec/record-toggleclear.sh \
    "$PACKAGE_ROOT/usr/bin/record-toggleclear"
ln -s ../lib/cam-rec/adb-cam.sh "$PACKAGE_ROOT/usr/bin/adb-cam"
ln -s ../lib/cam-rec/setup-xfce-shortcut \
    "$PACKAGE_ROOT/usr/bin/cam-rec-setup-shortcut"

cat > "$PACKAGE_ROOT/DEBIAN/control" <<EOF
Package: cam-rec-mirror
Version: $VERSION
Section: video
Priority: optional
Architecture: amd64
Depends: ffmpeg, xdotool, openssl, python3, python3-tk, python3-qrcode, python3-gi, python3-cairo, gir1.2-gtk-3.0, gir1.2-gstreamer-1.0, gstreamer1.0-tools, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, gstreamer1.0-plugins-bad, gstreamer1.0-libav, x11-xserver-utils, xfconf, libgtk-3-0, libglib2.0-0, libgstreamer1.0-0, libgstreamer-plugins-base1.0-0, libx11-6, libxext6, libxrender1, libxfixes3, libxcb1, libxkbcommon0, libfontconfig1, adwaita-icon-theme
Recommends: adb, scrcpy
Maintainer: AL-LINK
Description: AL-LINK Linux desktop recording and Android phone mirroring
 Screen-recording tools with XFCE shortcuts and a standalone Android phone
 mirror and control application.
EOF

cat > "$PACKAGE_ROOT/usr/share/applications/cam-rec-mirror.desktop" <<'EOF'
[Desktop Entry]
Name=AL-LINK Phone Mirror
Comment=Mirror and control your Android phone
Exec=/opt/cam-rec-mirror/CAM_REC-Mirror
Icon=/opt/cam-rec-mirror/cam-rec-mirror.svg
Terminal=true
Type=Application
Categories=AudioVideo;Video;Network;
StartupNotify=true
EOF

cat > "$PACKAGE_ROOT/usr/share/applications/cam-rec.desktop" <<'EOF'
[Desktop Entry]
Name=AL-LINK Screen Recorder
Comment=Record the Linux desktop and optionally show a camera
Exec=/usr/bin/record-toggle start
Icon=media-record
Terminal=false
Type=Application
Categories=AudioVideo;Recorder;
EOF

cat > "$PACKAGE_ROOT/usr/share/applications/cam-rec-phone-files.desktop" <<'EOF'
[Desktop Entry]
Name=AL-LINK Phone Files
Comment=Browse and transfer files on a connected Android phone
Exec=/usr/bin/adb-cam files
Icon=system-file-manager
Terminal=false
Type=Application
Categories=Utility;FileManager;
EOF

install -m 755 "$ROOT_DIR/packaging/cam-rec-mirror-postinst" \
    "$PACKAGE_ROOT/DEBIAN/postinst"
install -m 755 "$ROOT_DIR/packaging/cam-rec-mirror-postrm" \
    "$PACKAGE_ROOT/DEBIAN/postrm"

cat > "$PACKAGE_ROOT/usr/share/doc/cam-rec-mirror/README" <<'EOF'
AL-LINK Linux Desktop Suite

Start screen recording with Ctrl+Shift+R in XFCE, or run:
  record-toggle start

Pause/resume with Ctrl+Shift+P and stop with Ctrl+Shift+S.
If the XFCE shortcut could not be configured during installation, run:
  cam-rec-setup-shortcut

Launch AL-LINK Phone Mirror from the applications menu. It prints the
computer address, port, and saved pairing PIN. Enter these in the Android
companion app and approve Android screen sharing.

For phone-camera streaming without ADB, grant Camera permission and enable
desktop camera requests in the Android app before connecting in standby.
Allow inbound TCP port 28746. Android shows its camera indicator and a
persistent stop notification while the camera is streaming.

For phone file browsing and transfers, first choose a shared-storage folder in
the Android AL-LINK app, then connect the phone in standby. Launch
**AL-LINK Phone Files** or run `adb-cam files`. Allow inbound TCP ports 28745
and 28747 through the computer firewall. Android's folder picker grants access
only to the selected shared folder; private app data and protected system files
are not accessible.

On Linux X11, the Android Screen tab can view and control the PC desktop over
TLS on TCP port 28748. Verify the SHA-256 certificate fingerprint printed by
the receiver on the phone before starting the live view.

For phone sign-in at startup, first run the desktop receiver once, then install
the restricted LightDM helper with `sudo adb-cam login-service install`.
The helper uses TCP port 28749 and the existing pinned TLS identity. It only
accepts requests at the LightDM greeter, limits attempts, and does not save or
log entered credentials. Allow port 28749 from the phone's network in the
firewall. Rerun the install command after updating AL-LINK. Remove it with
`sudo adb-cam login-service uninstall`.

The recorder writes videos under ~/Videos by default.
EOF

chmod 755 "$PACKAGE_ROOT/opt/cam-rec-mirror/CAM_REC-Mirror"
install -d "$PACKAGE_DIR"
dpkg-deb --build --root-owner-group "$PACKAGE_ROOT" \
    "$PACKAGE_DIR/AL-LINK-Linux-${VERSION}-amd64.deb"
printf 'Created %s\n' "$PACKAGE_DIR/AL-LINK-Linux-${VERSION}-amd64.deb"
