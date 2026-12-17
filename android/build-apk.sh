#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$SCRIPT_DIR"
./gradlew assembleProductionDebug
APK="$SCRIPT_DIR/app/build/outputs/apk/production/debug/app-production-debug.apk"
install -m 644 "$APK" "$SCRIPT_DIR/../direct-mirror.apk"
printf 'Built Android 10+ app: %s\n' "$SCRIPT_DIR/../direct-mirror.apk"

CAM_REC_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/cam-rec"
RECEIVER_APK="$CAM_REC_DATA_DIR/direct-mirror.apk"
if [[ -d "$CAM_REC_DATA_DIR" ]]; then
    temporary_apk=$(mktemp "$CAM_REC_DATA_DIR/.direct-mirror.apk.XXXXXX")
    cleanup_temporary_apk() {
        if [[ -n "$temporary_apk" ]]; then
            rm -f -- "$temporary_apk"
        fi
    }
    trap cleanup_temporary_apk EXIT
    install -m 644 "$APK" "$temporary_apk"
    mv -f "$temporary_apk" "$RECEIVER_APK"
    temporary_apk=""
    printf 'Updated PC receiver APK: %s\n' "$RECEIVER_APK"
fi