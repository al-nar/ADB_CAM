#!/usr/bin/env python3

import os
import subprocess
import time
import tkinter as tk
from tkinter import ttk


RUN_DIR = os.environ.get("REC_RUN_DIR")
REC_SCRIPT = os.environ.get("REC_SCRIPT")
SESSION_FILE = os.path.join(RUN_DIR, "session") if RUN_DIR else ""
PAUSE_FILE = os.path.join(RUN_DIR, "paused") if RUN_DIR else ""

root = tk.Tk()
root.title("Screen Recording")
root.attributes("-topmost", True)
root.resizable(False, False)

frame = ttk.Frame(root, padding=(10, 7))
frame.pack()
status = ttk.Label(frame, text="Recording", font=("Sans", 10, "bold"))
status.pack(side="left", padx=(0, 12))
timer = ttk.Label(frame, text="00:00")
timer.pack(side="left", padx=(0, 12))

started = time.time()
paused_at = None
paused_total = 0.0


def run_action(action):
    if REC_SCRIPT:
        subprocess.Popen([REC_SCRIPT, action])


def pause_resume():
    run_action("pause")


def stop():
    run_action("stop")
    root.destroy()


pause_button = ttk.Button(frame, text="Pause", command=pause_resume)
pause_button.pack(side="left")
ttk.Button(frame, text="Stop", command=stop).pack(side="left", padx=(6, 0))

root.update_idletasks()
screen_w = root.winfo_screenwidth()
x = screen_w - root.winfo_width() - 24
root.geometry(f"+{x}+24")


def update():
    global paused_at, paused_total
    paused = bool(PAUSE_FILE and os.path.exists(PAUSE_FILE))
    if paused:
        if paused_at is None:
            paused_at = time.time()
        elapsed = paused_at - started - paused_total
        status.configure(text="Paused")
        pause_button.configure(text="Resume")
    else:
        if paused_at is not None:
            paused_total += time.time() - paused_at
            paused_at = None
        elapsed = time.time() - started - paused_total
        status.configure(text="Recording")
        pause_button.configure(text="Pause")

    elapsed = max(0, int(elapsed))
    minutes, seconds = divmod(elapsed, 60)
    timer.configure(text=f"{minutes:02d}:{seconds:02d}")
    if SESSION_FILE and not os.path.exists(SESSION_FILE):
        root.destroy()
        return
    root.after(500, update)


root.protocol("WM_DELETE_WINDOW", stop)
root.after(500, update)
root.mainloop()