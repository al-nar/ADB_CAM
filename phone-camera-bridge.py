#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import secrets
import signal
import socket
import struct
import subprocess
import sys
import threading
import time


CONTROL_SOCKET = os.environ.get(
    "CAMREC_CAMERA_CONTROL_SOCKET",
    str(pathlib.Path(
        os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/camrec-{os.getuid()}"
    ) / "camrec-camera.sock"),
)
CAMERA_STREAM_PORT = 28746
MAX_FRAME_SIZE = 8 * 1024 * 1024
SOCKET_BUFFER_SIZE = 128 * 1024
FRAME_WIDTH = 1280
FRAME_HEIGHT = 720
active_ffmpeg = None


def stop_active_ffmpeg(_signum, _frame):
    if active_ffmpeg is not None and active_ffmpeg.poll() is None:
        active_ffmpeg.terminate()
    raise SystemExit(128 + _signum)


def control(request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        connection.connect(CONTROL_SOCKET)
        connection.sendall((json.dumps(request) + "\n").encode())
        response = connection.makefile("rb").readline(16384)
    if not response:
        raise RuntimeError("The CAM_REC phone receiver closed its local control connection.")
    result = json.loads(response)
    if result.get("ok") is False:
        raise RuntimeError(result.get("error", "Camera request failed."))
    return result


def stream(device_id, device, video_device):
    global active_ffmpeg
    signal.signal(signal.SIGTERM, stop_active_ffmpeg)
    signal.signal(signal.SIGINT, stop_active_ffmpeg)
    token = secrets.token_hex(16)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("0.0.0.0", CAMERA_STREAM_PORT))
    listener.listen(1)
    listener.settimeout(0.5)
    port = listener.getsockname()[1]
    ffmpeg = None
    progress_thread = None
    first_output_frame = threading.Event()
    requested = False
    try:
        control({
            "action": "start",
            "id": device_id,
            "host": device["host"],
            "port": port,
            "token": token,
        })
        requested = True
        deadline = time.monotonic() + 25
        connection = None
        while connection is None:
            try:
                connection, address = listener.accept()
            except socket.timeout:
                status = control({"action": "status", "token": token}).get("status")
                if status and status.startswith("ERROR"):
                    raise RuntimeError(status.removeprefix("ERROR").strip())
                if time.monotonic() >= deadline:
                    detail = f" Last phone status: {status}." if status else ""
                    raise RuntimeError("Timed out waiting for the phone camera." + detail)
        with connection:
            connection.setsockopt(
                socket.SOL_SOCKET, socket.SO_RCVBUF, SOCKET_BUFFER_SIZE
            )
            connection.settimeout(15)
            reader = connection.makefile("rb")
            expected = f"CAMREC-CAMERA/1 {token}\n".encode("ascii")
            if reader.readline(128) != expected:
                raise RuntimeError(f"Rejected an unauthenticated phone camera stream from {address[0]}.")
            connection.sendall(b"OK\n")
            ffmpeg = subprocess.Popen(
                [
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning",
                    "-fflags", "nobuffer", "-flags", "low_delay", "-threads", "1",
                    "-thread_queue_size", "1", "-f", "mjpeg", "-framerate", "30",
                    "-probesize", "32", "-analyzeduration", "0",
                    "-stats_period", "0.1", "-progress", "pipe:1",
                    "-use_wallclock_as_timestamps", "1", "-i", "pipe:0",
                    "-an", "-vf",
                    f"scale={FRAME_WIDTH}:{FRAME_HEIGHT}:force_original_aspect_ratio=decrease,"
                    f"pad={FRAME_WIDTH}:{FRAME_HEIGHT}:(ow-iw)/2:(oh-ih)/2",
                    "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
                    "-f", "v4l2", video_device,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=sys.stderr,
            )
            active_ffmpeg = ffmpeg

            def read_ffmpeg_progress():
                for line in ffmpeg.stdout:
                    if line.startswith(b"frame="):
                        value = line.partition(b"=")[2].strip()
                        if value.isdigit() and int(value) > 0:
                            first_output_frame.set()

            progress_thread = threading.Thread(
                target=read_ffmpeg_progress, daemon=True
            )
            progress_thread.start()
            frame_count = 0
            first_frame_deadline = None
            ready_reported = False
            while True:
                header = reader.read(4)
                if not header:
                    break
                if len(header) != 4:
                    raise RuntimeError("Phone camera sent an incomplete frame header.")
                frame_size = struct.unpack(">I", header)[0]
                if not 4 <= frame_size <= MAX_FRAME_SIZE:
                    raise RuntimeError(f"Phone camera sent an invalid frame size: {frame_size}.")
                remaining = frame_size
                while remaining:
                    chunk = reader.read(min(65536, remaining))
                    if not chunk:
                        raise RuntimeError("Phone camera disconnected in the middle of a frame.")
                    ffmpeg.stdin.write(chunk)
                    remaining -= len(chunk)
                ffmpeg.stdin.flush()
                if frame_count == 0:
                    first_frame_deadline = time.monotonic() + 5
                frame_count += 1
                if not ready_reported:
                    if first_output_frame.is_set():
                        print("STREAM_READY", flush=True)
                        ready_reported = True
                    elif time.monotonic() >= first_frame_deadline:
                        raise RuntimeError(
                            f"FFmpeg did not output a camera frame to {video_device}."
                        )
            if frame_count == 0:
                raise RuntimeError("Phone camera closed without sending a frame.")
    finally:
        listener.close()
        if requested:
            try:
                control({"action": "finish", "token": token})
            except (OSError, ValueError, RuntimeError):
                pass
        if ffmpeg is not None:
            active_ffmpeg = None
            if ffmpeg.stdin:
                ffmpeg.stdin.close()
            try:
                ffmpeg.wait(timeout=3)
            except subprocess.TimeoutExpired:
                ffmpeg.terminate()
                try:
                    ffmpeg.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    ffmpeg.kill()
                    ffmpeg.wait()
            if progress_thread is not None:
                progress_thread.join(timeout=1)


def main():
    parser = argparse.ArgumentParser(description="Bridge a CAM_REC phone camera to V4L2.")
    parser.add_argument("--list", action="store_true", help="list connected CAM_REC phones")
    parser.add_argument("--stream", metavar="DEVICE_ID", help="stream a connected phone")
    parser.add_argument("--switch", metavar="DEVICE_ID", help="switch the active phone camera")
    parser.add_argument("--video-device", default="/dev/video10")
    args = parser.parse_args()
    try:
        if args.list:
            print(json.dumps(control({"action": "list"})))
            return 0
        if args.switch:
            print(json.dumps(control({"action": "switch-camera", "id": args.switch})))
            return 0
        if args.stream:
            devices = control({"action": "list"}).get("devices", [])
            device = next((item for item in devices if item["id"] == args.stream), None)
            if device is None:
                raise RuntimeError("The selected CAM_REC phone is no longer connected.")
            stream(args.stream, device, args.video_device)
            return 0
        parser.error("Choose --list or --stream DEVICE_ID.")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"CAM_REC phone camera: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
