#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd)

ACTION=${1:-}
if [[ "$ACTION" == "cam" ]]; then
    ACTION=${2:-}
fi

case "$ACTION" in
    update)
        exec "$SCRIPT_DIR/record-toggle.sh" update
        ;;
    *)
        echo "Usage: adb-cam update" >&2
        exit 2
        ;;
esac
