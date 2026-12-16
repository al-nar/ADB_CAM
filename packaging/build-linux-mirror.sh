#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
OUTPUT_DIR=${1:-"$ROOT_DIR/build/share"}
WORK_DIR="$ROOT_DIR/build/pyinstaller-linux"

if ! command -v python3 >/dev/null 2>&1 || ! python3 -m PyInstaller --version >/dev/null 2>&1; then
    printf 'Python 3 and PyInstaller are required to build the Linux mirror package.\n' >&2
    exit 1
fi
if ! python3 -c 'import qrcode' >/dev/null 2>&1; then
    printf 'The Python qrcode package is required; install python3-qrcode and retry.\n' >&2
    exit 1
fi

mkdir -p "$OUTPUT_DIR"
rm -rf "$OUTPUT_DIR/CAM_REC-Mirror"
rm -f "$OUTPUT_DIR/AL-LINK-Linux-Phone-Mirror-x86_64.tar.gz"
python3 -m PyInstaller \
    --clean \
    --noconfirm \
    --distpath "$OUTPUT_DIR" \
    --workpath "$WORK_DIR" \
    "$ROOT_DIR/packaging/CAM_REC-Mirror.spec"

cat > "$OUTPUT_DIR/AL-LINK-Mirror-Linux-README.txt" <<'EOF'
AL-LINK Direct Phone Mirror (Linux x86_64)

Run ./CAM_REC-Mirror from a terminal. The receiver prints setup QR codes for
same-network and Tailscale addresses. Scan one in AL-LINK Home to fill the
connection details, then confirm. Manual entry remains available, including
the five-letter PC fingerprint code. Screen sharing starts only after you tap
Start mirroring and approve Android's prompt. Keep this folder together; the
executable uses files in _internal.

The Linux screen recorder can also request the phone camera without ADB.
Grant Camera permission and enable desktop camera requests in AL-LINK, keep
the mirror receiver running, and allow inbound TCP port 28746. Android shows
the camera indicator and a stop notification during capture.

On Linux X11, the Android Screen tab can view and control the PC desktop over
TLS on TCP port 28748. The setup QR includes both PINs and the full TLS
fingerprint. Treat it as sensitive and scan only a code shown by a PC you trust.
QR scanning uses Google Play services; manual entry remains available if it is
not installed on the phone.

Debian/Ubuntu runtime packages:
  libgtk-3-0 adwaita-icon-theme gir1.2-gtk-3.0 gir1.2-gstreamer-1.0
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good
  gstreamer1.0-plugins-bad gstreamer1.0-libav xdotool openssl

This package is for Linux x86_64 and does not include project source files.
EOF
install -m 755 "$ROOT_DIR/packaging/install-linux-mirror.sh" "$OUTPUT_DIR/install.sh"
install -m 644 "$ROOT_DIR/cam-rec-mirror.svg" "$OUTPUT_DIR/cam-rec-mirror.svg"

(
    cd "$OUTPUT_DIR"
    tar -czf AL-LINK-Linux-Phone-Mirror-x86_64.tar.gz \
        CAM_REC-Mirror AL-LINK-Mirror-Linux-README.txt install.sh cam-rec-mirror.svg
)
CAM_REC_DESKTOP_VERSION=1.1.29 "$ROOT_DIR/packaging/build-linux-deb.sh"
printf 'Created %s/AL-LINK-Linux-Phone-Mirror-x86_64.tar.gz\n' "$OUTPUT_DIR"
