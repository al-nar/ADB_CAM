#!/usr/bin/env python3

import os
import re
import shlex
import shutil
import subprocess
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from urllib.parse import quote, urlparse


SCRIPT = Path(__file__).with_name("record-toggle.sh")
ADB = shutil.which("adb")
AAPT = shutil.which("aapt")
RUN_DIR = os.path.join(
    os.environ.get("XDG_RUNTIME_DIR", "/tmp"), f"screen_rec_{os.getuid()}"
)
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


class ControlPanel:
    def __init__(self, root):
        self.root = root
        root.title("CAM_REC controls")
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

        tk.Label(self.content, text="CAM_REC controls", font=("Sans", 16, "bold")).pack(
            anchor="w", padx=16, pady=(14, 2)
        )
        tk.Label(
            self.content,
            text="Click an action, or use its shortcut while recording.",
            fg="#555555",
        ).pack(anchor="w", padx=16, pady=(0, 10))

        self.actions = {}
        for label, command, description, shortcut in ROWS:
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
        keys_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        apps_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        files_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        settings_tab = tk.Frame(phone_tabs, padx=10, pady=10)
        phone_tabs.add(keys_tab, text="Keys & scrolling")
        phone_tabs.add(apps_tab, text="Apps")
        phone_tabs.add(files_tab, text="Files & capture")
        phone_tabs.add(settings_tab, text="Phone settings")
        self.phone_tabs = phone_tabs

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
            "Choose each file or save location when prompted.",
            (
                ("Send file to phone", self.push_file),
                ("Pull file from phone", self.pull_file),
                ("Open phone file", self.open_phone_file),
                ("Save phone screenshot", self.take_screenshot),
            ),
        )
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
            subprocess.Popen([str(SCRIPT), *command], start_new_session=True)
        except OSError as error:
            messagebox.showerror(
                "CAM_REC controls",
                f"Could not run {command[0]}:\n{error}",
                parent=self.root,
            )
        self.root.after(250, self.refresh)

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
                command=lambda value=serial: self.device_var.set(value),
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
        if self.screen_record is None:
            self.screen_record_button.configure(state=enabled)
        else:
            self.device_menu.configure(state="disabled")
            self.screen_record_button.configure(
                state="normal", text="Stop and save phone screen recording"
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

    def pull_file(self):
        serial = self.selected_phone()
        if not serial:
            return
        remote_path = simpledialog.askstring(
            "Pull file from phone",
            "Absolute phone path (for example /sdcard/Download/file.pdf):",
            parent=self.root,
        )
        if not remote_path:
            return
        if not remote_path.startswith("/") or "\n" in remote_path or "\r" in remote_path:
            messagebox.showerror(
                "Pull file from phone",
                "Enter an absolute phone path without line breaks.",
                parent=self.root,
            )
            return
        local_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save file on this computer",
            initialfile=Path(remote_path).name,
        )
        if not local_path:
            return
        try:
            self.run_adb(
                serial, "pull", remote_path, local_path, timeout=120
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Pull file", error)
        else:
            self.phone_action_status.configure(
                text=f"Pulled {remote_path} to {local_path}."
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

        def accept(_event=None):
            if _event is not None and _event.widget not in (app_list, search):
                return
            selection = app_list.curselection()
            if selection:
                selected.append(visible_apps[selection[0]])
                dialog.destroy()

        search_var.trace_add("write", filter_apps)
        app_list.bind("<Double-Button-1>", accept)
        search.bind("<Return>", lambda event: accept(event))
        filter_apps()

        buttons = tk.Frame(dialog)
        buttons.pack(fill="x", padx=12, pady=(4, 12))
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

    def open_url(self):
        serial = self.selected_phone()
        if not serial:
            return
        url = simpledialog.askstring(
            "Open URL on phone",
            "Enter an HTTP or HTTPS address:",
            parent=self.root,
        )
        if not url:
            return
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            messagebox.showerror(
                "Open URL on phone",
                "Enter a complete http:// or https:// address.",
                parent=self.root,
            )
            return
        url = quote(url, safe=":/?#[]@!$&'()*+,;=%")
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
            self.phone_action_status.configure(text=f"Opened URL on {serial}.")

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
        local_path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose file to send to phone",
        )
        if not local_path:
            return
        remote_dir = simpledialog.askstring(
            "Send file to phone",
            "Destination folder on phone:",
            initialvalue="/sdcard/Download/",
            parent=self.root,
        )
        if not remote_dir:
            return
        if not remote_dir.startswith("/") or "\n" in remote_dir or "\r" in remote_dir:
            messagebox.showerror(
                "Send file to phone",
                "Destination must be an absolute phone path without line breaks.",
                parent=self.root,
            )
            return
        if not messagebox.askyesno(
            "Confirm file transfer",
            f"Send {Path(local_path).name} to {remote_dir} on {serial}?",
            parent=self.root,
        ):
            return
        try:
            self.run_adb(serial, "push", local_path, remote_dir, timeout=180)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            self.report_phone_error("Send file", error)
        else:
            self.phone_action_status.configure(
                text=f"Sent {Path(local_path).name} to {remote_dir}."
            )

    def open_phone_file(self):
        serial = self.selected_phone()
        if not serial:
            return
        remote_path = simpledialog.askstring(
            "Open file on phone",
            "Absolute phone file path:",
            initialvalue="/sdcard/Download/",
            parent=self.root,
        )
        if not remote_path:
            return
        if not remote_path.startswith("/") or "\n" in remote_path or "\r" in remote_path:
            messagebox.showerror(
                "Open file on phone",
                "Enter an absolute phone path without line breaks.",
                parent=self.root,
            )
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
            self.run_adb(serial, "pull", remote_path, local_path, timeout=120)
        except (
            OSError,
            TimeoutError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ) as error:
            self.report_phone_error("Stop/save screen recording", error)
            return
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
    ControlPanel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
