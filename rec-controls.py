#!/usr/bin/env python3

import os
import re
import shutil
import subprocess
import tkinter as tk
import time
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog


SCRIPT = Path(__file__).with_name("record-toggle.sh")
ADB = shutil.which("adb")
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
        self.device_menu = tk.OptionMenu(phone, self.device_var, "")
        self.device_menu.pack(side="left", padx=8, pady=6)
        tk.Button(phone, text="Refresh phones", command=self.refresh_devices).pack(
            side="left", padx=(0, 8), pady=6
        )
        self.device_status = tk.Label(
            phone, text="Checking for authorized phones...", anchor="w"
        )
        self.device_status.pack(side="left", padx=4, pady=6)

        phone_keys = tk.LabelFrame(self.content, text="Send one key to the selected phone")
        phone_keys.pack(fill="x", padx=16, pady=(0, 14))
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

        phone_tools = tk.LabelFrame(self.content, text="Phone actions")
        phone_tools.pack(fill="x", padx=16, pady=(0, 8))
        phone_buttons = (
            ("Scroll page up", self.scroll_up),
            ("Scroll page down", self.scroll_down),
            ("Pull file from phone", self.pull_file),
            ("Install APK", self.install_apk),
            ("Uninstall app", self.uninstall_app),
            ("Take screenshot", self.take_screenshot),
        )
        self.phone_tool_buttons = []
        for index, (label, action) in enumerate(phone_buttons):
            button = tk.Button(
                phone_tools,
                text=label,
                state="disabled",
                command=action,
            )
            button.grid(row=index // 3, column=index % 3, padx=4, pady=4, sticky="ew")
            self.phone_tool_buttons.append(button)
        for column in range(3):
            phone_tools.grid_columnconfigure(column, weight=1)

        self.screen_record_button = tk.Button(
            self.content,
            text="Start phone screen recording",
            state="disabled",
            command=self.toggle_screen_recording,
        )
        self.screen_record_button.pack(fill="x", padx=16, pady=(0, 4))
        self.phone_action_status = tk.Label(
            self.content, text="", anchor="w", wraplength=760
        )
        self.phone_action_status.pack(fill="x", padx=16, pady=(0, 10))
        self.fit_initial_window()
        self.devices = []
        self.screen_record = None
        self.root.after(100, self.refresh_devices)
        self.refresh()
        self.root.protocol("WM_DELETE_WINDOW", self.close_panel)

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
            title="Choose APK to install",
            filetypes=[("Android packages", "*.apk"), ("All files", "*.*")],
        )
        if not apk_path:
            return
        if not messagebox.askyesno(
            "Install APK",
            f"Install this app on {serial}?\n\n{apk_path}",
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

    def uninstall_app(self):
        serial = self.selected_phone()
        if not serial:
            return
        package = simpledialog.askstring(
            "Uninstall app",
            "Android app package name (for example com.example.app):",
            parent=self.root,
        )
        if not package:
            return
        if not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", package):
            messagebox.showerror(
                "Uninstall app",
                "Enter a valid package name with no spaces or shell characters.",
                parent=self.root,
            )
            return
        if not messagebox.askyesno(
            "Confirm uninstall",
            f"Uninstall {package} for the current Android user on {serial}?",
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
                text=result.stdout.strip() or f"Uninstall command completed for {package}."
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
