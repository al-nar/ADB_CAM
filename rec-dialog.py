#!/usr/bin/env python3

import sys
import tkinter as tk
from tkinter import ttk


def entry_dialog(title, text, cancel_label, ok_label, default=""):
    root = tk.Tk()
    root.title(title)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    root.geometry("480x145")
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=text, wraplength=448).pack(fill="x", pady=(0, 10))
    value = tk.StringVar(value=default)
    field = ttk.Entry(frame, textvariable=value)
    field.pack(fill="x")
    field.focus_set()
    field.selection_range(0, tk.END)

    result = {"cancelled": True}

    def cancel():
        root.destroy()

    def accept(event=None):
        result["cancelled"] = False
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(14, 0))
    ttk.Button(buttons, text=cancel_label, command=cancel).pack(side="right", padx=(6, 0))
    ttk.Button(buttons, text=ok_label, command=accept).pack(side="right")
    root.bind("<Escape>", lambda event: cancel())
    field.bind("<Return>", accept)
    root.mainloop()
    if not result["cancelled"]:
        print(value.get().strip())
        return 0
    return 1


def list_dialog(title, text, cancel_label, choices):
    root = tk.Tk()
    root.title(title)
    root.attributes("-topmost", True)
    root.geometry("700x380")
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=text, wraplength=660).pack(fill="x", pady=(0, 10))

    selected = tk.StringVar(value=choices[0][0] if choices else "")
    listbox = tk.Listbox(frame, height=12, exportselection=False)
    for option_id, label in choices:
        listbox.insert("end", label)
    if choices:
        listbox.selection_set(0)
        listbox.activate(0)
    listbox.pack(fill="both", expand=True)

    result = {"cancelled": True}

    def cancel():
        root.destroy()

    def accept(event=None):
        try:
            index = listbox.curselection()[0]
        except IndexError:
            return
        selected.set(choices[index][0])
        result["cancelled"] = False
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(12, 0))
    ttk.Button(buttons, text="Select", command=accept).pack(side="right", padx=(6, 0))
    ttk.Button(buttons, text=cancel_label, command=cancel).pack(side="right")
    listbox.bind("<Double-Button-1>", accept)
    listbox.bind("<Return>", accept)
    root.bind("<Escape>", lambda event: cancel())
    root.mainloop()
    if not result["cancelled"]:
        print(selected.get())
        return 0
    return 1


def main():
    if len(sys.argv) < 2:
        return 2
    if sys.argv[1] == "entry":
        if len(sys.argv) < 7:
            return 2
        return entry_dialog(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6])
    if sys.argv[1] == "list":
        if len(sys.argv) < 5:
            return 2
        raw = sys.argv[5:]
        if len(raw) % 2:
            return 2
        choices = [(raw[i], raw[i + 1]) for i in range(0, len(raw), 2)]
        return list_dialog(sys.argv[2], sys.argv[3], sys.argv[4], choices)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())