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
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "_worker"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )


def controller(action):
    if not shutil.which("ffmpeg"):
        print("FFmpeg was not found. Install FFmpeg and add it to PATH.", file=sys.stderr)
        return 1

    endpoint = read_endpoint()
    if action == "start" and endpoint is None:
        start_worker()
        for _ in range(60):
            time.sleep(0.1)
            endpoint = read_endpoint()
            if endpoint is not None:
                break
        if endpoint is None:
            print("Could not start the recorder background process.", file=sys.stderr)
            return 1
    if endpoint is None:
        print("No recorder is running. Start with: record-toggle start", file=sys.stderr)
        return 1

    try:
        result = send_request(endpoint, action)
    except (OSError, ValueError, KeyError):
        if action == "start":
            STATE_FILE.unlink(missing_ok=True)
            start_worker()
            for _ in range(60):
                time.sleep(0.1)
                endpoint = read_endpoint()
                if endpoint is not None:
                    try:
                        result = send_request(endpoint, action)
                        break
                    except (OSError, ValueError, KeyError):
                        continue
            else:
                print("Could not connect to the recorder background process.", file=sys.stderr)
                return 1
        else:
            print("The recorder background process is not responding.", file=sys.stderr)
            return 1

    message = result.get("message", "")
    print(message)
    if result.get("path"):
        print(result["path"])
    return 0 if result.get("ok") else 1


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
    if len(sys.argv) != 2 or sys.argv[1] not in {"start", "pause", "stop", "status"}:
        print("Usage: record-toggle {start|pause|stop|status}", file=sys.stderr)
        return 2
    return controller(sys.argv[1])


if __name__ == "__main__":
    raise SystemExit(main())