#!/usr/bin/env bash
set -euo pipefail

SOURCE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
BIN_DIR="$HOME/.local/bin"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/cam-rec"

if [[ "$(uname -s)" != Linux ]]; then
    printf 'AL-LINK currently supports Linux only.\n' >&2
    exit 1
fi

missing=()
for command in ffmpeg python3 xrandr xdotool openssl; do
    if ! command -v "$command" >/dev/null 2>&1; then
        if [[ "$command" == xrandr ]] && command -v xdpyinfo >/dev/null 2>&1; then
            continue
        fi
        missing+=("$command")
    fi
done
if command -v python3 >/dev/null 2>&1 && ! python3 -c 'import tkinter' >/dev/null 2>&1; then
    missing+=("Python Tkinter")
fi
if command -v python3 >/dev/null 2>&1 && ! python3 -c 'import qrcode' >/dev/null 2>&1; then
    missing+=("Python qrcode")
fi
if command -v python3 >/dev/null 2>&1 && ! python3 -c 'import gi, cairo; gi.require_version("Gtk", "3.0"); gi.require_version("Gst", "1.0"); from gi.repository import Gtk, Gst, Gdk' >/dev/null 2>&1; then
    missing+=("PyGObject GTK3/GStreamer")
fi
if ! command -v gst-inspect-1.0 >/dev/null 2>&1 || ! gst-inspect-1.0 avdec_h264 >/dev/null 2>&1; then
    missing+=("GStreamer H.264 decoder")
fi
if command -v ffmpeg >/dev/null 2>&1; then
    ffmpeg_formats=$(ffmpeg -hide_banner -formats 2>&1 || true)
    ffmpeg_encoders=$(ffmpeg -hide_banner -encoders 2>&1 || true)
    if [[ ! "$ffmpeg_formats" =~ [[:space:]]x11grab[[:space:]] ]]; then
        missing+=("FFmpeg x11grab support")
    fi
    if [[ ! "$ffmpeg_encoders" =~ [[:space:]]libx264[[:space:]] ]]; then
        missing+=("FFmpeg libx264 encoder")
    fi
