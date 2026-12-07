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
    *)
        echo "Usage: adb-cam update" >&2
        exit 2
        ;;
esac
