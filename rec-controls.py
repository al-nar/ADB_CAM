#!/usr/bin/env python3

import json
import base64
import os
import re
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import zipfile
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from urllib.parse import quote, urlencode, urlparse


WINDOWS = os.name == "nt"
APP_DIRECTORY = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
SCRIPT = APP_DIRECTORY / ("record-toggle.exe" if WINDOWS else "record-toggle.sh")
ADB = shutil.which("adb") or (
    str(APP_DIRECTORY / "platform-tools" / "adb.exe") if WINDOWS else None
)
AAPT = shutil.which("aapt")
if WINDOWS:
    APP_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CAM_REC"
    RUN_DIR = str(APP_DATA / "run")
    STATE_FILE = APP_DATA / "control-state.json"
else:
    RUN_DIR = os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", "/tmp"), f"screen_rec_{os.getuid()}"
    )
    STATE_FILE = Path.home() / ".config" / "cam-rec" / "control-state.json"
SESSION_FILE = os.path.join(RUN_DIR, "session")
PAUSE_FILE = os.path.join(RUN_DIR, "paused")

PHONE_KEYS = (
    ("Home", 3),
    ("Back", 4),
    ("Up", 19),
    ("Down", 20),
    ("Left", 21),
    ("Right", 22),
    ("Volume up", 24),
    ("Volume down", 25),
    ("Power / lock", 26),
    ("L", 40),
    ("Menu", 82),
    ("Notifications", 83),
    ("Search", 84),
    ("Enter", 66),
    ("Backspace", 67),
    ("Escape", 111),
    ("Recent apps", 187),
)

APP_LABEL_OVERRIDES = {
    "com.android.calculator2": "Calculator",
    "com.android.camera2": "Camera",
    "com.android.chrome": "Chrome",
    "com.android.contacts": "Contacts",
    "com.android.deskclock": "Clock",
    "com.android.dialer": "Phone",
    "com.android.documentsui": "Files",
    "com.android.launcher3": "Home",
    "com.android.mms": "Messages",
    "com.android.messaging": "Messages",
    "com.android.settings": "Settings",
    "com.android.systemui": "System UI",
    "com.sh.smart.caller": "Phone",
    "com.google.android.apps.messaging": "Messages",
    "com.android.vending": "Google Play Store",
    "com.google.android.apps.nbu.files": "Files",
    "com.google.android.apps.contacts": "Contacts",
    "com.google.android.apps.dialer": "Phone",
    "com.google.android.apps.maps": "Google Maps",
    "com.google.android.apps.photos": "Google Photos",
    "com.google.android.apps.photosgo": "Gallery",
    "com.google.android.apps.docs": "Google Drive",
    "com.google.android.apps.calendar": "Google Calendar",
    "com.google.android.apps.tachyon": "Google Meet",
    "com.google.android.documentsui": "Files",
    "com.google.android.gm": "Gmail",
    "com.google.android.youtube": "YouTube",
    "com.google.android.googlequicksearchbox": "Google",
    "com.google.android.inputmethod.latin": "Gboard",
    "com.transsion.camera": "Camera",
    "com.transsion.calculator": "Calculator",
    "com.transsion.deskclock": "Clock",
    "com.transsion.notebook": "Notes",
    "com.transsion.soundrecorder": "Sound Recorder",
    "com.instagram.android": "Instagram",
    "com.facebook.katana": "Facebook",
    "com.facebook.orca": "Messenger",
    "com.whatsapp": "WhatsApp",
    "com.spotify.music": "Spotify",
    "com.microsoft.teams": "Microsoft Teams",
}


@dataclass(frozen=True)
class AppChoice:
    label: str
    package: str
    component: str | None = None


ROWS = (
    ("Start recording", ("start",), "Begin screen recording", "Ctrl+Shift+R"),
    ("Pause / resume", ("pause",), "Toggle recording pause", "Ctrl+Shift+P"),
    ("Stop and save", ("stop",), "Finish and save recording", "Ctrl+Shift+S"),
    ("Rotate camera", ("rotate",), "Turn the camera preview", "Ctrl+Shift+O"),
    ("Switch camera", ("switch",), "Change the phone camera", "Ctrl+Shift+X"),
    ("Circle / fullscreen", ("layout",), "Toggle camera layout", "Ctrl+Shift+F"),
    ("Zoom in", ("zoom", "in"), "Enlarge the camera preview", "Ctrl+Shift+Up"),
    ("Zoom out", ("zoom", "out"), "Shrink the camera preview", "Ctrl+Shift+Down"),
    ("Reset zoom", ("zoom", "reset"), "Restore default zoom", "No shortcut"),
)