fi
if (( ${#missing[@]} > 0 )); then
    printf 'Missing required dependencies: %s\n' "${missing[*]}" >&2
    printf 'Install FFmpeg, xdotool, OpenSSL, Python 3 with Tkinter/qrcode, and xrandr (or xdpyinfo), then rerun this installer.\n' >&2
    printf 'Common package names: Debian/Ubuntu: ffmpeg xdotool openssl python3-tk python3-qrcode python3-gi python3-cairo gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav x11-xserver-utils; Fedora: ffmpeg xdotool openssl python3-tkinter python3-qrcode python3-gobject gtk3 gstreamer1 gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugins-bad gstreamer1-libav xrandr; Arch: ffmpeg xdotool openssl tk python-qrcode python-gobject gtk3 gstreamer gst-plugins-base gst-plugins-good gst-plugins-bad gst-libav xorg-xrandr.\n' >&2
    exit 1
fi

if [[ "${XDG_SESSION_TYPE:-}" == wayland ]]; then
    printf 'Warning: recording requires an X11 desktop session; the current session is Wayland.\n' >&2
fi

commands=(
    "record-toggle:record-toggle.sh"
    "record-toggleclear:record-toggleclear.sh"
    "adb-cam:adb-cam.sh"
    "cam:adb-cam.sh"
)
files=(
    record-toggle.sh
    record-toggleclear.sh
    rec-bar.py
    rec-controls.py
    rec-panel.py
    rec-ui.py
    rec-dialog.py
    circle-cam.py
    phone-camera-bridge.py
    phone-audio.py
    pc-credentials.py
    pc_pairing_qr.py
    pc_login_service.py
    pc_location.py
    pc_remote.py
    phone-file-manager.py
    phone-install.py
    phone-mirror.py
    ui_branding.py
    mirror-viewer.py
    mirror_viewer.py
    cam-rec-mirror.svg
    adb-cam.sh
    uninstall.sh
)

for entry in "${commands[@]}"; do
    name=${entry%%:*}
    source=${entry#*:}
    link="$BIN_DIR/$name"
    if [[ -e "$link" || -L "$link" ]]; then
        if [[ ! -L "$link" ]] || [[ "$(readlink -f -- "$link" 2>/dev/null || true)" != "$DATA_DIR/$source" ]]; then
            printf 'Refusing to replace existing command: %s\n' "$link" >&2
            exit 1
        fi
    fi
done

install -d -m 755 "$BIN_DIR" "$DATA_DIR"
for file in "${files[@]}"; do
    install -m 755 "$SOURCE_DIR/$file" "$DATA_DIR/$file"
done
if [[ -f "$SOURCE_DIR/direct-mirror.apk" ]]; then
    install -m 644 "$SOURCE_DIR/direct-mirror.apk" "$DATA_DIR/direct-mirror.apk"
fi

for entry in "${commands[@]}"; do
    name=${entry%%:*}
    source=${entry#*:}
    ln -sfn "$DATA_DIR/$source" "$BIN_DIR/$name"
done

APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
install -d -m 755 "$APPLICATIONS_DIR"
cat > "$APPLICATIONS_DIR/cam-rec.desktop" <<EOF
[Desktop Entry]
Name=AL-LINK
Comment=Record the Linux desktop and optionally show a camera
Exec=$BIN_DIR/record-toggle start
Icon=media-record
Terminal=false
Type=Application
Categories=AudioVideo;Recorder;
Actions=start;pause;stop;rotate;layout;controls;

[Desktop Action start]
Name=Start Recording
Exec=$BIN_DIR/record-toggle start

[Desktop Action pause]
Name=Pause or Resume
Exec=$BIN_DIR/record-toggle pause

[Desktop Action stop]
Name=Stop Recording
Exec=$BIN_DIR/record-toggle stop

[Desktop Action rotate]
Name=Rotate Camera
Exec=$BIN_DIR/record-toggle rotate

[Desktop Action layout]
Name=Switch Camera Layout
Exec=$BIN_DIR/record-toggle layout

[Desktop Action controls]
Name=Show Controls
Exec=$DATA_DIR/rec-controls.py
EOF
chmod 755 "$APPLICATIONS_DIR/cam-rec.desktop"
cat > "$APPLICATIONS_DIR/cam-rec-phone-files.desktop" <<EOF
[Desktop Entry]
Name=AL-LINK Phone Files
Comment=Browse and transfer files on a connected Android phone
Exec=$BIN_DIR/adb-cam files
Icon=system-file-manager
Terminal=false
Type=Application
Categories=Utility;FileManager;
EOF
chmod 755 "$APPLICATIONS_DIR/cam-rec-phone-files.desktop"

if command -v xfconf-query >/dev/null 2>&1; then
    key="<Primary><Shift>R"
    xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -n -t string -s "$DATA_DIR/record-toggle.sh start" >/dev/null 2>&1 \
        || xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -s "$DATA_DIR/record-toggle.sh start" >/dev/null 2>&1
    key="<Primary><Shift>D"
    property="/commands/custom/$key"
    existing=$(xfconf-query -c xfce4-keyboard-shortcuts -p "$property" 2>/dev/null || true)
    if [[ -z "$existing" || "$existing" == "$DATA_DIR/rec-controls.py" ]]; then
        xfconf-query -c xfce4-keyboard-shortcuts -p "$property" -n -t string -s "$DATA_DIR/rec-controls.py" >/dev/null 2>&1 \
            || xfconf-query -c xfce4-keyboard-shortcuts -p "$property" -s "$DATA_DIR/rec-controls.py" >/dev/null 2>&1
    else
        printf 'Shortcut Ctrl+Shift+D is already assigned; control panel shortcut was not changed.\n' >&2
    fi
fi

printf 'Installed commands in %s\n' "$BIN_DIR"
if [[ ":${PATH:-}:" != *":$BIN_DIR:"* ]]; then
    printf 'Add this to your shell startup file, then open a new terminal:\n'
    printf '  export PATH="%s:$PATH"\n' "$BIN_DIR"
fi
printf 'Start recording with: record-toggle start\n'