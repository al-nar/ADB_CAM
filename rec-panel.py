#!/usr/bin/env python3

import html
import os
import shlex
import sys
import time


RUN_DIR = os.path.join(
    os.environ.get("XDG_RUNTIME_DIR", "/tmp"), f"screen_rec_{os.getuid()}"
)

SESSION_FILE = os.path.join(RUN_DIR, "session")
PAUSE_FILE = os.path.join(RUN_DIR, "paused")
TIME_FILE = os.path.join(RUN_DIR, "bar_time")


def emit_timer(script):
    if not os.path.exists(SESSION_FILE):
        if script:
            command = html.escape(shlex.quote(script) + " start", quote=False)
            print(
                f"<icon>media-record</icon><iconclick>{command}</iconclick>"
                "<tool>Start screen recording</tool>"
            )
        return
    try:
        with open(TIME_FILE, encoding="utf-8") as state:
            elapsed_text, started_text = state.read().split()
        elapsed = int(elapsed_text)
        started = int(started_text)
    except (OSError, ValueError):
        return
    if started:
        elapsed += max(0, int(time.time()) - started)
    elapsed = max(0, elapsed)
    hours, remainder = divmod(elapsed, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        display = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    else:
        display = f"{minutes:02d}:{seconds:02d}"
    print(f"<txt>{display}</txt><tool>Recording time</tool>")


def emit_control(mode, script):
    if not os.path.exists(SESSION_FILE) or not script:
        return
    if mode == "pause":
        paused = os.path.exists(PAUSE_FILE)
        icon = "media-playback-start" if paused else "media-playback-pause"
        tooltip = "Resume recording" if paused else "Pause recording"
    else:
        icon = "media-playback-stop"
        tooltip = "Stop recording"
    command = html.escape(shlex.quote(script) + " " + mode, quote=False)
    print(
        f"<icon>{icon}</icon><iconclick>{command}</iconclick>"
        f"<tool>{tooltip}</tool>"
    )


def main():
    if len(sys.argv) < 2:
        return 2
    mode = sys.argv[1]
    if mode == "timer":
        emit_timer(sys.argv[2] if len(sys.argv) > 2 else "")
        return 0
    if mode in {"pause", "stop"}:
        emit_control(mode, sys.argv[2] if len(sys.argv) > 2 else "")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())