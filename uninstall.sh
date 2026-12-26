#!/usr/bin/env bash
set -euo pipefail

BIN_DIR="$HOME/.local/bin"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/cam-rec"
APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
RUN_DIR="${XDG_RUNTIME_DIR:-/tmp}/screen_rec_$(id -u)"

if [[ -f "$RUN_DIR/session" ]]; then
    printf 'A recording session is active or needs cleanup. Stop the recording before uninstalling.\n' >&2
    exit 1
fi

remove_shortcut() {
    local key=$1 expected=$2 property="/commands/custom/$1" current
    current=$(xfconf-query -c xfce4-keyboard-shortcuts -p "$property" 2>/dev/null || true)
    if [[ "$current" == "$expected" ]]; then
        if ! xfconf-query -c xfce4-keyboard-shortcuts -p "$property" -r >/dev/null 2>&1; then
            printf 'Could not remove XFCE shortcut %s.\n' "$key" >&2
        fi
    fi
}

if command -v xfconf-query >/dev/null 2>&1; then
    remove_shortcut "<Primary><Shift>R" "$DATA_DIR/record-toggle.sh start"
    remove_shortcut "<Primary><Shift>D" "$DATA_DIR/rec-controls.py"
    remove_shortcut "<Primary><Shift>P" "$DATA_DIR/record-toggle.sh pause"
    remove_shortcut "<Primary><Shift>S" "$DATA_DIR/record-toggle.sh stop"
    remove_shortcut "<Primary><Shift>O" "$DATA_DIR/record-toggle.sh rotate"
    remove_shortcut "<Primary><Shift>X" "$DATA_DIR/record-toggle.sh switch"
    remove_shortcut "<Primary><Shift>F" "$DATA_DIR/record-toggle.sh layout"
    remove_shortcut "<Primary><Shift>Up" "$DATA_DIR/record-toggle.sh zoom in"
    remove_shortcut "<Primary><Shift>Down" "$DATA_DIR/record-toggle.sh zoom out"
fi

for entry in \
    "record-toggle:record-toggle.sh" \
    "record-toggleclear:record-toggleclear.sh" \
    "alink:alink.sh" \
    "adb-cam:alink.sh" \
    "cam:alink.sh" \
    "adb-cam:adb-cam.sh" \
    "cam:adb-cam.sh"
do
    name=${entry%%:*}
    source=${entry#*:}
    link="$BIN_DIR/$name"
    if [[ -L "$link" ]] && [[ "$(readlink -f -- "$link" 2>/dev/null || true)" == "$DATA_DIR/$source" ]]; then
        rm -- "$link"
    elif [[ -e "$link" || -L "$link" ]]; then
        printf 'Leaving unrelated command in place: %s\n' "$link" >&2
    fi
done

desktop_file="$APPLICATIONS_DIR/cam-rec.desktop"
if [[ -f "$desktop_file" ]] \
        && { grep -Fqx "Exec=$BIN_DIR/record-toggle start" "$desktop_file" \
            || grep -Fqx "Exec=/usr/bin/python3 \"$DATA_DIR/rec-controls.py\"" \
                "$desktop_file"; }; then
    rm -- "$desktop_file"
elif [[ -e "$desktop_file" ]]; then
    printf 'Leaving modified desktop entry in place: %s\n' "$desktop_file" >&2
fi
phone_files_desktop="$APPLICATIONS_DIR/cam-rec-phone-files.desktop"
if [[ -f "$phone_files_desktop" ]] && grep -Fqx "Exec=$BIN_DIR/adb-cam files" "$phone_files_desktop"; then
    rm -- "$phone_files_desktop"
elif [[ -e "$phone_files_desktop" ]]; then
    printf 'Leaving modified desktop entry in place: %s\n' "$phone_files_desktop" >&2
fi
mirror_desktop="$APPLICATIONS_DIR/cam-rec-mirror.desktop"
if [[ -f "$mirror_desktop" ]] \
        && grep -Fq 'Exec="' "$mirror_desktop" \
        && grep -Fq '/CAM_REC-Mirror"' "$mirror_desktop"; then
    rm -- "$mirror_desktop"
elif [[ -e "$mirror_desktop" ]]; then
    printf 'Leaving modified desktop entry in place: %s\n' "$mirror_desktop" >&2
fi

for file in \
    record-toggle.sh \
    record-toggleclear.sh \
    alink.sh \
    adb-cam.sh \
    rec-bar.py \
    rec-controls.py \
    rec-panel.py \
    rec-ui.py \
    rec-dialog.py \
    circle-cam.py \
    phone-camera-bridge.py \
    phone-audio.py \
    pc-credentials.py \
    pc_location.py \
    phone-file-manager.py \
    phone-install.py \
    phone-mirror.py \
    mirror-viewer.py \
    direct-mirror.apk \
    uninstall.sh
do
    if [[ -f "$DATA_DIR/$file" ]]; then
        rm -- "$DATA_DIR/$file"
    fi
done
if [[ -d "$DATA_DIR" ]] && ! rmdir "$DATA_DIR" 2>/dev/null; then
    printf 'Preserving non-empty application data directory: %s\n' "$DATA_DIR" >&2
fi

printf 'CAM_REC commands, desktop entry, and installed scripts have been removed.\n'
printf 'Recordings in %s were not removed.\n' "${REC_OUT_DIR:-$HOME/Videos}"
