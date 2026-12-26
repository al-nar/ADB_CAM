#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
APP_SOURCE="$SCRIPT_DIR/CAM_REC-Mirror"
INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/cam-rec-mirror"
APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

if [[ ! -x "$APP_SOURCE/CAM_REC-Mirror" ]]; then
    printf 'Run this installer from the extracted AL-LINK Linux mirror folder.\n' >&2
    exit 1
fi

install -d "$INSTALL_DIR" "$APPLICATIONS_DIR"
cp -a "$APP_SOURCE/." "$INSTALL_DIR/"
install -m 644 "$SCRIPT_DIR/cam-rec-mirror.svg" "$INSTALL_DIR/cam-rec-mirror.svg"
DESKTOP_FILE="$APPLICATIONS_DIR/cam-rec.desktop"
LEGACY_DESKTOP="$APPLICATIONS_DIR/cam-rec-mirror.desktop"
if [[ -f "$LEGACY_DESKTOP" ]] \
        && grep -Fq 'Exec="' "$LEGACY_DESKTOP" \
        && grep -Fq '/CAM_REC-Mirror"' "$LEGACY_DESKTOP"; then
    rm -- "$LEGACY_DESKTOP"
fi
if [[ ! -e "$DESKTOP_FILE" ]]; then
    cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Name=AL-LINK
Comment=Mirror and control an Android phone
Exec="$INSTALL_DIR/CAM_REC-Mirror"
Icon=$INSTALL_DIR/cam-rec-mirror.svg
Terminal=true
Type=Application
Categories=AudioVideo;Video;Network;
StartupNotify=true
EOF
    chmod 755 "$DESKTOP_FILE"
fi

printf 'Installed AL-LINK Phone Mirror for this user.\n'
printf 'Launch it from the applications menu or run:\n  "%s/CAM_REC-Mirror"\n' "$INSTALL_DIR"
