#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$SCRIPT_DIR"
./gradlew assembleStagingDebug

APK="$SCRIPT_DIR/app/build/outputs/apk/staging/debug/app-staging-debug.apk"
if [[ ! -f "$APK" ]]; then
    printf 'Test APK build did not produce the expected file: %s\n' "$APK" >&2
    exit 1
fi

OUTPUT="$SCRIPT_DIR/../testapk.apk"
install -m 644 "$APK" "$OUTPUT"
printf 'Built separate test app: %s\n' "$OUTPUT"
printf 'Package ID: org.camrec.directmirror.testapk\n'
printf 'Install beside the existing app with: adb install "%s"\n' "$OUTPUT"