def launch_detached(command, **kwargs):
    if WINDOWS:
        kwargs.pop("start_new_session", None)
        kwargs.setdefault(
            "creationflags",
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    else:
        kwargs.setdefault("start_new_session", True)
    return subprocess.Popen(command, **kwargs)


def open_local_path(path):
    if WINDOWS:
        os.startfile(path)
    else:
        launch_detached(["xdg-open", str(path)])


class ControlPanel:
    def __init__(self, root):
        self.root = root
        self.state_data = self.load_state()
        stored_favorites = self.state_data.get("favorites", {})
        self.favorites = (
            {str(package): str(label) for package, label in stored_favorites.items()}
            if isinstance(stored_favorites, dict)
            else {}
        )
        stored_transfers = self.state_data.get("transfer_history", [])
        self.transfer_history = (
            [entry for entry in stored_transfers if isinstance(entry, dict)]
            if isinstance(stored_transfers, list)
            else []
        )
        stored_captures = self.state_data.get("capture_history", [])
        self.capture_history = (
            [entry for entry in stored_captures if isinstance(entry, dict)]
            if isinstance(stored_captures, list)
            else []
        )
        self.phone_dimensions = (1080, 2400)
        self._touch_start = None
        self.app_metadata_cache = {}
        self.screen_preview_bounds = (0, 0, 240, 400)
        self.screen_preview_image = None
        root.title("AL-LINK")
        root.resizable(True, True)

        shell = tk.Frame(root)
        shell.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(shell, highlightthickness=0)
        scrollbar = tk.Scrollbar(shell, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.canvas)
        self.content_window = self.canvas.create_window(
            (0, 0), window=self.content, anchor="nw"
        )
        self.content.bind("<Configure>", self.update_scroll_region)
        self.canvas.bind("<Configure>", self.resize_content)
        root.bind_all("<MouseWheel>", self.on_mousewheel, add="+")
        root.bind_all("<Button-4>", self.on_mousewheel, add="+")
        root.bind_all("<Button-5>", self.on_mousewheel, add="+")
        screen_width = root.winfo_screenwidth()
        if screen_width >= 1500:
            phone_key_columns = 10
        elif screen_width >= 1100:
            phone_key_columns = 8
        else:
            phone_key_columns = 4

        tk.Label(
            self.content,
            text="AL-LINK",
            font=("Sans", 16, "bold"),
        ).pack(
            anchor="w", padx=16, pady=(14, 2)
        )
        tk.Label(
            self.content,
            text=(
                "Choose a connected phone to manage apps, files, and device settings."
                if WINDOWS
                else "Click an action, or use its shortcut while recording."
            ),
            fg="#555555",
        ).pack(anchor="w", padx=16, pady=(0, 10))

        if not WINDOWS:
            receiver_row = tk.Frame(self.content)
            receiver_row.pack(fill="x", padx=16, pady=(0, 12))
            tk.Button(
                receiver_row,
                text="Open Phone Mirror receiver",
                command=self.launch_phone_receiver,
            ).pack(side="left")
            tk.Label(
                receiver_row,
                text="Starts the receiver and shows its pairing QR in a terminal.",
                fg="#555555",
                anchor="w",
            ).pack(side="left", padx=8)

        self.actions = {}
        for label, command, description, shortcut in (() if WINDOWS else ROWS):
            row = tk.Frame(self.content)
            row.pack(fill="x", padx=16, pady=3)
            button = tk.Button(
                row,
                text=label,
                width=20,
                command=lambda action=command: self.run_action(action),
            )
            button.pack(side="left")
            tk.Label(row, text=description, anchor="w", width=28).pack(
                side="left", padx=(8, 0)
            )
            tk.Label(row, text=shortcut, fg="#555555").pack(side="right")
            action_name = command[0]
            if len(command) > 1:
                action_name = f"{action_name}-{command[1]}"
            self.actions[action_name] = button

        tk.Label(
            self.content,
            text="Show this panel: Ctrl+Shift+D",
            fg="#555555",
        ).pack(anchor="w", padx=16, pady=(10, 14))

        phone = tk.LabelFrame(self.content, text="Android phone (ADB)")
        phone.pack(fill="x", padx=16, pady=(0, 14))
        self.device_var = tk.StringVar(value="")
        tk.Label(phone, text="Selected phone:").pack(side="left", padx=(8, 2))
        self.device_menu = tk.OptionMenu(phone, self.device_var, "")
        self.device_menu.pack(side="left", padx=8, pady=6)
        tk.Button(phone, text="Refresh phones", command=self.refresh_devices).pack(
            side="left", padx=(0, 8), pady=6
        )
        self.device_status = tk.Label(
            phone, text="Checking for authorized phones...", anchor="w"
        )
        self.device_status.pack(side="left", padx=4, pady=6)
        tk.Label(
            phone,
            text=(
                "If the phone is locked, unlock it on the phone with its normal "
                "PIN, password, or biometrics, then refresh. Never enter the "
                "lock credential here."
            ),
            anchor="w",
            justify="left",
            wraplength=680,
        ).pack(fill="x", padx=10, pady=(0, 8))

        phone_tabs = ttk.Notebook(self.content)
        phone_tabs.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        dashboard_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        keys_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        apps_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        files_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        settings_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        phone_tabs.add(dashboard_tab, text="Dashboard")
        phone_tabs.add(keys_tab, text="Keys & scrolling")
        phone_tabs.add(apps_tab, text="Apps")
        phone_tabs.add(files_tab, text="Files & capture")
        phone_tabs.add(settings_tab, text="Phone settings")
        self.phone_tabs = phone_tabs

        tk.Label(
            dashboard_tab,
            text="Selected phone status",
            font=("TkDefaultFont", 11, "bold"),
            anchor="w",
        ).pack(fill="x")
        self.dashboard_status = tk.Label(
            dashboard_tab, text="Connect an authorized phone to see its status.",
            anchor="w", justify="left",
        )
        self.dashboard_status.pack(fill="x", pady=(4, 8))
        tk.Button(
            dashboard_tab, text="Refresh dashboard", command=self.refresh_dashboard
        ).pack(anchor="w", pady=(0, 12))
        tk.Label(
            dashboard_tab, text="Favorite apps", font=("TkDefaultFont", 11, "bold"),
            anchor="w",
        ).pack(fill="x")
        favorite_row = tk.Frame(dashboard_tab)
        favorite_row.pack(fill="both", expand=True, pady=(4, 0))
        self.favorite_list = tk.Listbox(favorite_row, height=6, exportselection=False)
        favorite_scroll = tk.Scrollbar(
            favorite_row, orient="vertical", command=self.favorite_list.yview
        )
        self.favorite_list.configure(yscrollcommand=favorite_scroll.set)
        self.favorite_list.pack(side="left", fill="both", expand=True)
        favorite_scroll.pack(side="right", fill="y")
        favorite_buttons = tk.Frame(dashboard_tab)
        favorite_buttons.pack(fill="x", pady=(6, 0))
        tk.Button(
            favorite_buttons, text="Open selected favorite",
            command=self.open_favorite,
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            favorite_buttons, text="Remove favorite",
            command=self.remove_favorite,
        ).pack(side="left")
        self.refresh_favorites()

        tk.Label(
            keys_tab,
            text="Send a single button press to the selected phone.",
            anchor="w",
        ).pack(fill="x", pady=(0, 8))
        phone_keys = tk.LabelFrame(keys_tab, text="Phone keys")
        phone_keys.pack(fill="x", pady=(0, 10))
        self.phone_buttons = []
        for index, (label, keycode) in enumerate(PHONE_KEYS):
            button = tk.Button(
                phone_keys,
                text=f"{label} ({keycode})",
                state="disabled",
                command=lambda name=label, code=keycode: self.send_phone_key(
                    name, code
                ),
            )
            button.grid(
                row=index // phone_key_columns,
                column=index % phone_key_columns,
                padx=4,
                pady=4,
                sticky="ew",
            )
            self.phone_buttons.append(button)
        for column in range(phone_key_columns):
            phone_keys.grid_columnconfigure(column, weight=1)

        self.phone_tool_buttons = []
        self.add_phone_actions(
            keys_tab,
            "Scroll the current phone screen",
            (("Scroll up", self.scroll_up), ("Scroll down", self.scroll_down)),
        )
        touch_frame = tk.LabelFrame(keys_tab, text="Tap or swipe phone screen")
        touch_frame.pack(pady=(10, 0))
        self.touch_canvas = tk.Canvas(
            touch_frame, width=240, height=400, background="#20242b",
            highlightthickness=1, highlightbackground="#777777",
        )
        self.touch_canvas.pack(padx=8, pady=8)
        self.touch_canvas.create_text(
            120, 200, text="Click or drag here", fill="white",
            font=("TkDefaultFont", 11),
        )
        self.touch_canvas.bind("<ButtonPress-1>", self.touch_start)
        self.touch_canvas.bind("<ButtonRelease-1>", self.touch_end)
        tk.Label(
            touch_frame,
            text="Coordinates are scaled to the selected phone's screen.",
            fg="#555555",
        ).pack(padx=8, pady=(0, 8))
        tk.Button(
            touch_frame, text="Refresh phone screen preview",
            command=self.refresh_screen_preview,
        ).pack(padx=8, pady=(0, 8))
        self.add_phone_actions(
            apps_tab,
            "Search installed apps by name. To install an APK, open folders in "
            "the file picker or choose All files to browse any location.",
            (
                ("Open app", self.open_app),
                ("Force-stop app", self.force_stop_app),
                ("Uninstall app", self.uninstall_app),
                ("Install APK from computer", self.install_apk),
            ),
        )
        self.add_phone_actions(
            files_tab,
            "Browse phone and computer folders; select individual files or folders.",
            (
                ("Browse phone files", self.browse_phone_files),
                ("Send file or folder to phone", self.push_file),
                ("Pull file or folder from phone", self.pull_file),
                ("Open phone file", self.open_phone_file),
                ("Save phone screenshot", self.take_screenshot),
            ),
        )
        self.transfer_progress = ttk.Progressbar(
            files_tab, orient="horizontal", mode="determinate", maximum=100,
        )
        self.transfer_progress.pack(fill="x", pady=(8, 2))
        self.transfer_status = tk.Label(
            files_tab, text="Transfer history and saved captures appear below.",
            anchor="w", justify="left",
        )
        self.transfer_status.pack(fill="x", pady=(0, 4))
        tk.Label(files_tab, text="Recent transfers and captures", anchor="w").pack(
            fill="x", pady=(4, 2)
        )
        history_row = tk.Frame(files_tab)
        history_row.pack(fill="both", expand=True)
        self.history_list = tk.Listbox(history_row, height=5, exportselection=False)
        history_scroll = tk.Scrollbar(
            history_row, orient="vertical", command=self.history_list.yview
        )
        self.history_list.configure(yscrollcommand=history_scroll.set)
        self.history_list.pack(side="left", fill="both", expand=True)
        history_scroll.pack(side="right", fill="y")
        tk.Button(
            files_tab, text="Open selected local file", command=self.open_history_file
        ).pack(anchor="w", pady=(4, 0))
        self.refresh_history()
        self.screen_record_button = tk.Button(
            files_tab,
            text="Start phone screen recording",
            state="disabled",
            command=self.toggle_screen_recording,
        )
        self.screen_record_button.pack(fill="x", pady=(12, 4))
        self.add_phone_actions(
            settings_tab,
            "Control the selected phone. Some actions ask for confirmation.",
            (
                ("Launch scrcpy screen mirror", self.launch_scrcpy),
                ("Open notifications", lambda: self.send_phone_key("Notifications", 83)),
                ("Open Quick Settings", lambda: self.send_phone_key("Quick Settings", 176)),
                ("Open Android Settings", self.open_settings),
                ("Lock phone", self.lock_screen),
                ("Wake screen (unlock on phone)", self.wake_screen),
                ("Brightness up", lambda: self.adjust_brightness(25)),
                ("Brightness down", lambda: self.adjust_brightness(-25)),
                ("Toggle portrait / landscape", self.rotate_display),
                ("Open web address", self.open_url),
                ("Type text on phone", self.type_text),
                ("Send PC clipboard text", self.send_clipboard),
                ("Reboot phone", self.reboot_phone),
                ("Reboot to recovery", self.reboot_to_recovery),
                ("Show phone information", self.show_device_info),
            ),
        )
        self.brightness_value = tk.DoubleVar(value=128)
        tk.Label(settings_tab, text="Screen brightness (manual)", anchor="w").pack(
            fill="x", pady=(10, 0)
        )
        self.brightness_scale = ttk.Scale(
            settings_tab, from_=0, to=255, variable=self.brightness_value,
            command=self.update_brightness_label,
        )
        self.brightness_scale.pack(fill="x", pady=(2, 0))
        self.brightness_scale.bind("<ButtonRelease-1>", self.apply_brightness_scale)
        self.brightness_label = tk.Label(settings_tab, text="128 / 255", anchor="w")
        self.brightness_label.pack(fill="x", pady=(0, 8))
        self.volume_value = tk.DoubleVar(value=7)
        tk.Label(settings_tab, text="Media volume", anchor="w").pack(fill="x")
        self.volume_scale = ttk.Scale(
            settings_tab, from_=0, to=15, variable=self.volume_value,
            command=self.update_volume_label,
        )
        self.volume_scale.pack(fill="x", pady=(2, 0))
        self.volume_scale.bind("<ButtonRelease-1>", self.apply_volume_scale)
        self.volume_label = tk.Label(settings_tab, text="7 / 15", anchor="w")
        self.volume_label.pack(fill="x", pady=(0, 8))

        self.phone_action_status = tk.Label(
            self.content,
            text="Connect and authorize your phone to enable the phone controls.",
            anchor="w",
            justify="left",
            wraplength=760,
        )
        self.phone_action_status.pack(fill="x", padx=16, pady=(0, 4))
        tk.Label(
            self.content,
            text="Only actions you click are sent to the selected, authorized phone.",
            fg="#555555",
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 10))
        self.fit_initial_window()
        self.devices = []
        self.screen_record = None
        self.root.after(100, self.refresh_devices)
        self.refresh()
        self.root.protocol("WM_DELETE_WINDOW", self.close_panel)

    def add_phone_actions(self, parent, description, actions):
        tk.Label(parent, text=description, anchor="w", justify="left").pack(
            fill="x", pady=(0, 10)
        )
        grid = tk.Frame(parent)
        grid.pack(fill="x", anchor="n")
        columns = 2 if len(actions) > 4 else max(1, len(actions))
        for index, (label, callback) in enumerate(actions):
            button = tk.Button(
                grid,
                text=label,
                state="disabled",
                command=callback,
                padx=8,
                pady=6,
            )
            button.grid(
                row=index // columns,
                column=index % columns,
                padx=4,
                pady=4,
                sticky="ew",
            )
            self.phone_tool_buttons.append(button)
        for column in range(columns):
            grid.grid_columnconfigure(column, weight=1)

    def load_state(self):
        if not STATE_FILE.exists():
            return {}
        try:
            with STATE_FILE.open(encoding="utf-8") as state_file:
                state = json.load(state_file)
        except (OSError, json.JSONDecodeError) as error:
            messagebox.showwarning(
                "AL-LINK controls",
                f"Could not load saved favorites/history:\n{error}",
                parent=self.root,
            )
            return {}
        return state if isinstance(state, dict) else {}

    def save_state(self):
        self.state_data["favorites"] = self.favorites
        self.state_data["transfer_history"] = self.transfer_history[-100:]
        self.state_data["capture_history"] = self.capture_history[-100:]
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = STATE_FILE.with_suffix(".tmp")
            with temporary_path.open("w", encoding="utf-8") as state_file:
                json.dump(self.state_data, state_file, indent=2)
            temporary_path.replace(STATE_FILE)
        except OSError as error:
            messagebox.showerror(
                "AL-LINK controls",
                f"Could not save favorites/history:\n{error}",
                parent=self.root,
            )

    def refresh_favorites(self):
        self.favorite_entries = sorted(
            self.favorites.items(), key=lambda item: item[1].casefold()
        )
        self.favorite_list.delete(0, "end")
        for package, label in self.favorite_entries:
            self.favorite_list.insert("end", f"{label}  ({package})")

    def toggle_favorite(self, app):
        if app.package in self.favorites:
            del self.favorites[app.package]
        else:
            self.favorites[app.package] = app.label.removesuffix(" (system)")
        self.save_state()
        self.refresh_favorites()

    def open_favorite(self):
        selection = self.favorite_list.curselection()
        if not selection:
            return
        serial = self.selected_phone()
        if not serial:
            return
        package, label = self.favorite_entries[selection[0]]
        try:
            app = next(
                app for app in self.list_launchable_apps(serial)
                if app.package == package
            )
            result = self.run_adb(
                serial, "shell", "am", "start", "-W", "-n", app.component,
                timeout=15,
            )
            output = f"{result.stdout}\n{result.stderr}"
            if re.search(
                r"(?im)^\s*(?:Error:|Exception:)|Error type \d+|unable to resolve|does not exist",
                output,
            ):
                raise RuntimeError(output.strip())
        except StopIteration:
            self.phone_action_status.configure(
                text=f"{label} is no longer launchable on this phone."
            )
        except (
            OSError, RuntimeError, subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error(f"Open {label}", error)
        else:
            self.phone_action_status.configure(text=f"Opened favorite {label}.")

    def remove_favorite(self):
        selection = self.favorite_list.curselection()
        if not selection:
            return
        package = self.favorite_entries[selection[0]][0]
        del self.favorites[package]
        self.save_state()
        self.refresh_favorites()

    def add_history_entry(self, kind, path, details):
        entry = {
            "kind": kind,
            "path": str(path),
            "details": details,
            "time": time.strftime("%Y-%m-%d %H:%M"),
        }
        target = self.capture_history if kind in {"screenshot", "recording"} else self.transfer_history
        target.append(entry)
        self.save_state()
        self.refresh_history()

    def refresh_history(self):
        if not hasattr(self, "history_list"):
            return
        self.history_entries = sorted(
            self.transfer_history + self.capture_history,
            key=lambda item: item.get("time", ""),
            reverse=True,
        )
        self.history_list.delete(0, "end")
        for entry in self.history_entries:
            self.history_list.insert(
                "end",
                f"{entry.get('time', '')}  [{entry.get('kind', 'file')}] "
                f"{Path(entry.get('path', '')).name}",
            )

    def open_history_file(self):
        selection = self.history_list.curselection()
        if not selection:
            return
        path = Path(self.history_entries[selection[0]].get("path", ""))
        if not path.is_file():
            messagebox.showerror(
                "Open saved file", f"File is no longer available:\n{path}",
                parent=self.root,
            )
            return
        try:
            open_local_path(path)
        except OSError as error:
            messagebox.showerror(
                "Open saved file", f"Could not open {path}:\n{error}",
                parent=self.root,
            )

    def update_brightness_label(self, value):
        value = round(float(value))
        self.brightness_label.configure(text=f"{value} / 255")

    def apply_brightness_scale(self, _event=None):
        serial = self.selected_phone()
        if not serial:
            return
        value = round(self.brightness_value.get())
        try:
            mode = self.run_adb(
                serial, "shell", "settings", "get", "system",
                "screen_brightness_mode",
            ).stdout.strip()
            if mode == "1" and not messagebox.askyesno(
                "Switch to manual brightness?",
                "This slider needs manual brightness. Turn off automatic brightness?",
                parent=self.root,
            ):
                return
            if mode == "1":
                self.run_adb(
                    serial, "shell", "settings", "put", "system",
                    "screen_brightness_mode", "0",
                )
            self.run_adb(
                serial, "shell", "settings", "put", "system",
                "screen_brightness", str(value),
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Set brightness", error)
        else:
            self.phone_action_status.configure(text=f"Brightness set to {value}/255.")

    def update_volume_label(self, value):
        value = round(float(value))
        maximum = round(float(self.volume_scale.cget("to")))
        self.volume_label.configure(text=f"{value} / {maximum}")

    def apply_volume_scale(self, _event=None):
        serial = self.selected_phone()
        if not serial:
            return
        value = round(self.volume_value.get())
        maximum = round(float(self.volume_scale.cget("to")))
        try:
            result = self.run_adb(
                serial, "shell", "cmd", "media_session", "volume",
                "--stream", "3", "--set", str(value), timeout=12,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Set media volume", error)
        else:
            self.phone_action_status.configure(
                text=result.stdout.strip() or f"Media volume set to {value}/{maximum}."
            )

    def touch_start(self, event):
        left, top, width, height = self.screen_preview_bounds
        if not (left <= event.x <= left + width and top <= event.y <= top + height):
            self._touch_start = None
            return
        self._touch_start = (event.x, event.y)

    def touch_end(self, event):
        start = self._touch_start
        self._touch_start = None
        if start is None:
            return
        left, top, width, height = self.screen_preview_bounds
        if width <= 0 or height <= 0:
            return
        screen_width, screen_height = self.phone_dimensions
        start_x = max(
            0, min(screen_width - 1, round((start[0] - left) * screen_width / width))
        )
        start_y = max(
            0, min(screen_height - 1, round((start[1] - top) * screen_height / height))
        )
        end_x = max(
            0, min(screen_width - 1, round((event.x - left) * screen_width / width))
        )
        end_y = max(
            0, min(screen_height - 1, round((event.y - top) * screen_height / height))
        )
        try:
            serial = self.selected_phone()
            if not serial:
                return
            if abs(end_x - start_x) + abs(end_y - start_y) < 18:
                self.run_adb(
                    serial, "shell", "input", "tap", str(end_x), str(end_y), timeout=8
                )
                action = f"Tapped ({end_x}, {end_y})"
            else:
                self.run_adb(
                    serial, "shell", "input", "swipe", str(start_x), str(start_y),
                    str(end_x), str(end_y), "350", timeout=8,
                )
                action = f"Swiped ({start_x}, {start_y}) to ({end_x}, {end_y})"
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Touch screen", error)
        else:
            self.phone_action_status.configure(text=f"{action} on {serial}.")
            self.touch_canvas.delete("touch-marker")
            self.touch_canvas.create_oval(
                left + end_x * width / screen_width - 5,
                top + end_y * height / screen_height - 5,
                left + end_x * width / screen_width + 5,
                top + end_y * height / screen_height + 5,
                outline="#63d471", width=2, tags="touch-marker",
            )

    def refresh_screen_preview(self):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            result = subprocess.run(
                [ADB, "-s", serial, "exec-out", "screencap", "-p"],
                check=True, capture_output=True, timeout=15,
            )
            image = tk.PhotoImage(data=base64.b64encode(result.stdout).decode("ascii"))
        except (OSError, tk.TclError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Refresh screen preview", error)
            return
        screen_width, screen_height = image.width(), image.height()
        if screen_width <= 0 or screen_height <= 0:
            self.phone_action_status.configure(text="Phone returned an empty screen image.")
            return
        scale = max(
            1, (screen_width + 239) // 240, (screen_height + 399) // 400
        )
        image = image.subsample(scale, scale)
        shown_width, shown_height = image.width(), image.height()
        left = (240 - shown_width) // 2
        top = (400 - shown_height) // 2
        self.screen_preview_bounds = (left, top, shown_width, shown_height)
        self.phone_dimensions = (screen_width, screen_height)
        self.touch_canvas.delete("screen-preview")
        self.touch_canvas.delete("touch-marker")
        self.touch_canvas.create_image(
            120, 200, image=image, tags="screen-preview"
        )
        self.screen_preview_image = image
        self.phone_action_status.configure(
            text=f"Screen preview refreshed from {serial} ({screen_width}x{screen_height})."
        )

    def fit_initial_window(self):
        self.root.update_idletasks()
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(max(self.content.winfo_reqwidth() + 24, 560), screen_width - 48, 1440)
        height = min(max(self.content.winfo_reqheight(), 360), screen_height - 96, 900)
        x = max(0, (screen_width - width) // 2)
        y = max(0, (screen_height - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def update_scroll_region(self, event):
        self.canvas.configure(scrollregion=(0, 0, event.width, event.height))

    def resize_content(self, event):
        self.canvas.itemconfigure(self.content_window, width=event.width)

    def on_mousewheel(self, event):
        widget = self.root.winfo_containing(event.x_root, event.y_root)
        while widget is not None and widget is not self.root:
            if widget is self.content:
                if event.num == 4:
                    self.canvas.yview_scroll(-3, "units")
                elif event.num == 5:
                    self.canvas.yview_scroll(3, "units")
                else:
                    delta = event.delta
                    units = -1 if delta > 0 else 1
                    if abs(delta) >= 120:
                        units *= max(1, abs(delta) // 120)
                    self.canvas.yview_scroll(units * 3, "units")
                return "break"
            widget = widget.master
        return None

    def run_action(self, command):
        try:
            if WINDOWS:
                raise OSError("Recording controls are available from the AL-LINK app.")
            launch_detached([str(SCRIPT), *command])
        except OSError as error:
            messagebox.showerror(
                "AL-LINK controls",
                f"Could not run {command[0]}:\n{error}",
                parent=self.root,
            )
        self.root.after(250, self.refresh)

    def launch_phone_receiver(self):
        receiver = APP_DIRECTORY / "phone-mirror.py"
        if not receiver.is_file():
            messagebox.showerror(
                "AL-LINK",
                f"Phone Mirror receiver was not found:\n{receiver}",
                parent=self.root,
            )
            return
        terminal = next(
            (
                path for name in (
                    "x-terminal-emulator", "gnome-terminal",
                    "xfce4-terminal", "konsole", "xterm",
                )
                if (path := shutil.which(name))
            ),
            None,
        )
        if terminal is None:
            messagebox.showerror(
                "AL-LINK",
                "No terminal emulator was found. Run `adb-cam mirror` from a terminal.",
                parent=self.root,
            )
            return
        terminal_name = Path(terminal).name
        receiver_command = [sys.executable, str(receiver)]
        if terminal_name == "gnome-terminal":
            command = [terminal, "--", *receiver_command]
        elif terminal_name == "xfce4-terminal":
            command = [terminal, "--command", shlex.join(receiver_command)]
        else:
            command = [terminal, "-e", *receiver_command]
        try:
            launch_detached(command, cwd=str(APP_DIRECTORY))
        except OSError as error:
            messagebox.showerror(
                "AL-LINK",
                f"Could not open Phone Mirror:\n{error}",
                parent=self.root,
            )

    def refresh_devices(self):
        if not ADB:
            self.devices = []
            self.device_status.configure(
                text="ADB not installed; install Android Debug Bridge to use these buttons."
            )
            self.update_phone_controls()
            return
        try:
            result = subprocess.run(
                [ADB, "devices"],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except subprocess.TimeoutExpired:
            self.devices = []
            self.device_status.configure(text="ADB timed out while checking phones.")
            self.update_phone_controls()
            return
        except subprocess.CalledProcessError as error:
            self.devices = []
            details = error.stderr.strip() or str(error)
            self.device_status.configure(text=f"Could not list phones: {details}")
            self.update_phone_controls()
            return
        except OSError as error:
            self.devices = []
            self.device_status.configure(text=f"Could not run ADB: {error}")
            self.update_phone_controls()
            return

        available = []
        statuses = []
        for line in result.stdout.splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 2:
                if fields[1] == "device":
                    available.append(fields[0])
                else:
                    statuses.append(fields[1])
        self.devices = available
        if available:
            self.device_status.configure(text=f"{len(available)} authorized phone(s)")
        elif "unauthorized" in statuses:
            self.device_status.configure(
                text="Unlock the phone and approve its USB debugging prompt."
            )
        else:
            self.device_status.configure(
                text="No authorized phone. Connect by USB and enable USB debugging."
            )
        self.update_phone_controls()
        self.root.after(5000, self.refresh_devices)

    def update_phone_controls(self):
        menu = self.device_menu["menu"]
        menu.delete(0, "end")
        for serial in self.devices:
            menu.add_command(
                label=serial,
                command=lambda value=serial: self.select_device(value),
            )
        selected = self.device_var.get()
        if selected not in self.devices:
            selected = self.devices[0] if self.devices else ""
            self.device_var.set(selected)
        enabled = "normal" if selected else "disabled"
        self.device_menu.configure(state=enabled)
        for button in self.phone_buttons:
            button.configure(state=enabled)
        for button in self.phone_tool_buttons:
            button.configure(state=enabled)
        self.brightness_scale.configure(state=enabled)
        self.volume_scale.configure(state=enabled)
        if self.screen_record is None:
            self.screen_record_button.configure(state=enabled)
        else:
            self.device_menu.configure(state="disabled")
            self.screen_record_button.configure(
                state="normal", text="Stop and save phone screen recording"
            )
        if getattr(self, "_dashboard_serial", None) != selected:
            self._dashboard_serial = selected
            self.root.after(50, self.refresh_dashboard)

    def select_device(self, serial):
        self.device_var.set(serial)
        self.update_phone_controls()

    def refresh_dashboard(self):
        serial = self.device_var.get()
        if serial not in self.devices:
            self.dashboard_status.configure(
                text="No authorized phone selected. Connect a phone and approve USB debugging."
            )
            return
        try:
            model = self.run_adb(
                serial, "shell", "getprop", "ro.product.model", timeout=8
            ).stdout.strip()
            android = self.run_adb(
                serial, "shell", "getprop", "ro.build.version.release", timeout=8
            ).stdout.strip()
            battery = self.run_adb(
                serial, "shell", "dumpsys", "battery", timeout=10
            ).stdout
            storage = self.run_adb(
                serial, "shell", "df", "-h", "/data", timeout=10
            ).stdout.splitlines()
            dimensions = self.run_adb(
                serial, "shell", "wm", "size", timeout=8
            ).stdout
            brightness = self.run_adb(
                serial, "shell", "settings", "get", "system",
                "screen_brightness", timeout=8,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.dashboard_status.configure(text=f"Could not refresh phone status: {error}")
            return
        level_match = re.search(r"^\s*level:\s*(\d+)", battery, re.MULTILINE)
        size_match = re.findall(r"(\d+)x(\d+)", dimensions)
        if size_match:
            self.phone_dimensions = tuple(map(int, size_match[-1]))
        if brightness.isdigit():
            self.brightness_value.set(max(0, min(255, int(brightness))))
            self.update_brightness_label(brightness)
        else:
            self.brightness_label.configure(
                text="Brightness level unavailable (manual scale 0-255)"
            )
        storage_line = storage[-1].strip() if len(storage) > 1 else "Unavailable"
        battery_text = f"{level_match.group(1)}%" if level_match else "Unavailable"
        self.dashboard_status.configure(
            text=(
                f"Device: {model or 'Unknown'}  |  Android: {android or 'Unknown'}\n"
                f"Battery: {battery_text}  |  Storage: {storage_line}\n"
                f"Connection: {serial} (authorized)"
            )
        )
        try:
            volume = self.run_adb(
                serial, "shell", "cmd", "media_session", "volume",
                "--stream", "3", "--get", timeout=8,
            ).stdout
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            self.volume_label.configure(text="Volume status unavailable (slider range 0-15)")
        else:
            current_match = re.search(r"\bvolume\s*[=:]\s*(\d+)", volume, re.IGNORECASE)
            maximum_match = re.search(
                r"\bmaxVolume\s*[=:]\s*(\d+)", volume, re.IGNORECASE
            )
            if current_match and maximum_match and int(maximum_match.group(1)) > 0:
                maximum = int(maximum_match.group(1))
                current = min(maximum, int(current_match.group(1)))
                self.volume_scale.configure(to=maximum)
                self.volume_value.set(current)
                self.volume_label.configure(text=f"{current} / {maximum}")
            else:
                self.volume_label.configure(
                    text="Volume status unavailable (slider range 0-15)"
                )

    def selected_phone(self):
        serial = self.device_var.get()
        if serial not in self.devices:
            self.phone_action_status.configure(
                text="Select an authorized phone before using this action."
            )
            return None
        return serial

    def run_adb(self, serial, *arguments, timeout=30):
        return subprocess.run(
            [ADB, "-s", serial, *arguments],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def report_phone_error(self, action, error):
        if isinstance(error, subprocess.TimeoutExpired):
            details = "ADB timed out."
        elif isinstance(error, subprocess.CalledProcessError):
            details = error.stderr.strip() or str(error)
        else:
            details = str(error)
        self.phone_action_status.configure(text=f"{action} failed: {details}")

    def scroll(self, direction):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            result = self.run_adb(serial, "shell", "wm", "size", timeout=8)
            sizes = re.findall(r"(\d+)x(\d+)", result.stdout)
            if not sizes:
                raise ValueError(f"Could not read screen size: {result.stdout.strip()}")
            width, height = map(int, sizes[-1])
            if width <= 0 or height <= 0:
                raise ValueError(f"Invalid screen size: {width}x{height}")
            x = width // 2
            start_y, end_y = (
                (height * 3 // 4, height // 4)
                if direction == "down"
                else (height // 4, height * 3 // 4)
            )
            self.run_adb(
                serial,
                "shell",
                "input",
                "swipe",
                str(x),
                str(start_y),
                str(x),
                str(end_y),
                "350",
                timeout=8,
            )
        except (
            OSError,
            ValueError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error("Scroll", error)
        else:
            self.phone_action_status.configure(
                text=f"Scrolled page {direction} on {serial}."
            )

    def scroll_up(self):
        self.scroll("up")

    def scroll_down(self):
        self.scroll("down")

    def browse_phone_path(self, title, mode):
        serial = self.selected_phone()
        if not serial:
            return None
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.geometry("520x440")
        dialog.minsize(360, 280)
        dialog.grab_set()
        path_var = tk.StringVar(value="/sdcard")
        top = tk.Frame(dialog)
        top.pack(fill="x", padx=10, pady=10)
        tk.Label(top, text="Current folder:").pack(side="left", padx=(0, 6))
        path_entry = tk.Entry(top, textvariable=path_var)
        path_entry.pack(side="left", fill="x", expand=True)
        list_frame = tk.Frame(dialog)
        list_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        listing = tk.Listbox(list_frame, exportselection=False)
        listing_scrollbar = tk.Scrollbar(
            list_frame, orient="vertical", command=listing.yview
        )
        listing.configure(yscrollcommand=listing_scrollbar.set)
        listing.pack(side="left", fill="both", expand=True)
        listing_scrollbar.pack(side="right", fill="y")
        buttons = tk.Frame(dialog)
        buttons.pack(fill="x", padx=10, pady=(0, 10))
        result = []
        entries = []

        def show_directory(path):
            path = path.strip()
            if not path.startswith("/") or "\n" in path or "\r" in path:
                messagebox.showerror(
                    title, "Phone folders must use an absolute path.",
                    parent=dialog,
                )
                return
            try:
                output = self.run_adb(
                    serial,
                    "shell",
                    f"ls -1p {shlex.quote(path)} 2>/dev/null",
                    timeout=15,
                ).stdout
                if not output.strip():
                    q = shlex.quote(path)
                    output = self.run_adb(
                        serial,
                        "shell",
                        f"for f in {q}/* {q}/.[!.]* {q}/..?*; do "
                        "[ -e \"$f\" ] || [ -L \"$f\" ] || continue; "
                        "n=${{f##*/}}; [ -d \"$f\" ] && n=\"$n/\"; printf '%s\\n' \"$n\"; done",
                        timeout=15,
                    ).stdout
            except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                self.report_phone_error("Browse phone files", error)
                return
            normalized = path.rstrip("/") or "/"
            path_var.set(normalized)
            listing.delete(0, "end")
            entries.clear()
            for name in output.replace("\r", "").splitlines():
                name = name.strip()
                if not name or name in {".", "..", "./", "../"}:
                    continue
                is_directory = name.endswith("/")
                clean_name = name.rstrip("/")
                if clean_name in {".", ".."}:
                    continue
                entries.append((clean_name, is_directory))
                listing.insert("end", f"[Folder] {clean_name}" if is_directory else clean_name)

        def navigate(_event=None):
            selection = listing.curselection()
            if not selection:
                return
            name, is_directory = entries[selection[0]]
            if is_directory:
                parent_path = path_var.get().rstrip("/")
                show_directory(f"{parent_path}/{name}")
            elif mode in {"file", "item"}:
                parent_path = path_var.get().rstrip("/")
                remote_path = f"{parent_path}/{name}" if parent_path else f"/{name}"
                result.append((remote_path, False) if mode == "item" else remote_path)
                dialog.destroy()

        def go_up():
            path = path_var.get().rstrip("/")
            show_directory(path.rsplit("/", 1)[0] or "/")

        def accept():
            path = path_var.get().strip()
            if mode == "directory":
                result.append(path.rstrip("/") or "/")
                dialog.destroy()
                return
            selection = listing.curselection()
            if not selection:
                return
            name, is_directory = entries[selection[0]]
            if is_directory and mode != "item":
                return
            parent_path = path.rstrip("/")
            remote_path = f"{parent_path}/{name}" if parent_path else f"/{name}"
            result.append(
                (remote_path, is_directory) if mode == "item" else remote_path
            )
            dialog.destroy()

        tk.Button(top, text="Go", command=lambda: show_directory(path_var.get())).pack(
            side="left", padx=(6, 0)
        )
        tk.Button(buttons, text="Up one folder", command=go_up).pack(side="left")
        if mode == "directory":
            tk.Button(buttons, text="Open selected folder", command=navigate).pack(
                side="left", padx=(6, 0)
            )
        tk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        tk.Button(
            buttons,
            text=(
                "Use current folder"
                if mode == "directory"
                else "Select file or folder"
                if mode == "item"
                else "Select file"
            ),
            command=accept,
        ).pack(side="right", padx=(0, 8))

        def listbox_mousewheel(event):
            if getattr(event, "num", None) == 4:
                listing.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5:
                listing.yview_scroll(3, "units")
            else:
                listing.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

        path_entry.bind("<Return>", lambda _event: show_directory(path_var.get()))
        listing.bind("<Return>", navigate)
        listing.bind("<Double-Button-1>", navigate)
        listing.bind("<MouseWheel>", listbox_mousewheel)
        listing.bind("<Button-4>", listbox_mousewheel)
        listing.bind("<Button-5>", listbox_mousewheel)
        listing.bind("<Return>", navigate)
        show_directory(path_var.get())
        self.root.wait_window(dialog)
        return result[0] if result else None

    def browse_phone_files(self):
        selected = self.browse_phone_path("Browse phone files", "item")
        if selected:
            remote_path, is_directory = selected
            kind = "folder" if is_directory else "file"
            self.phone_action_status.configure(
                text=f"Selected phone {kind}: {remote_path}"
            )

    def browse_local_path(self, title, initialdir=None):
        current_path = Path(initialdir or Path.home()).expanduser()
        if not current_path.is_dir():
            current_path = Path.home()
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.geometry("560x460")
        dialog.minsize(380, 300)
        dialog.grab_set()
        path_var = tk.StringVar(value=str(current_path))
        top = tk.Frame(dialog)
        top.pack(fill="x", padx=10, pady=10)
        path_entry = tk.Entry(top, textvariable=path_var)
        path_entry.pack(side="left", fill="x", expand=True)
        list_frame = tk.Frame(dialog)
        list_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        listing = tk.Listbox(list_frame, exportselection=False)
        listing_scrollbar = tk.Scrollbar(
            list_frame, orient="vertical", command=listing.yview
        )
        listing.configure(yscrollcommand=listing_scrollbar.set)
        listing.pack(side="left", fill="both", expand=True)
        listing_scrollbar.pack(side="right", fill="y")
        buttons = tk.Frame(dialog)
        buttons.pack(fill="x", padx=10, pady=(0, 10))
        result = []
        entries = []

        def show_directory(path):
            candidate = Path(path).expanduser()
            try:
                children = list(candidate.iterdir())
            except (OSError, ValueError) as error:
                messagebox.showerror(
                    title, f"Could not list this computer folder:\n{error}",
                    parent=dialog,
                )
                return
            if not candidate.is_dir():
                messagebox.showerror(
                    title, f"This is not a folder:\n{candidate}", parent=dialog
                )
                return
            path_var.set(str(candidate.resolve()))
            children.sort(key=lambda child: (not child.is_dir(), child.name.casefold()))
            listing.delete(0, "end")
            entries.clear()
            for child in children:
                is_directory = child.is_dir()
                entries.append((child, is_directory))
                prefix = "[Folder]" if is_directory else "[File]"
                listing.insert("end", f"{prefix} {child.name}")

        def navigate(_event=None):
            selection = listing.curselection()
            if not selection:
                return
            child, is_directory = entries[selection[0]]
            if is_directory:
                show_directory(child)
            else:
                result.append(child)
                dialog.destroy()

        def go_up():
            current = Path(path_var.get()).expanduser()
            parent = current.parent
            if parent != current:
                show_directory(parent)

        def select_item():
            selection = listing.curselection()
            if not selection:
                return
            child, _is_directory = entries[selection[0]]
            result.append(child)
            dialog.destroy()

        tk.Button(top, text="Go", command=lambda: show_directory(path_var.get())).pack(
            side="left", padx=(6, 0)
        )
        tk.Button(buttons, text="Up one folder", command=go_up).pack(side="left")
        tk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        tk.Button(
            buttons, text="Select file or folder", command=select_item
        ).pack(side="right", padx=(0, 8))
        def listbox_mousewheel(event):
            if getattr(event, "num", None) == 4:
                listing.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5:
                listing.yview_scroll(3, "units")
            else:
                listing.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

        path_entry.bind("<Return>", lambda _event: show_directory(path_var.get()))
        listing.bind("<Return>", navigate)
        listing.bind("<Double-Button-1>", navigate)
        listing.bind("<MouseWheel>", listbox_mousewheel)
        listing.bind("<Button-4>", listbox_mousewheel)
        listing.bind("<Button-5>", listbox_mousewheel)
        show_directory(current_path)
        self.root.wait_window(dialog)
        return result[0] if result else None

    def run_transfer(self, serial, operation, source, destination, timeout=180):
        command = [ADB, "-s", serial, operation, source, destination]
        self.transfer_progress.configure(value=0)
        self.transfer_status.configure(text=f"{operation.title()} in progress...")
        self.transfer_progress.configure(mode="indeterminate")
        self.transfer_progress.start(12)
        self.root.update_idletasks()
        if WINDOWS:
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                self.transfer_progress.stop()
                self.transfer_progress.configure(mode="determinate")
                self.transfer_status.configure(text=f"{operation.title()} failed: {error}")
                raise
            details = (result.stdout + result.stderr).decode(errors="replace").strip()
            self.transfer_progress.stop()
            self.transfer_progress.configure(mode="determinate")
            if result.returncode:
                self.transfer_status.configure(text=f"{operation.title()} failed.")
                raise subprocess.CalledProcessError(
                    result.returncode, command, output=details, stderr=details
                )
            self.transfer_progress.configure(value=100)
            self.transfer_status.configure(text=f"{operation.title()} complete.")
            return details
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError as error:
            self.transfer_status.configure(text=f"Could not start {operation}: {error}")
            self.transfer_progress.stop()
            self.transfer_progress.configure(mode="determinate")
            raise
        try:
            output = bytearray()
            deadline = time.monotonic() + timeout
            stream = process.stdout
            if stream is None:
                raise OSError("Could not read ADB transfer output.")
            while True:
                if time.monotonic() > deadline:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    self.transfer_status.configure(
                        text=f"{operation.title()} timed out."
                    )
                    raise subprocess.TimeoutExpired(command, timeout)
                readable, _, _ = select.select([stream], [], [], 0.15)
                if readable:
                    chunk = os.read(stream.fileno(), 4096)
                    if not chunk:
                        break
                    output.extend(chunk)
                elif process.poll() is not None:
                    break
            remainder = stream.read()
            if remainder:
                output.extend(remainder)
            return_code = process.wait(timeout=5)
            details = output.decode(errors="replace").strip()
            if return_code:
                self.transfer_status.configure(
                    text=f"{operation.title()} failed (exit code {return_code})."
                )
                raise subprocess.CalledProcessError(
                    return_code, command, output=details, stderr=details
                )
            self.transfer_progress.configure(value=100)
            self.transfer_status.configure(text=f"{operation.title()} complete.")
            return details
        finally:
            self.transfer_progress.stop()
            self.transfer_progress.configure(mode="determinate")

    def pull_file(self):
        serial = self.selected_phone()
        if not serial:
            return
        selected = self.browse_phone_path(
            "Choose phone file or folder to pull", "item"
        )
        if not selected:
            return
        remote_path, is_directory = selected
        if is_directory:
            local_path = filedialog.askdirectory(
                parent=self.root,
                title="Choose computer folder to receive this phone folder",
                initialdir=str(Path.home()),
                mustexist=True,
            )
            history_path = str(Path(local_path) / Path(remote_path).name) if local_path else ""
        else:
            local_path = filedialog.asksaveasfilename(
                parent=self.root,
                title="Save file on this computer",
                initialfile=Path(remote_path).name,
            )
            history_path = local_path
        if not local_path:
            return
        try:
            self.run_transfer(
                serial, "pull", remote_path, local_path,
                timeout=900 if is_directory else 180,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Pull file", error)
        else:
            self.add_history_entry(
                "pull", history_path, f"{remote_path} from {serial}"
            )
            self.phone_action_status.configure(
                text=f"Pulled phone item {remote_path} to {local_path}."
            )

    def install_apk(self):
        serial = self.selected_phone()
        if not serial:
            return
        apk_path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose APK to install — browse folders or select All files",
            initialdir=str(Path.home()),
            filetypes=[("Android packages", "*.apk"), ("All files", "*")],
        )
        if not apk_path:
            return
        app_label = self.apk_label(apk_path)
        name = f"{app_label}\n{apk_path}" if app_label else apk_path
        if not messagebox.askyesno(
            "Install APK",
            f"Install this app on {serial}?\n\n{name}",
            parent=self.root,
        ):
            return
        try:
            result = self.run_adb(serial, "install", "-r", apk_path, timeout=180)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Install APK", error)
        else:
            self.phone_action_status.configure(
                text=result.stdout.strip() or f"APK installed on {serial}."
            )

    def apk_label(self, apk_path):
        if not AAPT:
            return Path(apk_path).stem.replace("_", " ").replace("-", " ").title()
        try:
            result = subprocess.run(
                [AAPT, "dump", "badging", apk_path],
                check=True,
                capture_output=True,
                text=True,
                timeout=20,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            return Path(apk_path).stem.replace("_", " ").replace("-", " ").title()
        match = re.search(r"^application-label:'([^']*)'", result.stdout, re.MULTILINE)
        return match.group(1) if match else (
            Path(apk_path).stem.replace("_", " ").replace("-", " ").title()
        )

    @staticmethod
    def friendly_app_name(package):
        if package in APP_LABEL_OVERRIDES:
            return APP_LABEL_OVERRIDES[package]
        parts = package.split(".")
        name = parts[-1]
        if name in {"app", "android", "mobile", "client", "main"} and len(parts) > 1:
            name = parts[-2]
        name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
        name = re.sub(r"[_-]+", " ", name).strip()
        return name.title() or package

    def list_apps(self, serial, include_system=False):
        arguments = ("shell", "pm", "list", "packages")
        if not include_system:
            arguments += ("-3",)
        result = self.run_adb(serial, *arguments)
        packages = sorted(
            {
                line[len("package:") :].strip()
                for line in result.stdout.splitlines()
                if line.strip().startswith("package:")
            },
            key=str.casefold,
        )
        user_packages = set(packages)
        if include_system:
            user_result = self.run_adb(
                serial, "shell", "pm", "list", "packages", "-3"
            )
            user_packages = {
                line[len("package:") :].strip()
                for line in user_result.stdout.splitlines()
                if line.strip().startswith("package:")
            }

        apps = [
            AppChoice(
                self.friendly_app_name(package)
                + (" (system)" if include_system and package not in user_packages else ""),
                package,
            )
            for package in packages
        ]
        labels = {}
        for app in apps:
            label = app.label
            labels[label.casefold()] = labels.get(label.casefold(), 0) + 1
        label_numbers = {}
        unique_apps = []
        for app in apps:
            label = app.label
            if labels[label.casefold()] > 1:
                label_numbers[label.casefold()] = label_numbers.get(label.casefold(), 0) + 1
                label = f"{label} ({label_numbers[label.casefold()]})"
            unique_apps.append(AppChoice(label, app.package))
        return sorted(
            unique_apps,
            key=lambda app: (app.label.casefold(), app.package.casefold()),
        )

    def list_launchable_apps(self, serial):
        result = self.run_adb(
            serial,
            "shell",
            "cmd",
            "package",
            "query-activities",
            "--brief",
            "--components",
            "-a",
            "android.intent.action.MAIN",
            "-c",
            "android.intent.category.LAUNCHER",
            timeout=30,
        )
        user_result = self.run_adb(
            serial, "shell", "pm", "list", "packages", "-3", timeout=15
        )
        user_packages = {
            line[len("package:") :].strip()
            for line in user_result.stdout.splitlines()
            if line.strip().startswith("package:")
        }
        components = {}
        for line in result.stdout.splitlines():
            component = line.strip()
            match = re.fullmatch(r"([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)", component)
            if match:
                package = match.group(1)
                components.setdefault(package, component)
        apps = [
            AppChoice(
                self.friendly_app_name(package)
                + (" (system)" if package not in user_packages else ""),
                package,
                component,
            )
            for package, component in components.items()
        ]
        return sorted(
            apps,
            key=lambda app: (app.label.casefold(), app.package.casefold()),
        )

    def app_metadata(self, serial, package):
        cache_key = (serial, package)
        cached = self.app_metadata_cache.get(cache_key)
        if cached is not None:
            return cached
        if not AAPT:
            raise RuntimeError("Install the optional Android aapt utility to read app labels and icons.")
        paths = self.run_adb(
            serial, "shell", "pm", "path", package, timeout=15
        ).stdout.splitlines()
        apk_paths = [
            line.removeprefix("package:").strip()
            for line in paths
            if line.startswith("package:/")
        ]
        if not apk_paths:
            raise RuntimeError(f"Android did not return an APK path for {package}.")
        with tempfile.TemporaryDirectory(prefix="cam-rec-app-") as directory:
            apk_file = Path(directory) / "base.apk"
            self.run_adb(
                serial, "pull", apk_paths[0], str(apk_file), timeout=90
            )
            result = subprocess.run(
                [AAPT, "dump", "badging", str(apk_file)],
                check=True, capture_output=True, text=True, timeout=30,
            )
            label_match = re.search(
                r"^application-label:'([^']*)'", result.stdout, re.MULTILINE
            )
            icons = re.findall(
                r"^application-icon-(\d+):'([^']+)'", result.stdout, re.MULTILINE
            )
            icon_data = None
            if icons:
                icon_path = max(icons, key=lambda item: int(item[0]))[1]
                with zipfile.ZipFile(apk_file) as apk:
                    icon_data = apk.read(icon_path)
        label = label_match.group(1) if label_match else self.friendly_app_name(package)
        metadata = (label, icon_data)
        self.app_metadata_cache[cache_key] = metadata
        return metadata

    def list_user_apps(self, serial):
        return self.list_apps(serial)

    def choose_app(self, serial, title, include_system=False, launchable_only=False):
        try:
            apps = (
                self.list_launchable_apps(serial)
                if launchable_only
                else self.list_apps(serial, include_system=include_system)
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("List apps", error)
            return None
        if not apps:
            self.phone_action_status.configure(
                text=(
                    "No apps with a launcher screen were found on this phone."
                    if launchable_only
                    else "No installed apps were found on this phone."
                    if include_system
                    else "No user-installed apps were found on this phone."
                )
            )
            return None

        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.geometry("440x420")
        dialog.minsize(320, 280)
        dialog.grab_set()

        tk.Label(
            dialog,
            text=(
                "Search apps you can open by name:"
                if launchable_only
                else "Search all installed apps by name:"
                if include_system
                else "Search user-installed apps by name:"
            ),
        ).pack(
            anchor="w", padx=12, pady=(12, 4)
        )
        if include_system:
            tk.Label(
                dialog,
                text=(
                    "Only apps with a launcher screen are listed."
                    if launchable_only
                    else "System apps are marked."
                ),
                fg="#555555",
                anchor="w",
            ).pack(fill="x", padx=12, pady=(0, 6))
        search_var = tk.StringVar()
        search = tk.Entry(dialog, textvariable=search_var)
        search.pack(fill="x", padx=12, pady=(0, 8))

        list_frame = tk.Frame(dialog)
        list_frame.pack(fill="both", expand=True, padx=12, pady=4)
        scrollbar = tk.Scrollbar(list_frame)
        scrollbar.pack(side="right", fill="y")
        app_list = tk.Listbox(
            list_frame,
            yscrollcommand=scrollbar.set,
            exportselection=False,
            activestyle="dotbox",
        )
        app_list.pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=app_list.yview)
        selected = []
        visible_apps = []
        favorite_button = None

        def filter_apps(*args):
            _ = args
            query = search_var.get().casefold().strip()
            visible_apps.clear()
            visible_apps.extend(
                app
                for app in apps
                if query in app.label.casefold() or query in app.package.casefold()
            )
            app_list.delete(0, "end")
            for app in visible_apps:
                app_list.insert("end", app.label)
            if visible_apps:
                app_list.selection_set(0)

        preview = tk.Frame(dialog)
        preview.pack(fill="x", padx=12, pady=(4, 0))
        preview_icon = tk.Label(preview, text="App icon")
        preview_icon.pack(side="left", padx=(0, 8))
        preview_text = tk.Label(
            preview, text="Select an app, then load its installed name and icon.",
            anchor="w", justify="left",
        )
        preview_text.pack(side="left", fill="x", expand=True)
        preview_image = []

        def load_selected_metadata():
            selection = app_list.curselection()
            if not selection:
                return
            index = selection[0]
            app = visible_apps[index]
            try:
                exact_label, icon_data = self.app_metadata(serial, app.package)
                photo = (
                    tk.PhotoImage(data=base64.b64encode(icon_data).decode("ascii"))
                    if icon_data else None
                )
            except (
                OSError, RuntimeError, KeyError, zipfile.BadZipFile,
                tk.TclError, subprocess.CalledProcessError,
                subprocess.TimeoutExpired,
            ) as error:
                preview_text.configure(text=f"App metadata unavailable: {error}")
                return
            system_suffix = " (system)" if app.label.endswith(" (system)") else ""
            updated = AppChoice(
                exact_label + system_suffix, app.package, app.component
            )
            visible_apps[index] = updated
            for app_index, listed_app in enumerate(apps):
                if listed_app.package == app.package:
                    apps[app_index] = updated
                    break
            app_list.delete(index)
            app_list.insert(index, updated.label)
            app_list.selection_set(index)
            preview_text.configure(text=f"{exact_label}\n{app.package}")
            preview_icon.configure(image=photo, text="" if photo else "No icon")
            preview_image[:] = [photo] if photo else []
            if app.package in self.favorites:
                self.favorites[app.package] = exact_label
                self.save_state()
                self.refresh_favorites()
            update_favorite_button()

        def accept(_event=None):
            if _event is not None and _event.widget not in (app_list, search):
                return
            selection = app_list.curselection()
            if selection:
                selected.append(visible_apps[selection[0]])
                dialog.destroy()

        def update_favorite_button(_event=None):
            selection = app_list.curselection()
            if selection and favorite_button is not None:
                app = visible_apps[selection[0]]
                label = "Unpin favorite" if app.package in self.favorites else "Pin favorite"
                favorite_button.configure(text=label)

        def toggle_selected_favorite():
            selection = app_list.curselection()
            if selection:
                self.toggle_favorite(visible_apps[selection[0]])
                update_favorite_button()

        search_var.trace_add("write", filter_apps)
        app_list.bind("<Double-Button-1>", accept)
        app_list.bind("<<ListboxSelect>>", update_favorite_button)
        search.bind("<Return>", lambda event: accept(event))
        filter_apps()

        buttons = tk.Frame(dialog)
        buttons.pack(fill="x", padx=12, pady=(4, 12))
        favorite_button = tk.Button(
            buttons, text="Pin favorite", command=toggle_selected_favorite
        )
        favorite_button.pack(side="left")
        tk.Button(
            buttons, text="Load name & icon", command=load_selected_metadata
        ).pack(side="left", padx=(6, 0))
        tk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        tk.Button(buttons, text="Select", command=accept).pack(
            side="right", padx=(0, 8)
        )
        search.focus_set()
        self.root.wait_window(dialog)
        return selected[0] if selected else None

    def open_app(self):
        serial = self.selected_phone()
        if not serial:
            return
        app = self.choose_app(serial, "Open app", launchable_only=True)
        if not app:
            return
        label = app.label
        component = app.component
        if not component:
            self.phone_action_status.configure(
                text=f"Android did not provide a launcher activity for {label}."
            )
            return
        try:
            result = self.run_adb(
                serial,
                "shell",
                "am",
                "start",
                "-W",
                "-n",
                component,
                timeout=15,
            )
            output = f"{result.stdout}\n{result.stderr}"
            if re.search(
                r"(?im)^\s*(?:Error:|Exception:)|Error type \d+|unable to resolve|does not exist",
                output,
            ):
                raise RuntimeError(output.strip())
        except (
            OSError,
            RuntimeError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error(f"Open {label}", error)
        else:
            self.phone_action_status.configure(text=f"Opened {label} on {serial}.")

    def force_stop_app(self):
        serial = self.selected_phone()
        if not serial:
            return
        app = self.choose_app(serial, "Force-stop app")
        if not app:
            return
        label, package = app.label, app.package
        if not messagebox.askyesno(
            "Confirm force-stop",
            f"Force-stop {label} on {serial}?",
            parent=self.root,
        ):
            return
        try:
            self.run_adb(serial, "shell", "am", "force-stop", package)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error(f"Force-stop {label}", error)
        else:
            self.phone_action_status.configure(text=f"Force-stopped {label}.")

    def uninstall_app(self):
        serial = self.selected_phone()
        if not serial:
            return
        app = self.choose_app(serial, "Uninstall app")
        if not app:
            return
        label, package = app.label, app.package
        if not messagebox.askyesno(
            "Confirm uninstall",
            f"Uninstall {label} for the current Android user on {serial}?",
            parent=self.root,
        ):
            return
        try:
            result = self.run_adb(
                serial, "shell", "pm", "uninstall", "--user", "0", package, timeout=30
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Uninstall app", error)
        else:
            self.phone_action_status.configure(
                text=result.stdout.strip() or f"Uninstalled {label}."
            )

    def open_settings(self):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            self.run_adb(
                serial,
                "shell",
                "am",
                "start",
                "-a",
                "android.settings.SETTINGS",
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Open Settings", error)
        else:
            self.phone_action_status.configure(text="Opened Android Settings.")

    def launch_scrcpy(self):
        serial = self.selected_phone()
        if not serial:
            return
        scrcpy = shutil.which("scrcpy")
        if WINDOWS:
            bundled_scrcpy = APP_DIRECTORY / "scrcpy" / "scrcpy.exe"
            if bundled_scrcpy.is_file():
                scrcpy = str(bundled_scrcpy)
        if not scrcpy:
            messagebox.showerror(
                "Launch scrcpy",
                "scrcpy is not installed. Install it from your package manager.",
                parent=self.root,
            )
            return
        try:
            process = launch_detached(
                [scrcpy, "-s", serial],
                cwd=str(Path(scrcpy).parent),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            messagebox.showerror(
                "Launch scrcpy", f"Could not launch scrcpy:\n{error}",
                parent=self.root,
            )
        else:
            self.phone_action_status.configure(text=f"Starting scrcpy for {serial}...")
            self.root.after(1200, self.check_scrcpy_startup, process, serial)

    def check_scrcpy_startup(self, process, serial):
        return_code = process.poll()
        if return_code is None:
            self.phone_action_status.configure(
                text=f"scrcpy is running for {serial}. Close its window to end mirroring."
            )
        else:
            self.phone_action_status.configure(
                text=(
                    f"scrcpy exited during startup (code {return_code}). "
                    "Check that the phone is authorized and scrcpy supports it."
                )
            )

    def lock_screen(self):
        serial = self.selected_phone()
        if not serial:
            return
        if not messagebox.askyesno(
            "Lock phone screen",
            f"Lock the screen on {serial}?",
            parent=self.root,
        ):
            return
        try:
            self.run_adb(serial, "shell", "input", "keyevent", "223", timeout=8)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Lock screen", error)
        else:
            self.phone_action_status.configure(text="Sent screen-lock event.")

    def wake_screen(self):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            self.run_adb(serial, "shell", "input", "keyevent", "224", timeout=8)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Wake screen", error)
        else:
            self.phone_action_status.configure(
                text="Wake command sent. If the phone is locked, unlock it on the phone."
            )

    def adjust_brightness(self, change):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            mode = self.run_adb(
                serial, "shell", "settings", "get", "system", "screen_brightness_mode"
            ).stdout.strip()
            current_text = self.run_adb(
                serial, "shell", "settings", "get", "system", "screen_brightness"
            ).stdout.strip()
            current = int(current_text)
            if mode == "1":
                if not messagebox.askyesno(
                    "Switch to manual brightness?",
                    "Brightness control needs manual mode. Switch off automatic brightness?",
                    parent=self.root,
                ):
                    return
                self.run_adb(
                    serial,
                    "shell",
                    "settings",
                    "put",
                    "system",
                    "screen_brightness_mode",
                    "0",
                )
            updated = max(0, min(255, current + change))
            self.run_adb(
                serial,
                "shell",
                "settings",
                "put",
                "system",
                "screen_brightness",
                str(updated),
            )
        except (
            OSError,
            ValueError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error("Adjust brightness", error)
        else:
            self.phone_action_status.configure(
                text=f"Screen brightness set to {updated}/255."
            )

    def rotate_display(self):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            auto_rotate = self.run_adb(
                serial, "shell", "settings", "get", "system", "accelerometer_rotation"
            ).stdout.strip()
            current_text = self.run_adb(
                serial, "shell", "settings", "get", "system", "user_rotation"
            ).stdout.strip()
            current = int(current_text)
            if current not in (0, 1, 2, 3):
                raise ValueError(f"Unexpected current screen rotation: {current_text}")
            if auto_rotate == "1" and not messagebox.askyesno(
                "Turn off automatic rotation?",
                "Switching orientation locks rotation and turns off automatic rotation.",
                parent=self.root,
            ):
                return
            updated = 1 if current in (0, 2) else 0
            self.run_adb(
                serial,
                "shell",
                "settings",
                "put",
                "system",
                "user_rotation",
                str(updated),
            )
            if auto_rotate == "1":
                self.run_adb(
                    serial,
                    "shell",
                    "settings",
                    "put",
                    "system",
                    "accelerometer_rotation",
                    "0",
                )
        except (
            OSError,
            ValueError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error("Rotate display", error)
        else:
            direction = "landscape" if updated == 1 else "portrait"
            self.phone_action_status.configure(
                text=f"Display set to {direction}; automatic rotation is off."
            )

    @staticmethod
    def normalize_web_input(address):
        address = address.strip()
        domain = re.sub(r"\s*\.\s*", ".", address)
        parsed = urlparse(address)
        if parsed.scheme:
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("Only complete HTTP or HTTPS addresses are supported.")
            url = address
        elif re.fullmatch(
            r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+"
            r"[A-Za-z]{2,}(?::\d{1,5})?(?:/[^\s]*)?",
            domain,
        ):
            url = f"https://{domain}"
        else:
            url = f"https://www.google.com/search?{urlencode({'q': address})}"
        return quote(url, safe=":/?#[]@!$&'()*+,;=%")

    def open_url(self):
        serial = self.selected_phone()
        if not serial:
            return
        address = simpledialog.askstring(
            "Open website or search on phone",
            "Enter a URL, domain (example.com), or search terms:",
            parent=self.root,
        )
        if not address:
            return
        try:
            url = self.normalize_web_input(address)
        except ValueError as error:
            messagebox.showerror(
                "Open website or search", str(error), parent=self.root
            )
            return
        try:
            self.run_adb(
                serial,
                "shell",
                f"am start -a android.intent.action.VIEW -d {shlex.quote(url)}",
                timeout=15,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Open URL", error)
        else:
            self.phone_action_status.configure(
                text=f"Opened website/search on {serial}: {url}"
            )

    def send_text(self, serial, text):
        if not text:
            return
        if "\n" in text or "\r" in text or any(ord(char) < 32 for char in text):
            messagebox.showerror(
                "Type text",
                "Text must not contain newline or control characters.",
                parent=self.root,
            )
            return
        encoded = text.replace(" ", "%s")
        try:
            self.run_adb(
                serial,
                "shell",
                f"input text {shlex.quote(encoded)}",
                timeout=15,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Type text", error)
        else:
            self.phone_action_status.configure(
                text=f"Sent {len(text)} characters to the focused phone field."
            )

    def type_text(self):
        serial = self.selected_phone()
        if not serial:
            return
        text = simpledialog.askstring(
            "Type text on phone",
            "Text to enter into the currently focused phone field:",
            parent=self.root,
        )
        if text:
            self.send_text(serial, text)

    def send_clipboard(self):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            text = self.root.clipboard_get()
        except tk.TclError as error:
            self.phone_action_status.configure(text=f"Could not read PC clipboard: {error}")
            return
        if not messagebox.askyesno(
            "Send clipboard text",
            f"Send {len(text)} clipboard characters to the focused field on {serial}?",
            parent=self.root,
        ):
            return
        self.send_text(serial, text)

    def push_file(self):
        serial = self.selected_phone()
        if not serial:
            return
        local_path = self.browse_local_path("Choose computer file or folder to send")
        if not local_path:
            return
        remote_dir = self.browse_phone_path(
            "Choose destination folder on phone", "directory"
        )
        if not remote_dir:
            return
        if not messagebox.askyesno(
            "Confirm file transfer",
            f"Send {local_path.name} to {remote_dir} on {serial}?",
            parent=self.root,
        ):
            return
        normalized_remote_dir = remote_dir.rstrip("/") or "/"
        remote_target = (
            f"/{local_path.name}"
            if normalized_remote_dir == "/"
            else f"{normalized_remote_dir}/{local_path.name}"
        )
        try:
            self.run_adb(
                serial,
                "shell",
                f"mkdir -p {shlex.quote(normalized_remote_dir)} && "
                f"test -d {shlex.quote(normalized_remote_dir)}",
                timeout=15,
            )
            self.run_transfer(
                serial, "push", str(local_path), remote_target, timeout=900
            )
            self.run_adb(
                serial,
                "shell",
                f"test -d {shlex.quote(normalized_remote_dir)} && "
                f"test -e {shlex.quote(remote_target)}",
                timeout=15,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Send file", error)
        else:
            self.add_history_entry(
                "push", local_path, f"sent to {remote_target} on {serial}"
            )
            self.phone_action_status.configure(
                text=f"Sent {local_path.name} to {remote_target}."
            )

    def open_phone_file(self):
        serial = self.selected_phone()
        if not serial:
            return
        remote_path = self.browse_phone_path("Choose phone file to open", "file")
        if not remote_path:
            return
        uri = "file://" + quote(remote_path, safe="/:@")
        try:
            self.run_adb(
                serial,
                "shell",
                f"am start -a android.intent.action.VIEW -d {shlex.quote(uri)} -t '*/*'",
                timeout=15,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Open file", error)
        else:
            self.phone_action_status.configure(text=f"Opened {remote_path} on {serial}.")

    def reboot_phone(self):
        serial = self.selected_phone()
        if not serial:
            return
        if not messagebox.askyesno(
            "Reboot phone",
            f"Reboot {serial} now? Unsaved work on the phone may be lost.",
            parent=self.root,
        ):
            return
        try:
            self.run_adb(serial, "reboot", timeout=10)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Reboot phone", error)
        else:
            self.phone_action_status.configure(text=f"Sent reboot command to {serial}.")

    def reboot_to_recovery(self):
        serial = self.selected_phone()
        if not serial:
            return
        if not messagebox.askyesno(
            "Reboot to recovery",
            f"Restart {serial} into Android recovery mode?\n\n"
            "The phone will leave Android and may need its hardware buttons "
            "to return to normal startup. Do not select factory reset or wipe "
            "data unless you intend to erase the phone.",
            parent=self.root,
        ):
            return
        try:
            self.run_adb(serial, "reboot", "recovery", timeout=10)
        except (
            OSError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error("Reboot to recovery", error)
        else:
            self.phone_action_status.configure(
                text=f"Sent recovery reboot command to {serial}."
            )

    def show_device_info(self):
        serial = self.selected_phone()
        if not serial:
            return
        try:
            android_version = self.run_adb(
                serial, "shell", "getprop", "ro.build.version.release"
            ).stdout.strip()
            model = self.run_adb(
                serial, "shell", "getprop", "ro.product.model"
            ).stdout.strip()
            battery = self.run_adb(serial, "shell", "dumpsys", "battery").stdout
            storage = self.run_adb(
                serial, "shell", "df", "-h", "/data"
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Read device info", error)
            return
        level_match = re.search(r"^\s*level:\s*(\d+)", battery, re.MULTILINE)
        battery_level = f"{level_match.group(1)}%" if level_match else "Unavailable"
        messagebox.showinfo(
            "Phone information",
            f"Device: {model or 'Unknown'}\n"
            f"Android: {android_version or 'Unknown'}\n"
            f"Battery: {battery_level}\n\n"
            f"Storage:\n{storage or 'Unavailable'}",
            parent=self.root,
        )

    def take_screenshot(self):
        serial = self.selected_phone()
        if not serial:
            return
        local_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save phone screenshot",
            initialfile=f"phone-screenshot-{time.strftime('%Y%m%d-%H%M%S')}.png",
            defaultextension=".png",
            filetypes=[("PNG image", "*.png")],
        )
        if not local_path:
            return
        try:
            with open(local_path, "wb") as screenshot:
                subprocess.run(
                    [ADB, "-s", serial, "exec-out", "screencap", "-p"],
                    check=True,
                    stdout=screenshot,
                    stderr=subprocess.PIPE,
                    timeout=15,
                )
        except subprocess.TimeoutExpired as error:
            self.report_phone_error("Screenshot", error)
        except subprocess.CalledProcessError as error:
            self.report_phone_error(
                "Screenshot",
                subprocess.CalledProcessError(
                    error.returncode,
                    error.cmd,
                    stderr=error.stderr.decode(errors="replace")
                    if error.stderr
                    else "",
                ),
            )
        except OSError as error:
            self.report_phone_error("Screenshot", error)
        else:
            self.add_history_entry("screenshot", local_path, f"captured from {serial}")
            self.phone_action_status.configure(text=f"Screenshot saved to {local_path}.")

    def toggle_screen_recording(self):
        if self.screen_record is not None:
            self.stop_screen_recording()
            return
        serial = self.selected_phone()
        if not serial:
            return
        local_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save phone screen recording",
            initialfile=f"phone-recording-{time.strftime('%Y%m%d-%H%M%S')}.mp4",
            defaultextension=".mp4",
            filetypes=[("MP4 video", "*.mp4")],
        )
        if not local_path:
            return
        remote_name = f"cam-rec-{os.getpid()}-{time.time_ns()}.mp4"
        remote_path = f"/sdcard/Movies/{remote_name}"
        try:
            self.run_adb(serial, "shell", "mkdir", "-p", "/sdcard/Movies", timeout=8)
            start = self.run_adb(
                serial,
                "shell",
                f"screenrecord --time-limit 180 {remote_path} >/dev/null 2>&1 & echo $!",
                timeout=8,
            )
            pid = start.stdout.strip().splitlines()[-1]
            if not pid.isdigit():
                raise ValueError(f"Could not start screen recording: {start.stdout.strip()}")
            time.sleep(1)
            self.run_adb(serial, "shell", "kill", "-0", pid, timeout=8)
        except (
            OSError,
            ValueError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error("Start screen recording", error)
            return
        self.screen_record = {
            "serial": serial,
            "pid": pid,
            "remote_path": remote_path,
            "local_path": local_path,
        }
        self.device_menu.configure(state="disabled")
        self.screen_record_button.configure(
            text="Stop and save phone screen recording", state="normal"
        )
        self.phone_action_status.configure(
            text=f"Screen recording on {serial} (up to 180 seconds). Click Stop and save when done."
        )
        self.root.after(170_000, self.stop_at_screen_record_limit)

    def stop_at_screen_record_limit(self):
        if self.screen_record is not None:
            self.phone_action_status.configure(
                text="Approaching Android's 180-second screen-recording limit; saving now."
            )
            self.stop_screen_recording()

    def stop_screen_recording(self):
        recording = self.screen_record
        if recording is None:
            return
        serial = recording["serial"]
        pid = recording["pid"]
        remote_path = recording["remote_path"]
        local_path = recording["local_path"]
        try:
            self.run_adb(serial, "shell", "kill", "-INT", pid, timeout=8)
            for _ in range(20):
                time.sleep(0.5)
                try:
                    self.run_adb(serial, "shell", "kill", "-0", pid, timeout=5)
                except subprocess.CalledProcessError:
                    break
            else:
                raise TimeoutError("Phone screen recorder did not stop in time.")
            self.run_transfer(serial, "pull", remote_path, local_path, timeout=180)
        except (
            OSError,
            TimeoutError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error("Stop/save screen recording", error)
            return
        self.add_history_entry(
            "recording", local_path, f"recorded from {serial}"
        )
        try:
            self.run_adb(serial, "shell", "rm", "--", remote_path, timeout=8)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.phone_action_status.configure(
                text=f"Recording saved to {local_path}; could not remove phone copy: {error}"
            )
        else:
            self.phone_action_status.configure(
                text=f"Phone screen recording saved to {local_path}."
            )
        self.screen_record = None
        self.update_phone_controls()

    def close_panel(self):
        if self.screen_record is not None:
            if not messagebox.askyesno(
                "Stop phone screen recording?",
                "A phone screen recording is running. Stop it and save before closing?",
                parent=self.root,
            ):
                return
            self.stop_screen_recording()
            if self.screen_record is not None:
                return
        self.root.destroy()

    def send_phone_key(self, label, keycode):
        serial = self.device_var.get()
        if serial not in self.devices:
            self.phone_action_status.configure(text="Select an authorized phone first.")
            return
        if keycode == 26 and not messagebox.askyesno(
            "Send Power key",
            "Send one Power key event to this phone? It may lock or wake the screen.",
            parent=self.root,
        ):
            return
        try:
            subprocess.run(
                [ADB, "-s", serial, "shell", "input", "keyevent", str(keycode)],
                check=True,
                capture_output=True,
                text=True,
                timeout=8,
            )
        except subprocess.TimeoutExpired:
            self.phone_action_status.configure(text="ADB timed out sending the key.")
        except subprocess.CalledProcessError as error:
            details = error.stderr.strip() or str(error)
            self.phone_action_status.configure(text=f"ADB could not send key: {details}")
        except OSError as error:
            self.phone_action_status.configure(text=f"Could not run ADB: {error}")
        else:
            self.phone_action_status.configure(
                text=f"Sent {label} (key event {keycode}) to {serial}."
            )

    def refresh(self):
        if WINDOWS:
            return
        recording = os.path.exists(SESSION_FILE)
        self.actions["start"].configure(state="disabled" if recording else "normal")
        for action in (
            "pause",
            "stop",
            "rotate",
            "switch",
            "layout",
            "zoom-in",
            "zoom-out",
            "zoom-reset",
        ):
            self.actions[action].configure(state="normal" if recording else "disabled")
        self.actions["pause"].configure(
            text="Resume recording" if os.path.exists(PAUSE_FILE) else "Pause / resume"
        )
        self.root.after(500, self.refresh)


def main():
    root = tk.Tk()
    from ui_branding import add_brand_watermark

    add_brand_watermark(root)
    ControlPanel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
