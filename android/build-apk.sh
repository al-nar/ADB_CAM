#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$SCRIPT_DIR"
./gradlew assembleDebug
APK="$SCRIPT_DIR/app/build/outputs/apk/debug/app-debug.apk"
install -m 644 "$APK" "$SCRIPT_DIR/../direct-mirror.apk"
printf 'Built Android 10+ app: %s\n' "$SCRIPT_DIR/../direct-mirror.apk"