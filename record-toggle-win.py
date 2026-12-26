#!/usr/bin/env python3
"""Windows screen-video recorder controlled with start/pause/stop commands."""

import datetime
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "CAM_REC"
STATE_FILE = APP_DIR / "worker.json"


def read_endpoint():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def send_request(endpoint, action):
    with socket.create_connection(("127.0.0.1", endpoint["port"]), timeout=3) as connection:
        connection.sendall((json.dumps({"token": endpoint["token"], "action": action}) + "\n").encode())
        with connection.makefile("r", encoding="utf-8") as response:
            return json.loads(response.readline())


def start_worker():
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    command = [sys.executable, "_worker"] if getattr(sys, "frozen", False) else [
        sys.executable, str(Path(__file__).resolve()), "_worker"
    ]
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )


def perform_action(action):
    if action == "start" and not shutil.which("ffmpeg"):
        return {"ok": False, "message": "FFmpeg is missing. Install it and add it to PATH."}
    endpoint = read_endpoint()
    if action == "start" and endpoint is None:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        start_worker()
        for _ in range(60):
            time.sleep(0.1)
            endpoint = read_endpoint()
            if endpoint is not None:
                break
        if endpoint is None:
            return {"ok": False, "message": "Could not start the recorder."}
    if endpoint is None:
        if action == "status":
            return {"ok": True, "message": "idle"}
        return {"ok": False, "message": "Recorder is not running. Start a recording first."}

    try:
        return send_request(endpoint, action)
    except (OSError, ValueError, KeyError):
        if action == "start":
            try:
                STATE_FILE.unlink(missing_ok=True)
                start_worker()
            except OSError as error:
                return {"ok": False, "message": f"Could not restart recorder: {error}"}
            for _ in range(60):
                time.sleep(0.1)
                endpoint = read_endpoint()
                if endpoint is not None:
                    try:
                        return send_request(endpoint, action)
                    except (OSError, ValueError, KeyError):
                        continue
            return {"ok": False, "message": "Could not connect to the recorder."}
        return {"ok": False, "message": "Recorder is not responding."}


def controller(action):
    result = perform_action(action)

    message = result.get("message", "")
    print(message)
    if result.get("path"):
        print(result["path"])
    return 0 if result.get("ok") else 1


