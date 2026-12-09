#!/bin/sh
set -eu

SHORTCUT='<Primary><Shift>R'
PROPERTY="/commands/custom/$SHORTCUT"
COMMAND='/usr/lib/cam-rec/record-toggle.sh start'
PREVIOUS_COMMAND="${XDG_DATA_HOME:-$HOME/.local/share}/cam-rec/record-toggle.sh start"

if ! command -v xfconf-query >/dev/null 2>&1; then
    echo "XFCE settings are unavailable; Ctrl+Shift+R was not configured." >&2
    exit 1
fi

current=$(xfconf-query -c xfce4-keyboard-shortcuts -p "$PROPERTY" 2>/dev/null || true)
if [ "$current" = "$COMMAND" ]; then
    echo "Ctrl+Shift+R is already configured to start CAM_REC."
    exit 0
fi
if [ "$current" = "$PREVIOUS_COMMAND" ]; then
    if xfconf-query -c xfce4-keyboard-shortcuts -p "$PROPERTY" -s "$COMMAND" 2>/dev/null; then
        echo "Updated Ctrl+Shift+R to start the installed CAM_REC recorder."
        exit 0
    fi
    echo "Could not update the existing CAM_REC shortcut." >&2
    exit 1
fi
if [ -n "$current" ]; then
    echo "Ctrl+Shift+R is already assigned to another command; leaving it unchanged." >&2
    exit 1
fi

if ! xfconf-query -c xfce4-keyboard-shortcuts -p "$PROPERTY" \
    -n -t string -s "$COMMAND" 2>/dev/null; then
    echo "Could not configure Ctrl+Shift+R in XFCE." >&2
    exit 1
fi
echo "Configured Ctrl+Shift+R to start CAM_REC recording."
