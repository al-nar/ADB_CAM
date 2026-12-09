#!/usr/bin/env python3
"""Windows receiver and interactive viewer for CAM_REC Android mirroring."""

import base64
import http.server
import ipaddress
import io
import pathlib
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import av
import psutil
from PIL import Image, ImageTk


APP_NAME = "CAM_REC Phone Mirror"
DEFAULT_PORT = 28743
APK_PORT = 28744
MAX_PACKET_SIZE = 8 * 1024 * 1024
MAX_STATUS_SIZE = 4096
STATUS_PACKET_MARKER = -1


def bundled_path(filename):
    root = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent))
    return root / filename


def receive_exact(connection, size):
    chunks = bytearray()
    while len(chunks) < size:
        chunk = connection.recv(size - len(chunks))
        if not chunk:
            return None
        chunks.extend(chunk)
    return bytes(chunks)


def local_ipv4_addresses():
    addresses = set()
    for interface_addresses in psutil.net_if_addrs().values():
        for interface_address in interface_addresses:
            if interface_address.family != socket.AF_INET:
                continue
            address = ipaddress.ip_address(interface_address.address)
            if not address.is_loopback:
                addresses.add(str(address))
    return sorted(addresses)


class PhoneMirror:
    def __init__(self, port=DEFAULT_PORT):
        self.port = port
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.geometry("900x760")
        self.root.minsize(360, 480)
        self.root.configure(background="#0b1118")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<KeyPress>", self.on_key)
        self.root.bind("<F10>", lambda _event: self.toggle_cutout())
        self.root.bind("<F11>", lambda _event: self.toggle_fullscreen())

        self.connection = None
        self.send_lock = threading.Lock()
        self.closed = False
        self.cutout_mode = False
        self.fullscreen = False
        self.fullscreen_before_cutout = False
        self.normal_geometry = None
        self.frame_image = None
        self.frame_size = (0, 0)
        self.photo = None
        self.display_rect = (0, 0, 1, 1)
        self.scroll_position = 0.5
        self.scrollbar_drag_y = None
        self.press_state = None
        self.cutout_move_started = False
        self.recording = None
        self.recording_path = None
        self.server = None
        self.apk_server = None
        self.pin = f"{secrets.randbelow(1_000_000):06d}"

        self.build_ui()
        self.root.after(30, self.draw_frame)
        self.root.after(33, self.schedule_draw)
        threading.Thread(target=self.serve, daemon=True).start()

    def build_ui(self):
        self.toolbar = ttk.Frame(self.root, padding=8)
        self.toolbar.pack(fill="x")
        for label, command in (
            ("Back", "BACK"),
            ("Home", "HOME"),
            ("Recents", "RECENTS"),
        ):
            ttk.Button(
                self.toolbar, text=label,
                command=lambda action=command: self.send_command(action),
            ).pack(side="left", padx=2)
        ttk.Button(self.toolbar, text="Fit", command=self.fit_phone).pack(
            side="left", padx=(8, 2)
        )
        ttk.Button(self.toolbar, text="Fullscreen (F11)",
                   command=self.toggle_fullscreen).pack(side="left", padx=2)
        ttk.Button(self.toolbar, text="Cutout (F10)",
                   command=self.toggle_cutout).pack(side="left", padx=2)
        ttk.Button(self.toolbar, text="Screenshot",
                   command=self.save_screenshot).pack(side="left", padx=2)
        self.record_button = ttk.Button(
            self.toolbar, text="Record", command=self.toggle_recording
        )
        self.record_button.pack(side="left", padx=2)
        self.tools_button = ttk.Menubutton(self.toolbar, text="Tools")
        self.tools_menu = tk.Menu(self.tools_button, tearoff=False)
        self.tools_menu.add_command(
            label="Phone controls and ADB tools…", command=self.open_phone_tools
        )
        self.tools_menu.add_command(
            label="Send PC clipboard text…", command=self.send_clipboard
        )
        self.tools_button.configure(menu=self.tools_menu)
        self.tools_button.pack(side="right", padx=2)

        self.status = tk.StringVar(value="Starting phone-mirror receiver…")
        self.status_label = ttk.Label(
            self.root,
            textvariable=self.status,
            padding=(10, 5),
            wraplength=880,
            justify="left",
        )
        self.status_label.pack(fill="x", side="bottom")
        self.canvas = tk.Canvas(
            self.root, background="#070b0f", highlightthickness=0, takefocus=True
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self.draw_frame())
        self.canvas.bind("<ButtonPress-1>", self.pointer_down)
        self.canvas.bind("<ButtonRelease-1>", self.pointer_up)
        self.canvas.bind("<B1-Motion>", self.pointer_move)
        self.canvas.bind("<ButtonPress-3>", self.pointer_down)
        self.canvas.bind("<ButtonRelease-3>", self.pointer_up)
        self.canvas.bind("<B3-Motion>", self.pointer_move)
        self.canvas.bind("<MouseWheel>", self.on_mousewheel)

    def serve(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.settimeout(1)
        try:
            server.bind(("0.0.0.0", self.port))
            server.listen(1)
        except OSError as error:
            self.root.after(0, self.show_error, f"Could not listen on port {self.port}: {error}")
            server.close()
            return
        self.server = server
        addresses = local_ipv4_addresses()
        self.root.after(0, self.status.set, self.waiting_message(addresses))
        self.start_apk_server(addresses)
        while not self.closed:
            try:
                connection, address = server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if not self.pair(connection, address):
                connection.close()
                continue
            self.root.after(0, self.attach, connection, address[0])

    def waiting_message(self, addresses):
        ips = ", ".join(addresses) if addresses else "not detected"
        message = f"Waiting for phone · IPs: {ips} · Port: {self.port} · PIN: {self.pin}"
        if self.apk_server is not None and addresses:
            apk_urls = ", ".join(
                f"http://{address}:{APK_PORT}/direct-mirror.apk"
                for address in addresses
            )
            message += f"\nAPK: {apk_urls}"
        return message

    def pair(self, connection, address):
        try:
            connection.settimeout(8)
            handshake = bytearray()
            while not handshake.endswith(b"\n") and len(handshake) <= 64:
                chunk = connection.recv(1)
                if not chunk:
                    return False
                handshake.extend(chunk)
            expected = f"CAMREC/1 {self.pin}\n".encode("ascii")
            if not secrets.compare_digest(bytes(handshake), expected):
                response = (
                    b"ERR PIN\n"
                    if bytes(handshake).startswith(b"CAMREC/1 ")
                    else b"ERR PROTOCOL\n"
                )
                connection.sendall(response)
                self.root.after(0, self.status.set, f"Rejected pairing from {address[0]}")
                return False
            connection.sendall(b"OK\n")
            connection.settimeout(None)
            return True
        except OSError:
            return False

    def start_apk_server(self, addresses):
        apk_path = bundled_path("direct-mirror.apk")
        if not apk_path.is_file():
            return

        class ApkHandler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(apk_path.parent), **kwargs)

            def do_GET(self):
                if self.path not in ("/", "/direct-mirror.apk"):
                    self.send_error(404)
                    return
                self.path = "/direct-mirror.apk"
                super().do_GET()

            def log_message(self, _format, *_args):
                pass

        try:
            server = http.server.ThreadingHTTPServer(("0.0.0.0", APK_PORT), ApkHandler)
        except OSError:
            return
        self.apk_server = server
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.root.after(0, self.status.set, self.waiting_message(addresses))

    def attach(self, connection, address):
        if self.closed:
            connection.close()
            return
        if self.connection is not None:
            try:
                self.connection.close()
            except OSError:
                pass
        self.connection = connection
        self.status.set(f"Connected to phone · {address}")
        self.send_command("HELLO 1")
        threading.Thread(target=self.read_stream, args=(connection,), daemon=True).start()

    def read_stream(self, connection):
        decoder = av.CodecContext.create("h264", "r")
        message = "Phone disconnected · waiting to reconnect"
        try:
            while not self.closed and self.connection is connection:
                header = receive_exact(connection, 4)
                if header is None:
                    break
                size = struct.unpack(">i", header)[0]
                if size == STATUS_PACKET_MARKER:
                    length_bytes = receive_exact(connection, 4)
                    if length_bytes is None:
                        break
                    status_size = struct.unpack(">I", length_bytes)[0]
                    if not 0 < status_size <= MAX_STATUS_SIZE:
                        raise ValueError(f"Invalid phone status size: {status_size}")
                    status_data = receive_exact(connection, status_size)
                    if status_data is None:
                        break
                    self.root.after(0, self.handle_phone_status, status_data.decode("utf-8", "replace"))
                    continue
                if not 0 < size <= MAX_PACKET_SIZE:
                    raise ValueError(f"Invalid phone video packet size: {size}")
                packet_data = receive_exact(connection, size)
                if packet_data is None:
                    break
                if self.recording is not None:
                    try:
                        self.recording.write(packet_data)
                    except OSError:
                        self.root.after(0, self.stop_recording, False)
                for packet in decoder.parse(packet_data):
                    for frame in decoder.decode(packet):
                        image = frame.to_image().convert("RGB")
                        self.root.after(0, self.update_frame, image, frame.width, frame.height)
        except (OSError, ValueError, av.error.FFmpegError) as error:
            message = f"Phone stream ended · {error}"
        finally:
            if self.connection is connection:
                self.connection = None
                try:
                    connection.close()
                except OSError:
                    pass
                if not self.closed:
                    self.root.after(0, self.status.set, message)

    def handle_phone_status(self, message):
        parts = message.split()
        if not parts or parts[0] != "STATUS":
            return
        values = dict(part.split("=", 1) for part in parts[1:] if "=" in part)
        controls = "controls ready" if values.get("controls") == "1" else "enable phone controls"
        self.status.set(
            f"LIVE · {values.get('battery', '?')}% · "
            f"{values.get('orientation', 'unknown')} · "
            f"{values.get('resolution', '—')} · {controls}"
        )

    def send_command(self, command):
        connection = self.connection
        if connection is None:
            return False
        try:
            with self.send_lock:
                connection.sendall((command + "\n").encode("ascii"))
            return True
        except OSError:
            self.status.set("Phone disconnected")
            return False

    def image_rectangle(self):
        width, height = self.frame_size
        canvas_width, canvas_height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if not width or not height or not canvas_width or not canvas_height:
            return 0, 0, canvas_width, canvas_height
        scale = min(canvas_width / width, canvas_height / height)
        shown_width, shown_height = width * scale, height * scale
        return (
            (canvas_width - shown_width) / 2,
            (canvas_height - shown_height) / 2,
            shown_width,
            shown_height,
        )

    def scrollbar_geometry(self):
        left, top, width, height = self.image_rectangle()
        track_top = top + height * 0.07
        track_height = height * 0.86
        thumb_height = min(42, max(22, track_height * 0.1))
        thumb_top = track_top + (track_height - thumb_height) * self.scroll_position
        return left + width - 8, track_top, 5, track_height, thumb_top, thumb_height

    def draw_frame(self):
        if self.closed:
            return
        self.canvas.delete("phone-image")
        if self.frame_image is not None:
            left, top, width, height = self.image_rectangle()
            shown = self.frame_image.resize(
                (max(1, round(width)), max(1, round(height))),
                Image.Resampling.LANCZOS,
            )
            self.photo = ImageTk.PhotoImage(shown)
            self.canvas.create_image(
                left, top, image=self.photo, anchor="nw", tags="phone-image"
            )
            self.display_rect = (left, top, width, height)
            rail_x, rail_top, rail_width, rail_height, thumb_top, thumb_height = (
                self.scrollbar_geometry()
            )
            self.canvas.create_line(
                rail_x + rail_width / 2,
                rail_top,
                rail_x + rail_width / 2,
                rail_top + rail_height,
                fill="#111d25",
                width=rail_width,
                tags="phone-image",
            )
            self.canvas.create_line(
                rail_x + rail_width / 2,
                thumb_top,
                rail_x + rail_width / 2,
                thumb_top + thumb_height,
                fill="#6fe4d0",
                width=rail_width + 2,
                capstyle="round",
                tags="phone-image",
            )
    def schedule_draw(self):
        if self.closed:
            return
        self.draw_frame()
        self.root.after(33, self.schedule_draw)

    def update_frame(self, image, width, height):
        if self.closed:
            return
        self.frame_image = image
        self.frame_size = (width, height)
        self.canvas.focus_set()
        if self.cutout_mode and not self.normal_geometry:
            scale = min(640 / height, 420 / width)
            self.root.geometry(f"{round(width * scale)}x{round(height * scale)}")

    def normalized_point(self, x, y):
        left, top, width, height = self.image_rectangle()
        if width <= 0 or height <= 0:
            return None
        nx, ny = (x - left) / width, (y - top) / height
        if not 0 <= nx <= 1 or not 0 <= ny <= 1:
            return None
        return round(nx * 10000), round(ny * 10000)

    def scrollbar_hit(self, x, y):
        left, top, width, height, _thumb_top, _thumb_height = self.scrollbar_geometry()
        return left - 9 <= x <= left + width + 5 and top <= y <= top + height

    def send_scrollbar_step(self, direction, y):
        left, top, width, height = self.image_rectangle()
        point = self.normalized_point(left + width * 0.88, min(top + height, max(top, y)))
        if point:
            self.send_command(f"SCROLL {point[0]} {point[1]} {direction}")

    def pointer_down(self, event):
        if event.num == 1 and self.scrollbar_hit(event.x, event.y):
            left, top, _width, track_height, thumb_top, thumb_height = self.scrollbar_geometry()
            if thumb_top <= event.y <= thumb_top + thumb_height:
                self.scrollbar_drag_y = event.y
            else:
                direction = "DOWN" if event.y > thumb_top else "UP"
                self.scroll_position = min(
                    1,
                    max(0, (event.y - top - thumb_height / 2) / (track_height - thumb_height)),
                )
                self.send_scrollbar_step(direction, event.y)
                self.draw_frame()
            return "break"
        point = self.normalized_point(event.x, event.y)
        if point is None:
            return "break"
        self.press_state = (
            event.num,
            point,
            event.x_root,
            event.y_root,
            time.monotonic(),
            self.root.winfo_x(),
            self.root.winfo_y(),
        )
        self.cutout_move_started = False
        return "break"

    def pointer_move(self, event):
        if self.scrollbar_drag_y is not None:
            _left, top, _width, track_height, _thumb_top, thumb_height = self.scrollbar_geometry()
            delta = event.y - self.scrollbar_drag_y
            step_distance = max(24, track_height * 0.16)
            steps = int(abs(delta) / step_distance)
            if steps:
                direction = "DOWN" if delta > 0 else "UP"
                for _ in range(steps):
                    self.send_scrollbar_step(direction, event.y)
                self.scrollbar_drag_y += (1 if delta > 0 else -1) * steps * step_distance
            self.scroll_position = min(
                1,
                max(0, (event.y - top - thumb_height / 2) / (track_height - thumb_height)),
            )
            self.draw_frame()
            return "break"
        if self.press_state is None:
            return None
        button, _point, root_x, root_y, pressed_at, window_x, window_y = self.press_state
        if (
            self.cutout_mode
            and button == 1
            and not self.cutout_move_started
            and time.monotonic() - pressed_at >= 0.25
            and abs(event.x_root - root_x) + abs(event.y_root - root_y) >= 8
        ):
            self.cutout_move_started = True
        if self.cutout_move_started:
            self.root.geometry(
                f"+{round(window_x + event.x_root - root_x)}+"
                f"{round(window_y + event.y_root - root_y)}"
            )
            return "break"
        return None

    def pointer_up(self, event):
        if event.num == 1 and self.scrollbar_drag_y is not None:
            self.scrollbar_drag_y = None
            return "break"
        if self.press_state is None:
            return None
        button, start, root_x, root_y, _pressed_at, _window_x, _window_y = self.press_state
        end = self.normalized_point(event.x, event.y)
        moved = abs(event.x_root - root_x) + abs(event.y_root - root_y) >= 160
        self.press_state = None
        if self.cutout_move_started:
            self.cutout_move_started = False
            return "break"
        if end is None:
            return "break"
        if button == 3 or moved:
            self.send_command(f"SWIPE {start[0]} {start[1]} {end[0]} {end[1]} 350")
            self.scroll_position = min(1, max(0, self.scroll_position + (start[1] - end[1]) / 10000 * 0.8))
        else:
            self.send_command(f"TAP {end[0]} {end[1]}")
        self.canvas.focus_set()
        self.draw_frame()
        return "break"

    def on_mousewheel(self, event):
        point = self.normalized_point(event.x, event.y)
        if point:
            direction = "DOWN" if event.delta > 0 else "UP"
            self.send_command(f"SCROLL {point[0]} {point[1]} {direction}")
            self.scroll_position = min(
                1, max(0, self.scroll_position + (0.07 if direction == "UP" else -0.07))
            )
            self.draw_frame()
        return "break"

    def on_key(self, event):
        if event.keysym == "F10":
            self.toggle_cutout()
            return "break"
        if event.keysym == "F11":
            self.toggle_fullscreen()
            return "break"
        if event.keysym == "Escape":
            self.send_command("BACK")
            return "break"
        if event.keysym == "Home":
            self.send_command("HOME")
            return "break"
        if event.keysym == "BackSpace":
            self.send_command("EDIT_BACKSPACE")
            return "break"
        if event.keysym == "Delete":
            self.send_command("EDIT_DELETE")
            return "break"
        if event.keysym == "Return":
            self.send_command("EDIT_NEWLINE" if event.state & 0x0001 else "EDIT_ENTER")
            return "break"
        if event.state & 0x0004 and event.keysym.lower() == "a":
            self.send_command("SELECT_ALL")
            return "break"
        if event.char and event.char.isprintable() and not event.state & 0x0004:
            encoded = base64.b64encode(event.char.encode("utf-8")).decode("ascii")
            self.send_command(f"TEXT {encoded}")
            return "break"
        return None

    def toggle_cutout(self):
        if not self.cutout_mode:
            self.normal_geometry = self.root.geometry()
            self.fullscreen_before_cutout = self.fullscreen
            if self.fullscreen:
                self.root.attributes("-fullscreen", False)
                self.fullscreen = False
            self.root.overrideredirect(True)
            self.root.attributes("-topmost", True)
            self.toolbar.pack_forget()
            self.status_label.pack_forget()
            self.root.minsize(1, 1)
            if self.frame_size[0] and self.frame_size[1]:
                width, height = self.frame_size
                scale = min(640 / height, 420 / width)
                self.root.geometry(f"{round(width * scale)}x{round(height * scale)}")
            self.cutout_mode = True
        else:
            self.cutout_mode = False
            self.root.attributes("-topmost", False)
            self.root.overrideredirect(False)
            self.root.minsize(360, 480)
            self.toolbar.pack(fill="x", side="top", before=self.canvas)
            self.status_label.pack(fill="x", side="bottom")
            if self.normal_geometry:
                self.root.geometry(self.normal_geometry)
            if self.fullscreen_before_cutout:
                self.root.attributes("-fullscreen", True)
                self.fullscreen = True
            self.fullscreen_before_cutout = False
        self.draw_frame()

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.root.attributes("-fullscreen", self.fullscreen)

    def fit_phone(self):
        if self.frame_size[0] and self.frame_size[1]:
            width, height = self.frame_size
            scale = min(900 / width, 760 / height)
            self.root.geometry(f"{round(width * scale)}x{round(height * scale)}")

    def save_screenshot(self):
        if self.frame_image is None:
            self.status.set("No phone frame to save")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Save phone screenshot",
            defaultextension=".png", filetypes=[("PNG image", "*.png")],
        )
        if path:
            self.frame_image.save(path)
            self.status.set(f"Screenshot saved · {path}")

    def toggle_recording(self):
        if self.recording is not None:
            self.stop_recording()
            return
        if self.connection is None:
            self.status.set("Connect the phone before recording")
            return
        folder = pathlib.Path.home() / "Videos"
        folder.mkdir(parents=True, exist_ok=True)
        self.recording_path = folder / f"CAM_REC_phone_{time.strftime('%Y%m%d_%H%M%S')}.h264"
        try:
            self.recording = self.recording_path.open("wb")
        except OSError as error:
            self.show_error(f"Could not start recording: {error}")
            return
        self.record_button.configure(text="Stop & save")
        self.status.set(f"Recording phone video · {self.recording_path}")

    def stop_recording(self, show_status=True):
        if self.recording is None:
            return
        self.recording.close()
        self.recording = None
        self.record_button.configure(text="Record")
        output = self.recording_path.with_suffix(".mp4")
        try:
            result = subprocess.run(
                ["ffmpeg", "-y", "-f", "h264", "-i", str(self.recording_path),
                 "-c", "copy", "-movflags", "+faststart", str(output)],
                capture_output=True, text=True, timeout=180,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            self.show_error(f"Recording saved as H.264. MP4 conversion failed: {error}")
            return
        if result.returncode:
            self.show_error(
                "Recording saved as H.264. MP4 conversion failed:\n"
                + result.stderr[-1000:]
            )
            return
        self.recording_path.unlink(missing_ok=True)
        if show_status:
            self.status.set(f"Phone recording saved · {output}")

    def send_clipboard(self):
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            self.status.set("PC clipboard is empty")
            return
        if text and messagebox.askyesno(
            "Send clipboard text",
            f"Send {min(len(text), 120)} characters from the PC clipboard to the phone?",
            parent=self.root,
        ):
            encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
            self.send_command(f"CLIPBOARD {encoded}")

    def open_phone_tools(self):
        executable = pathlib.Path(sys.executable).with_name("CAM_REC-Phone-Controls.exe")
        try:
            subprocess.Popen(
                [str(executable)],
                cwd=str(executable.parent),
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
            )
        except OSError as error:
            self.show_error(f"Could not open phone controls: {error}")

    def show_error(self, message):
        self.status.set(message)
        messagebox.showerror(APP_NAME, message, parent=self.root)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.send_command("DISCONNECT")
        if self.connection:
            try:
                self.connection.close()
            except OSError:
                pass
        if self.server:
            self.server.close()
        if self.apk_server:
            self.apk_server.shutdown()
        if self.recording is not None:
            self.stop_recording()
        self.root.destroy()


def main():
    import argparse

    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    app = PhoneMirror(args.port)
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