def launch_feature(feature):
    executable_name = {
        "mirror": "CAM_REC-Mirror.exe",
        "controls": "CAM_REC-Phone-Controls.exe",
    }.get(feature)
    script_name = {
        "mirror": "windows-phone-mirror.py",
        "controls": "rec-controls.py",
    }.get(feature)
    if not executable_name:
        return {"ok": False, "message": f"Unknown AL-LINK feature: {feature}"}
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable).resolve().with_name(executable_name)
        command = [str(executable)]
    else:
        executable = Path(__file__).resolve().with_name(script_name)
        command = [sys.executable, str(executable)]
    try:
        subprocess.Popen(
            command,
            cwd=str(executable.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=(
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            ),
        )
    except OSError as error:
        return {"ok": False, "message": f"Could not open {feature}: {error}"}
    return {"ok": True, "message": f"Opening AL-LINK {feature}."}


def gui():
    import threading
    import tkinter as tk
    from tkinter import messagebox, ttk

    from ui_branding import add_brand_watermark

    root = tk.Tk()
    root.title("AL-LINK")
    root.geometry("540x560")
    root.minsize(480, 450)
    root.configure(background="#0b1118")
    add_brand_watermark(root)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10))
    style.configure("TFrame", background="#0b1118")
    style.configure("Card.TFrame", background="#121d27")
    style.configure("TLabel", background="#0b1118", foreground="#e8f0f3")
    style.configure("Muted.TLabel", background="#0b1118", foreground="#9eb2bd")
    style.configure("Card.TLabel", background="#121d27", foreground="#e8f0f3")
    style.configure("Eyebrow.TLabel", background="#0b1118", foreground="#5be0c3",
                    font=("Segoe UI", 9, "bold"))
    style.configure("Title.TLabel", background="#0b1118", foreground="#f2f7f8",
                    font=("Segoe UI Semibold", 23))
    style.configure("State.TLabel", background="#121d27", foreground="#5be0c3",
                    font=("Segoe UI Semibold", 13))
    style.configure("Primary.TButton", background="#5be0c3", foreground="#071d20",
                    borderwidth=0, padding=(18, 12), font=("Segoe UI Semibold", 11))
    style.map("Primary.TButton", background=[("active", "#76e8d1"), ("disabled", "#30434a")])
    style.configure("Secondary.TButton", background="#1d2c38", foreground="#e8f0f3",
                    borderwidth=0, padding=(14, 11))
    style.map("Secondary.TButton", background=[("active", "#294354"), ("disabled", "#16232c")])

    outer = ttk.Frame(root, padding=(28, 24))
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text="AL-LINK   /   WINDOWS DESKTOP SUITE",
              style="Eyebrow.TLabel").pack(anchor="w")
    ttk.Label(outer, text="AL-LINK", style="Title.TLabel").pack(anchor="w", pady=(5, 5))
    ttk.Label(outer, text="Mirror your phone, manage its tools, or record your desktop.",
              style="Muted.TLabel", wraplength=460).pack(anchor="w")
    feature_row = ttk.Frame(outer)
    feature_row.pack(fill="x", pady=(16, 0))

    def open_feature(feature):
        result = launch_feature(feature)
        if not result.get("ok"):
            messagebox.showerror("AL-LINK", result.get("message", "Could not open app."), parent=root)

    ttk.Button(
        feature_row, text="Mirror phone", style="Secondary.TButton",
        command=lambda: open_feature("mirror"),
    ).pack(side="left", fill="x", expand=True, padx=(0, 5))
    ttk.Button(
        feature_row, text="Phone tools", style="Secondary.TButton",
        command=lambda: open_feature("controls"),
    ).pack(side="left", fill="x", expand=True, padx=(5, 0))

    card = ttk.Frame(outer, style="Card.TFrame", padding=20)
    card.pack(fill="x", pady=(24, 0))
    state_text = tk.StringVar(value="READY")
    ttk.Label(card, textvariable=state_text, style="State.TLabel").pack(anchor="w")
    detail_text = tk.StringVar(value="Recordings are saved in your Videos folder.")
    ttk.Label(card, textvariable=detail_text, style="Card.TLabel",
              wraplength=430).pack(anchor="w", pady=(7, 18))

    busy = {"value": False}
    close_after_stop = {"value": False}
    action_buttons = {}

    def update_buttons(state):
        state = state.lower()
        action_buttons["start"].configure(state="disabled" if busy["value"] or state in {"recording", "paused"} else "normal")
        action_buttons["pause"].configure(state="normal" if not busy["value"] and state in {"recording", "paused"} else "disabled")
        action_buttons["stop"].configure(state="normal" if not busy["value"] and state in {"recording", "paused"} else "disabled")
        action_buttons["pause"].configure(text="Resume" if state == "paused" else "Pause")

    def result_message(action, result):
        busy["value"] = False
        state = action if result.get("ok") and action in {"start", "pause"} else result.get("state", "idle")
        if action == "pause" and result.get("ok"):
            state = "paused" if state_text.get() == "RECORDING" else "recording"
        elif action == "start" and result.get("ok"):
            state = "recording"
        elif action == "stop" and result.get("ok"):
            state = "idle"
        state_text.set(state.upper())
        detail = result.get("message", "")
        if result.get("path"):
            detail = f"Saved to {result['path']}"
        detail_text.set(detail or "Ready to record.")
        if not result.get("ok") and action != "status":
            messagebox.showerror("AL-LINK", detail or "The recorder could not complete that action.", parent=root)
        update_buttons(state)
        if action == "stop" and result.get("ok") and result.get("path"):
            open_videos.configure(state="normal")
        elif action == "start":
            open_videos.configure(state="normal")
        if close_after_stop["value"]:
            if result.get("ok"):
                root.destroy()
            else:
                close_after_stop["value"] = False

    def run_action(action):
        if busy["value"]:
            return
        busy["value"] = True
        update_buttons(state_text.get())

        def work():
            try:
                result = perform_action(action)
            except Exception as error:
                result = {"ok": False, "message": str(error)}
            root.after(0, result_message, action, result)

        threading.Thread(target=work, daemon=True).start()

    actions = ttk.Frame(card, style="Card.TFrame")
    actions.pack(fill="x")
    action_buttons["start"] = ttk.Button(actions, text="Start recording",
                                         style="Primary.TButton",
                                         command=lambda: run_action("start"))
    action_buttons["start"].pack(fill="x")
    row = ttk.Frame(actions, style="Card.TFrame")
    row.pack(fill="x", pady=(9, 0))
    action_buttons["pause"] = ttk.Button(row, text="Pause", style="Secondary.TButton",
                                         command=lambda: run_action("pause"))
    action_buttons["pause"].pack(side="left", fill="x", expand=True, padx=(0, 5))
    action_buttons["stop"] = ttk.Button(row, text="Stop & save", style="Secondary.TButton",
                                        command=lambda: run_action("stop"))
    action_buttons["stop"].pack(side="left", fill="x", expand=True, padx=(5, 0))

    footer = ttk.Frame(outer)
    footer.pack(fill="x", pady=(16, 0))
    open_videos = ttk.Button(footer, text="Open Videos folder", style="Secondary.TButton",
                             command=lambda: os.startfile(
                                 Path(os.environ.get("REC_OUT_DIR", str(Path.home() / "Videos"))).expanduser()
                             ))
    open_videos.pack(side="left")
    ttk.Label(footer, text="FFmpeg required · PC video only",
              style="Muted.TLabel").pack(side="right", pady=(9, 0))

    def close_app():
        if state_text.get() in {"RECORDING", "PAUSED"}:
            keep_recording = messagebox.askyesno(
                "Recording in progress",
                "Keep recording in the background after closing this window?",
                parent=root,
            )
            if not keep_recording:
                close_after_stop["value"] = True
                run_action("stop")
                return
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_app)

    def poll_status():
        if busy["value"]:
            root.after(1500, poll_status)
            return

        def work():
            result = perform_action("status")
            state = result.get("message", "unavailable").lower()
            root.after(0, apply_status, state, result)

        threading.Thread(target=work, daemon=True).start()

    def apply_status(state, result):
        if state in {"recording", "paused", "idle"}:
            if not busy["value"]:
                state_text.set("READY" if state == "idle" else state.upper())
                update_buttons(state)
        elif not result.get("ok"):
            state_text.set("CHECK RECORDER")
            detail_text.set(result.get("message", "Recorder status unavailable."))
        root.after(1500, poll_status)

    root.after(150, poll_status)
    root.mainloop()


