#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd)

ACTION=${1:-}
if [[ "$ACTION" == "cam" ]]; then
    ACTION=${2:-}
fi

notify_update() {
    local title=$1 message=$2
    if command -v notify-send >/dev/null 2>&1; then
        notify-send -t 5000 "$title" "$message" >/dev/null 2>&1 || true
    fi
}

case "$ACTION" in
    update)
        set +e
        "$SCRIPT_DIR/record-toggle.sh" update
        status=$?
        set -e
        if [[ "$status" -ne 0 ]]; then
            notify_update "ADB CAM update" "The update is unavailable or failed. Reinstall the old folder with bash install.sh, then run adb-cam update."
        fi
        exit "$status"
        ;;
    mirror)
        exec "$SCRIPT_DIR/phone-mirror.py" "${@:2}"
        ;;
    devices)
        if ! command -v adb >/dev/null 2>&1; then
            echo "adb is not installed." >&2
            exit 1
        fi
        adb devices -l
        ;;
    files)
        if [[ ! -f "$SCRIPT_DIR/phone-file-manager.py" ]]; then
            echo "CAM_REC phone file manager is not installed." >&2
            exit 1
        fi
        exec python3 "$SCRIPT_DIR/phone-file-manager.py"
        ;;
    connect)
        if [[ -z "${2:-}" || "$2" != *:* ]]; then
            echo "Usage: adb-cam connect IP:PORT" >&2
            exit 2
        fi
        if ! command -v adb >/dev/null 2>&1; then
            echo "adb is not installed." >&2
            exit 1
        fi
        adb connect "$2"
        install -d "${XDG_CONFIG_HOME:-$HOME/.config}/record-toggle"
        printf '%s\n' "$2" > "${XDG_CONFIG_HOME:-$HOME/.config}/record-toggle/phone_addr"
        adb devices -l
        ;;
    *)
        echo "Usage: adb-cam {update|mirror [--port PORT]|files|devices|connect IP:PORT}" >&2
        exit 2
        ;;
esac
