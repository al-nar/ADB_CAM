#!/usr/bin/env python3
"""Windows receiver and interactive viewer for AL-LINK Android mirroring."""

import base64
from array import array
from collections import deque
import http.server
import ipaddress
import io
import os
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
from pc_pairing_qr import pairing_qr_image
from ui_branding import add_brand_watermark

if os.name == "nt":
    from windows_pc_remote import (
        get_or_create_pin,
        get_or_create_fingerprint_alias,
        start_server as start_windows_pc_remote_server,
    )


APP_NAME = "AL-LINK Phone Mirror"
DEFAULT_PORT = 28743
APK_PORT = 28744
PRESENCE_PORT = 28745
MAX_PACKET_SIZE = 8 * 1024 * 1024
MAX_STATUS_SIZE = 4096
STATUS_PACKET_MARKER = -1
AUDIO_PACKET_MARKER = -2
AUDIO_TRACKS = {1: "microphone", 2: "playback"}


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


def open_mobile_hotspot_settings():
    if os.name != "nt":
        raise OSError("Windows Mobile Hotspot settings are only available on Windows.")
    os.startfile("ms-settings:network-mobilehotspot")


class PhoneMirror:
    def __init__(self, port=DEFAULT_PORT):
        self.port = port
        self.root = tk.Tk()
        ffmpeg_directory = pathlib.Path(sys.executable).resolve().parent / "ffmpeg" / "bin"
        if ffmpeg_directory.is_dir():
            os.environ["PATH"] = (
                str(ffmpeg_directory) + os.pathsep + os.environ.get("PATH", "")
            )
        self.root.title(APP_NAME)
        self.root.geometry("900x760")
        self.root.minsize(640, 480)
        self.root.configure(background="#0b1118")
        add_brand_watermark(self.root)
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
        self.pending_frame_lock = threading.Lock()
        self.pending_frame = None
        self.audio_queue_lock = threading.Lock()
        self.audio_queues = {"microphone": deque(), "playback": deque()}
        self.audio_queue_offsets = {"microphone": 0, "playback": 0}
        self.audio_enabled = {"microphone": True, "playback": True}
        self.audio_decoders = {}
        self.audio_resamplers = {}
        self.audio_output_stream = None
        self.sounddevice = None
        self.audio_output_disabled = False
        self.photo = None
        self.display_rect = (0, 0, 1, 1)
        self.scroll_position = 0.5
        self.scrollbar_drag_y = None
        self.press_state = None
        self.cutout_move_started = False
        self.recording = None
        self.recording_path = None
        self.server = None
        self.presence_server = None
        self.presence_lock = threading.Lock()
        self.presence_devices = {}
        self.waiting_status = ""
        self.apk_server = None
        self.pin = f"{secrets.randbelow(1_000_000):06d}"
        self.pc_remote_server = None
        self.pc_remote_pin = None
        self.pc_remote_alias = None
        self.setup_host = tk.StringVar(master=self.root)
        self.setup_qr_photo = None
        if os.name == "nt":
            try:
                self.pc_remote_pin = get_or_create_pin("pc-remote.pin")
                self.pc_remote_server = start_windows_pc_remote_server(self.pc_remote_pin)
                self.pc_remote_alias = get_or_create_fingerprint_alias(
                    self.pc_remote_server.fingerprint
                )
            except (OSError, RuntimeError, ValueError) as error:
                self.root.after(0, messagebox.showerror,
                                 "AL-LINK", f"Could not start Windows PC controls: {error}")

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
        self.tools_menu.add_separator()
        audio_menu = tk.Menu(self.tools_menu, tearoff=False)
        self.tools_menu.add_cascade(label="Audio sources", menu=audio_menu)
        self.audio_vars = {}
        for track, label in (
            ("microphone", "Phone microphone"),
            ("playback", "Phone app/media audio"),
        ):
            variable = tk.BooleanVar(master=self.root, value=True)
            self.audio_vars[track] = variable
            audio_menu.add_checkbutton(
                label=label,
                variable=variable,
                command=lambda selected=track, selected_var=variable:
                    self.toggle_audio_source(selected, selected_var.get()),
            )
        phone_keys_menu = tk.Menu(self.tools_menu, tearoff=False)
        for label, command in (
            ("Volume up", "VOLUME_UP"),
            ("Volume down", "VOLUME_DOWN"),
            ("Lock screen", "LOCK_SCREEN"),
        ):
            phone_keys_menu.add_command(
                label=label,
                command=lambda action=command: self.send_command(action),
            )
        self.tools_menu.add_cascade(label="Phone keys", menu=phone_keys_menu)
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
        content = ttk.Frame(self.root)
        content.pack(fill="both", expand=True)
        self.setup_qr_panel = ttk.Frame(content, padding=10, width=260)
        self.setup_qr_panel.pack_propagate(False)
        ttk.Label(
            self.setup_qr_panel,
            text="Connect your phone",
            font=("Segoe UI", 13, "bold"),
            anchor="center",
        ).pack(fill="x", pady=(8, 4))
        ttk.Label(
            self.setup_qr_panel,
            text="Scan this code in AL-LINK using Scan QR. It sets up mirroring "
                 "and PC remote controls together.",
            wraplength=215,
            justify="center",
        ).pack(fill="x", pady=(0, 8))
        self.setup_qr_image = ttk.Label(self.setup_qr_panel, anchor="center")
        self.setup_qr_image.pack(fill="x", pady=4)
        self.setup_address_picker = ttk.Combobox(
            self.setup_qr_panel,
            textvariable=self.setup_host,
            state="readonly",
        )
        self.setup_address_picker.pack(fill="x", pady=(8, 4))
        self.setup_address_picker.bind(
            "<<ComboboxSelected>>", self.on_setup_address_selected
        )
        self.setup_qr_hint = ttk.Label(
            self.setup_qr_panel,
            text="Keep this QR code private; it contains the PC pairing details.",
            wraplength=215,
            justify="center",
        )
        self.setup_qr_hint.pack(fill="x", pady=(4, 8))
        ttk.Label(
            self.setup_qr_panel,
            text="Offline Wi-Fi: turn on Mobile Hotspot, join it from the phone, "
                 "then refresh and select the hotspot address.",
            wraplength=235,
            justify="center",
        ).pack(fill="x", pady=(2, 6))
        ttk.Button(
            self.setup_qr_panel,
            text="Open Mobile Hotspot settings",
            command=self.open_mobile_hotspot_settings,
        ).pack(fill="x", pady=2)
        ttk.Button(
            self.setup_qr_panel,
            text="Refresh network addresses",
            command=self.refresh_setup_addresses,
        ).pack(fill="x", pady=2)
        self.canvas = tk.Canvas(
            content, background="#070b0f", highlightthickness=0, takefocus=True
        )
        self.canvas.pack(side="left", fill="both", expand=True)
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
        self.waiting_status = self.waiting_message(addresses)
        self.root.after(0, self.status.set, self.waiting_status)
        self.root.after(0, self.update_setup_qr, addresses)
        self.start_apk_server(addresses)
        self.start_presence_listener()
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

    def start_presence_listener(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.settimeout(1)
        try:
            server.bind(("0.0.0.0", PRESENCE_PORT))
            server.listen(5)
        except OSError as error:
            server.close()
            self.root.after(
                0,
                self.show_error,
                f"Could not listen for standby connections on port {PRESENCE_PORT}: {error}",
            )
            return
        self.presence_server = server
        threading.Thread(
            target=self.serve_presence, args=(server,), daemon=True
        ).start()

    def serve_presence(self, server):
        while not self.closed:
            try:
                connection, address = server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(
                target=self.handle_presence,
                args=(connection, address[0]),
                daemon=True,
            ).start()

    def handle_presence(self, connection, address):
        model = "Android phone"
        try:
            connection.settimeout(10)
            reader = connection.makefile("rb")
            handshake = reader.readline(257)
            parts = handshake.rstrip(b"\n").split(b" ", 2)
            if (
                not handshake.endswith(b"\n")
                or len(handshake) > 256
                or len(parts) != 3
                or parts[0] != b"CAMREC-PRESENCE/1"
                or not secrets.compare_digest(parts[1], self.pin.encode("ascii"))
            ):
                connection.sendall(b"ERR PAIRING\n")
                return
            model = base64.b64decode(parts[2], validate=True).decode("utf-8").strip()
            if not model or any(ord(char) < 32 for char in model):
                raise ValueError("Invalid phone model name.")
            connection.sendall(b"OK\n")
            connection.settimeout(20)
            with self.presence_lock:
                self.presence_devices[connection] = f"{model} · {address}"
                online = list(self.presence_devices.values())
            self.root.after(0, self.update_presence_status, online)
            while not self.closed:
                if reader.readline(32) != b"PING\n":
                    break
                connection.sendall(b"PONG\n")
        except (OSError, UnicodeDecodeError, ValueError) as error:
            if not self.closed:
                self.root.after(
                    0, self.status.set,
                    f"Standby connection ended · {error}",
                )
        finally:
            with self.presence_lock:
                self.presence_devices.pop(connection, None)
                online = list(self.presence_devices.values())
            try:
                connection.close()
            except OSError:
                pass
            if not self.closed:
                self.root.after(0, self.update_presence_status, online)

    def update_presence_status(self, online):
        if self.connection is not None:
            return
        self.set_setup_qr_visible(not online)
        self.status.set(
            f"Phone connected in standby · {online[0]}"
            if online else self.waiting_status
        )

    def update_setup_qr(self, addresses):
        self.setup_address_picker.configure(values=addresses)
        if not addresses or self.pc_remote_server is None or not self.pc_remote_pin:
            self.setup_qr_image.configure(image="", text="Setup QR unavailable")
            self.setup_qr_hint.configure(
                text="Connect this PC to a network and start its remote receiver."
            )
            return
        if self.setup_host.get() not in addresses:
            self.setup_host.set(addresses[0])
        self.render_setup_qr()
        self.set_setup_qr_visible(True)

    def on_setup_address_selected(self, _event=None):
        self.render_setup_qr()

    def open_mobile_hotspot_settings(self):
        try:
            open_mobile_hotspot_settings()
        except OSError as error:
            messagebox.showerror(
                "AL-LINK Mobile Hotspot",
                f"Could not open Windows Mobile Hotspot settings: {error}",
                parent=self.root,
            )

    def refresh_setup_addresses(self):
        addresses = local_ipv4_addresses()
        self.waiting_status = self.waiting_message(addresses)
        self.update_setup_qr(addresses)
        with self.presence_lock:
            online = list(self.presence_devices.values())
        if self.connection is None and not online:
            self.status.set(self.waiting_status)

    def render_setup_qr(self):
        host = self.setup_host.get()
        if not host or self.pc_remote_server is None or not self.pc_remote_pin:
            return
        try:
            image = pairing_qr_image(
                host,
                self.port,
                self.pin,
                self.pc_remote_pin,
                self.pc_remote_server.fingerprint,
            )
            image.thumbnail((220, 220), Image.Resampling.NEAREST)
            self.setup_qr_photo = ImageTk.PhotoImage(image)
            self.setup_qr_image.configure(image=self.setup_qr_photo, text="")
            self.setup_qr_hint.configure(
                text=f"PC address: {host}\nKeep this QR code private; it contains "
                     "the pairing PIN and remote-control credentials."
            )
        except (ImportError, OSError, ValueError, RuntimeError) as error:
            self.setup_qr_image.configure(image="", text="Could not create setup QR")
            self.setup_qr_hint.configure(text=str(error))

    def set_setup_qr_visible(self, visible):
        if visible:
            if not self.setup_qr_panel.winfo_manager():
                self.setup_qr_panel.pack(
                    side="right", fill="y", before=self.canvas
                )
        elif self.setup_qr_panel.winfo_manager():
            self.setup_qr_panel.pack_forget()

    def waiting_message(self, addresses):
        ips = ", ".join(addresses) if addresses else "not detected"
        message = (
            f"Waiting for phone · IPs: {ips} · Mirror port: {self.port} · "
            f"Standby port: {PRESENCE_PORT} · PIN: {self.pin}"
        )
        if self.pc_remote_server is not None:
            message += (
                f"\nPC remote port: 28748 · Remote PIN: {self.pc_remote_pin} · "
                f"Fingerprint code: {self.pc_remote_alias}"
            )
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
        self.waiting_status = self.waiting_message(addresses)
        self.root.after(0, self.status.set, self.waiting_status)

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
        self.set_setup_qr_visible(False)
        self.status.set(f"Connected to phone · {address}")
        with self.pending_frame_lock:
            self.pending_frame = None
        with self.audio_queue_lock:
            for queue in self.audio_queues.values():
                queue.clear()
            self.audio_queue_offsets = {"microphone": 0, "playback": 0}
        self.audio_decoders.clear()
        self.audio_resamplers.clear()
        self.send_command("HELLO 1")
        self.send_command("AUDIO 1")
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
                if size == AUDIO_PACKET_MARKER:
                    track_bytes = receive_exact(connection, 4)
                    audio_size_bytes = receive_exact(connection, 4)
                    if track_bytes is None or audio_size_bytes is None:
                        break
                    track_id = struct.unpack(">I", track_bytes)[0]
                    track = AUDIO_TRACKS.get(track_id)
                    audio_size = struct.unpack(">I", audio_size_bytes)[0]
                    if track is None or not 0 < audio_size <= MAX_PACKET_SIZE:
                        raise ValueError("Invalid phone audio packet.")
                    audio_packet = receive_exact(connection, audio_size)
                    if audio_packet is None:
                        break
                    self.handle_audio_packet(track, audio_packet)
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
                        with self.pending_frame_lock:
                            self.pending_frame = frame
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
                    self.root.after(0, self.show_presence_or_message, message)

    def show_presence_or_message(self, message):
        with self.presence_lock:
            online = list(self.presence_devices.values())
        self.set_setup_qr_visible(not online)
        self.status.set(
            f"Phone connected in standby · {online[0]}"
            if online else message
        )

    def handle_audio_packet(self, track, packet_data):
        if not self.ensure_audio_output():
            return
        decoder = self.audio_decoders.get(track)
        if decoder is None:
            decoder = av.CodecContext.create("aac", "r")
            self.audio_decoders[track] = decoder
            self.audio_resamplers[track] = av.AudioResampler(
                format="s16", layout="mono", rate=48000
            )
        packet = av.Packet(packet_data)
        for frame in decoder.decode(packet):
            for pcm_frame in self.audio_resamplers[track].resample(frame):
                samples = array("h")
                samples.frombytes(bytes(pcm_frame.planes[0]))
                with self.audio_queue_lock:
                    if not self.audio_enabled[track]:
                        continue
                    queue = self.audio_queues[track]
                    if len(queue) >= 12:
                        queue.popleft()
                        self.audio_queue_offsets[track] = 0
                    queue.append(samples)

    def ensure_audio_output(self):
        if self.audio_output_stream is not None:
            return True
        if self.audio_output_disabled:
            return False
        try:
            import sounddevice as sd
        except ImportError as error:
            self.audio_output_disabled = True
            self.root.after(0, self.status.set, f"Phone audio unavailable · {error}")
            return False
        try:
            self.audio_output_stream = sd.RawOutputStream(
                samplerate=48000,
                channels=1,
                dtype="int16",
                callback=self.audio_output_callback,
            )
            self.audio_output_stream.start()
            self.sounddevice = sd
            return True
        except (OSError, sd.PortAudioError) as error:
            self.audio_output_stream = None
            self.audio_output_disabled = True
            self.root.after(0, self.status.set, f"Phone audio output unavailable · {error}")
            return False

    def take_audio_samples(self, track, frame_count):
        samples = array("h")
        with self.audio_queue_lock:
            if not self.audio_enabled[track]:
                return samples
            queue = self.audio_queues[track]
            offset = self.audio_queue_offsets[track]
            while queue and len(samples) < frame_count:
                available = queue[0]
                count = min(frame_count - len(samples), len(available) - offset)
                samples.extend(available[offset:offset + count])
                offset += count
                if offset == len(available):
                    queue.popleft()
                    offset = 0
            self.audio_queue_offsets[track] = offset
        return samples

    def audio_output_callback(self, output, frame_count, _time_info, _status):
        microphone = self.take_audio_samples("microphone", frame_count)
        playback = self.take_audio_samples("playback", frame_count)
        mixed = array("h", [0]) * frame_count
        active_tracks = sum(bool(samples) for samples in (microphone, playback))
        if active_tracks:
            for index in range(frame_count):
                sample = 0
                if index < len(microphone):
                    sample += microphone[index]
                if index < len(playback):
                    sample += playback[index]
                mixed[index] = max(-32768, min(32767, sample // active_tracks))
        output[:] = mixed.tobytes()

    def toggle_audio_source(self, track, enabled):
        with self.audio_queue_lock:
            self.audio_enabled[track] = enabled
            if not enabled:
                self.audio_queues[track].clear()
                self.audio_queue_offsets[track] = 0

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
        with self.pending_frame_lock:
            frame = self.pending_frame
            self.pending_frame = None
        if frame is not None:
            image = frame.to_image().convert("RGB")
            self.update_frame(image, frame.width, frame.height)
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
            self.root.minsize(640, 480)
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
        if self.pc_remote_server is not None:
            self.pc_remote_server.shutdown()
            self.pc_remote_server.server_close()
        if self.connection:
            try:
                self.connection.close()
            except OSError:
                pass
        if self.server:
            self.server.close()
        if self.presence_server:
            self.presence_server.close()
        with self.presence_lock:
            presence_connections = list(self.presence_devices)
            self.presence_devices.clear()
        for connection in presence_connections:
            try:
                connection.close()
            except OSError:
                pass
        if self.apk_server:
            self.apk_server.shutdown()
        if self.recording is not None:
            self.stop_recording()
        if self.audio_output_stream is not None:
            try:
                self.audio_output_stream.stop()
                self.audio_output_stream.close()
            except (OSError, self.sounddevice.PortAudioError) as error:
                print(f"Could not stop phone audio output: {error}", file=sys.stderr)
        self.root.destroy()


def main():
    import argparse

    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--start-minimized",
        action="store_true",
        help="Start the receiver minimized to the Windows taskbar.",
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    app = PhoneMirror(args.port)
    if args.start_minimized:
        app.root.after_idle(app.root.iconify)
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