def ffmpeg_error(log_path):
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-8:]) or "FFmpeg did not produce output."
    except OSError:
        return "FFmpeg did not produce output."


class Recorder:
    def __init__(self):
        self.state = "idle"
        self.process = None
        self.segments = []
        self.work_dir = None
        self.log_path = None

    def start_segment(self):
        segment = self.work_dir / f"segment_{len(self.segments) + 1:04d}.mkv"
        log = open(self.log_path, "a", encoding="utf-8", errors="replace")
        command = [
            shutil.which("ffmpeg") or "ffmpeg",
            "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "gdigrab", "-framerate", "30", "-i", "desktop",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-f", "matroska", str(segment),
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=log,
            creationflags=flags,
        )
        time.sleep(1)
        if self.process.poll() is not None:
            self.process = None
            log.close()
            return False
        self.state = "recording"
        return True

    def finish_segment(self):
        if self.process is None:
            return True
        process = self.process
        self.process = None
        try:
            if process.poll() is None and process.stdin:
                process.stdin.write(b"q\n")
                process.stdin.flush()
            if process.stdin:
                process.stdin.close()
            process.wait(timeout=20)
        except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
            return False
        segment = self.work_dir / f"segment_{len(self.segments) + 1:04d}.mkv"
        if segment.is_file() and segment.stat().st_size:
            self.segments.append(segment)
            return True
        return False

    def begin(self):
        if self.state in {"recording", "paused"}:
            return {"ok": False, "message": "A recording is already active."}
        self.work_dir = Path(tempfile.mkdtemp(prefix="cam-rec-", dir=APP_DIR))
        self.log_path = self.work_dir / "ffmpeg.log"
        self.segments = []
        if not self.start_segment():
            message = ffmpeg_error(self.log_path)
            self.state = "idle"
            return {"ok": False, "message": f"Could not start capture:\n{message}"}
        return {"ok": True, "message": "Recording started. Use pause or stop to control it."}

    def pause(self):
        if self.state == "recording" and self.finish_segment():
            self.state = "paused"
            return {"ok": True, "message": "Recording paused."}
        if self.state == "paused":
            if self.start_segment():
                return {"ok": True, "message": "Recording resumed."}
        return {"ok": False, "message": "There is no active recording to pause or resume."}

    def finish(self):
        if self.state not in {"recording", "paused"}:
            return {"ok": False, "message": "There is no active recording to stop."}
        if self.state == "recording" and not self.finish_segment():
            self.state = "idle"
            return {"ok": False, "message": f"Could not finalize the video. Log: {self.log_path}"}

        output_dir = Path(os.environ.get("REC_OUT_DIR", str(Path.home() / "Videos"))).expanduser()
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        output = output_dir / f"recording_{stamp}_{time.time_ns() % 1_000_000:06d}.mp4"
        listing = self.work_dir / "segments.txt"
        entries = [f"file '{str(path.resolve()).replace(chr(92), '/').replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for path in self.segments]
        listing.write_text("\n".join(entries) + "\n", encoding="utf-8")
        result = subprocess.run(
            [shutil.which("ffmpeg") or "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(output)],
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.state = "idle"
        if result.returncode:
            return {"ok": False, "message": f"Could not join video segments: {result.stderr.strip()}\nTemporary files: {self.work_dir}"}
        shutil.rmtree(self.work_dir, ignore_errors=True)
        return {"ok": True, "message": "Recording saved:", "path": str(output)}

    def request(self, action):
        if action == "start":
            return self.begin()
        if action == "pause":
            return self.pause()
        if action == "stop":
            return self.finish()
        if action == "status":
            return {"ok": True, "message": self.state}
        return {"ok": False, "message": "Unknown command."}


def worker():
    APP_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.unlink(missing_ok=True)
    token = secrets.token_urlsafe(32)
    recorder = Recorder()
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    server.settimeout(0.5)
    endpoint = {"port": server.getsockname()[1], "token": token}
    temporary_state = STATE_FILE.with_suffix(".tmp")
    temporary_state.write_text(json.dumps(endpoint), encoding="utf-8")
    os.replace(temporary_state, STATE_FILE)
    shutdown = False
    try:
        while not shutdown:
            if recorder.state == "recording" and recorder.process and recorder.process.poll() is not None:
                recorder.state = "error"
            try:
                connection, _ = server.accept()
            except socket.timeout:
                continue
            with connection:
                stream = connection.makefile("rwb")
                try:
                    request = json.loads(stream.readline().decode("utf-8"))
                    if not secrets.compare_digest(str(request.get("token", "")), token):
                        response = {"ok": False, "message": "Invalid local control token."}
                    else:
                        action = request.get("action", "")
                        response = recorder.request(action)
                        shutdown = action == "stop" and response.get("ok", False)
                    stream.write((json.dumps(response) + "\n").encode("utf-8"))
                    stream.flush()
                except (json.JSONDecodeError, OSError, TypeError):
                    stream.write(b'{"ok":false,"message":"Invalid request."}\n')
                    stream.flush()
    finally:
        server.close()
        STATE_FILE.unlink(missing_ok=True)


def main():
    if os.name != "nt":
        print("This backend is for native Windows. Use install.sh on Linux.", file=sys.stderr)
        return 1
    if len(sys.argv) == 2 and sys.argv[1] == "_worker":
        worker()
        return 0
    if len(sys.argv) == 1:
        gui()
        return 0
    if len(sys.argv) == 2 and sys.argv[1] in {"mirror", "controls"}:
        result = launch_feature(sys.argv[1])
        print(result.get("message", ""))
        return 0 if result.get("ok") else 1
    if len(sys.argv) != 2 or sys.argv[1] not in {
        "start", "pause", "stop", "status"
    }:
        print(
            "Usage: camrec [mirror|controls|start|pause|stop|status]",
            file=sys.stderr,
        )
        return 2
    return controller(sys.argv[1])


if __name__ == "__main__":
    raise SystemExit(main())