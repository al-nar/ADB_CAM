#!/usr/bin/env python3

import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox


def make_root():
    root = tk.Tk()
    root.withdraw()
    return root


def confirm_start():
    root = make_root()
    answer = messagebox.askyesno(
        "Start screen recording",
        "Start recording the screen?",
        parent=root,
        icon="question",
    )
    root.destroy()
    return 0 if answer else 1


def confirm_save():
    root = make_root()
    answer = messagebox.askyesnocancel(
        "Screen recording",
        "Save this recording?",
        parent=root,
    )
    root.destroy()
    return 0 if answer is True else 1


def save_dialog():
    root = make_root()
    initial_dir = os.environ.get("REC_OUT_DIR") or os.path.expanduser("~/Videos")
    os.makedirs(initial_dir, exist_ok=True)
    path = filedialog.asksaveasfilename(
        parent=root,
        title="Save screen recording",
        initialdir=initial_dir,
        initialfile="recording.mp4",
        defaultextension=".mp4",
        filetypes=[("MP4 video", "*.mp4"), ("All files", "*.*")],
    )
    root.destroy()
    if path:
        print(path)


def countdown():
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.92)
    root.configure(bg="#202020")
    label = tk.Label(
        root,
        text="",
        font=("Sans", 72, "bold"),
        fg="white",
        bg="#202020",
        width=3,
        height=1,
    )
    label.pack(padx=24, pady=12)
    root.update_idletasks()
    x = (root.winfo_screenwidth() - root.winfo_width()) // 2
    y = (root.winfo_screenheight() - root.winfo_height()) // 2
    root.geometry(f"+{x}+{y}")
    for number in ("3", "2", "1"):
        label.configure(text=number)
        root.update()
        root.after(700)
        root.update()
    root.destroy()


def error(message):
    root = make_root()
    messagebox.showerror("Screen Recorder", message, parent=root)
    root.destroy()


def main():
    if len(sys.argv) < 2:
        return 2
    command = sys.argv[1]
    if command == "confirm_start":
        return confirm_start()
    if command == "confirm_save":
        return confirm_save()
    if command == "save_dialog":
        save_dialog()
        return 0
    if command == "countdown":
        countdown()
        return 0
    if command == "error":
        error(" ".join(sys.argv[2:]))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())