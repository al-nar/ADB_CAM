#!/usr/bin/env python3
"""GTK viewer for CAM_REC's direct phone mirror."""
import base64
import pathlib
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Gst", "1.0")
from gi.repository import Gdk, GLib, Gst, Gtk


APP_NAME = "CAM_REC Phone Mirror"
MAX_PACKET_SIZE = 8 * 1024 * 1024
MAX_STATUS_SIZE = 4096
MAX_TYPED_TEXT_BYTES = 16000
STATUS_PACKET_MARKER = -1
AUDIO_PACKET_MARKER = -2
STOP_PACKET_MARKER = -3
AUDIO_TRACKS = {1: "microphone", 2: "playback"}


def receive_exact(connection, size):
    chunks = bytearray()
    while len(chunks) < size:
        chunk = connection.recv(size - len(chunks))
        if not chunk:
            return None
        chunks.extend(chunk)
    return bytes(chunks)


class MirrorViewer(Gtk.Window):
    def __init__(self, connection):
        super().__init__(title=APP_NAME)
        self.connection = connection
        self.send_lock = threading.Lock()
        self.frame_data = None
        self.frame_surface = None
        self.frame_width = 0
        self.frame_height = 0
        self.pending_frame_lock = threading.Lock()
        self.pending_frame = None
        self.audio_muted = {"microphone": False, "playback": False}
        self.drag_origin = None
        self.drag_button = None
        self.window_drag_origin = None
        self.cutout_press = None
        self.cutout_move_started = False
        self.scrollbar_drag_y = None
        self.scrollbar_position = 0.5
        self.closed = False
        self.phone_stopped = False
        self.record_process = None
        self.zoom = 1.0
        self.current_fps = 0.0
        self.frames_in_interval = 0
        self.fps_interval_started = time.monotonic()
        self.phone_controls_enabled = None
        self.last_device_status = 0.0
        self.started_at = time.monotonic()
        self.reconnect_acceptor = None
        self.reconnect_thread = None
        self.cutout_mode = False
        self.windowed_size = (1100, 820)
        self.windowed_position = None

        self.set_default_size(1100, 820)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_resizable(True)
        self.set_app_paintable(True)
        screen = Gdk.Screen.get_default()
        rgba_visual = screen.get_rgba_visual() if screen else None
        if rgba_visual:
            self.set_visual(rgba_visual)
        icon_path = pathlib.Path(__file__).with_name("cam-rec-mirror.svg")
        if icon_path.is_file():
            self.set_icon_from_file(str(icon_path))
        self.connect("destroy", self.on_destroy)
        self.connect("key-press-event", self.on_key_press)
        self.connect("key-release-event", self.on_key_release)
        self.connect("configure-event", self.on_configure)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.root = root
        root.get_style_context().add_class("mirror-root")
        overlay = Gtk.Overlay()
        overlay.add(root)
        watermark = Gtk.Label(label="@al-bert")
        watermark.set_halign(Gtk.Align.END)
        watermark.set_valign(Gtk.Align.END)
        watermark.set_margin_end(8)
        watermark.set_margin_bottom(6)
        watermark.set_opacity(0.82)
        watermark.get_style_context().add_class("status")
        overlay.add_overlay(watermark)
        self.add(overlay)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.toolbar = toolbar
        toolbar.set_border_width(7)
        toolbar.get_style_context().add_class("toolbar")
        root.pack_start(toolbar, False, False, 0)

        self.add_tool_button(toolbar, "go-previous-symbolic", "Back", "Go back", "BACK")
        self.add_tool_button(toolbar, "go-home-symbolic", "Home", "Go to home screen", "HOME")
        self.add_tool_button(toolbar, "view-grid-symbolic", "Recents", "Show recent apps", "RECENTS")

        separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        toolbar.pack_start(separator, False, False, 2)

        fit_button = self.add_tool_button(
            toolbar, "zoom-fit-best-symbolic", "Fit", "Fit the full phone screen", None
        )
        fit_button.connect("clicked", lambda _button: self.reset_zoom())
        self.fullscreen_button = self.add_tool_button(
            toolbar, "view-fullscreen-symbolic", "Fullscreen", "Toggle fullscreen", None
        )
        self.fullscreen_button.connect("clicked", self.toggle_fullscreen)
        self.add_tool_button(toolbar, "zoom-in-symbolic", "+", "Zoom in (Ctrl++)", None).connect(
            "clicked", lambda _button: self.change_zoom(0.2)
        )
        self.add_tool_button(toolbar, "zoom-out-symbolic", "−", "Zoom out (Ctrl+-)", None).connect(
            "clicked", lambda _button: self.change_zoom(-0.2)
        )
        self.zoom_label = Gtk.Label(label="Fit")
        self.zoom_label.get_style_context().add_class("status")
        toolbar.pack_start(self.zoom_label, False, False, 0)

        self.method_badge = Gtk.Label(label="DIRECT MIRROR")
        self.method_badge.get_style_context().add_class("method-badge")
        toolbar.pack_start(self.method_badge, False, False, 5)

        self.device_status = Gtk.Label(label="Phone status…")
        self.device_status.get_style_context().add_class("status")
        toolbar.pack_end(self.device_status, False, False, 6)
        self.status = Gtk.Label(label="Connecting to phone…", xalign=1)
        self.status.get_style_context().add_class("status")
        toolbar.pack_end(self.status, True, True, 6)

        tools_button = Gtk.MenuButton(label="Tools")
        tools_button.set_tooltip_text("More direct-mirror and ADB actions")
        tools_button.get_style_context().add_class("tool-menu-button")
        tools_menu = Gtk.Menu()
        tools_button.set_popup(tools_menu)
        screenshot_item = Gtk.MenuItem.new_with_label("Save screenshot…")
        screenshot_item.connect("activate", self.save_screenshot)
        tools_menu.append(screenshot_item)
        self.record_button = Gtk.MenuItem.new_with_label("Record mirror…")
        self.record_button.connect("activate", self.toggle_recording)
        tools_menu.append(self.record_button)
        clipboard_item = Gtk.MenuItem.new_with_label("Send clipboard text…")
        clipboard_item.connect("activate", self.send_clipboard)
        tools_menu.append(clipboard_item)

        quality_item = Gtk.MenuItem.new_with_label("Video quality")
        quality_menu = Gtk.Menu()
        quality_item.set_submenu(quality_menu)
        tools_menu.append(quality_item)
        quality_group = []
        for quality_id, label, bitrate in (
            ("low", "Low bandwidth", 700000),
            ("balanced", "Balanced", 1500000),
            ("high", "High", 3000000),
        ):
            item = Gtk.RadioMenuItem.new_with_label(quality_group, label)
            if not quality_group:
                quality_group = item.get_group()
            item.set_active(quality_id == "balanced")
            item.connect("toggled", self.on_quality_changed, bitrate)
            quality_menu.append(item)

        audio_item = Gtk.MenuItem.new_with_label("Audio sources")
        audio_menu = Gtk.Menu()
        audio_item.set_submenu(audio_menu)
        tools_menu.append(audio_item)
        for track, label in (
            ("microphone", "Phone microphone"),
            ("playback", "Phone app/media audio"),
        ):
            item = Gtk.CheckMenuItem.new_with_label(label)
            item.set_active(True)
            item.connect("toggled", self.on_audio_source_toggled, track)
            audio_menu.append(item)

        phone_keys_item = Gtk.MenuItem.new_with_label("Phone keys")
        phone_keys_menu = Gtk.Menu()
        phone_keys_item.set_submenu(phone_keys_menu)
        tools_menu.append(phone_keys_item)
        for label, command in (
            ("Volume up", "VOLUME_UP"),
            ("Volume down", "VOLUME_DOWN"),
            ("Lock screen", "LOCK_SCREEN"),
        ):
            item = Gtk.MenuItem.new_with_label(label)
            item.connect(
                "activate",
                lambda _item, action=command: self.send_command(action),
            )
            phone_keys_menu.append(item)

        tools_menu.append(Gtk.SeparatorMenuItem())
        adb_tools_item = Gtk.MenuItem.new_with_label("Open ADB tools…")
        adb_tools_item.connect("activate", self.open_phone_tools)
        tools_menu.append(adb_tools_item)
        phone_files_item = Gtk.MenuItem.new_with_label("Browse phone files…")
        phone_files_item.connect("activate", self.open_phone_files)
        tools_menu.append(phone_files_item)
        help_item = Gtk.MenuItem.new_with_label("Connection & controls help")
        help_item.connect("activate", self.show_help)
        tools_menu.append(help_item)
        self.cutout_item = Gtk.CheckMenuItem.new_with_label("Phone cutout overlay (F10)")
        self.cutout_item.connect(
            "toggled", lambda item: self.set_cutout_mode(item.get_active())
        )
        tools_menu.append(self.cutout_item)
        tools_menu.show_all()
        toolbar.pack_end(tools_button, False, False, 2)

        self.video = Gtk.DrawingArea()
        self.video.set_can_focus(True)
        self.video.add_events(
            Gdk.EventMask.KEY_PRESS_MASK | Gdk.EventMask.KEY_RELEASE_MASK
        )
        self.im_context = Gtk.IMMulticontext()
        self.im_context.connect("commit", self.on_text_commit)
        self.video.connect(
            "realize",
            lambda widget: self.im_context.set_client_window(widget.get_window()),
        )
        self.video.connect("focus-in-event", self.on_im_focus_in)
        self.video.connect("focus-out-event", self.on_im_focus_out)
        self.video.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
        )
        self.video.connect("draw", self.on_draw)
        self.video.connect("button-press-event", self.on_pointer_down)
        self.video.connect("button-release-event", self.on_pointer_up)
        self.video.connect("motion-notify-event", self.on_pointer_move)
        self.video.connect("scroll-event", self.on_scroll)
        self.video.get_style_context().add_class("video-area")
        root.pack_start(self.video, True, True, 0)

        self.install_style()
        self.pipeline = Gst.parse_launch(
            "appsrc name=mirror_source is-live=true do-timestamp=true block=true "
            "format=time caps=video/x-h264,stream-format=byte-stream,alignment=au ! "
            "h264parse ! avdec_h264 ! videoconvert ! "
            "video/x-raw,format=BGRx ! "
            "appsink name=mirror_sink emit-signals=true sync=false max-buffers=1 drop=true"
        )
        self.audio_pipeline = Gst.parse_launch(
            "audiomixer name=audio_mix ! audioconvert ! audioresample ! autoaudiosink "
            "appsrc name=mic_source is-live=true do-timestamp=true block=true "
            "format=time caps=audio/mpeg,mpegversion=4,stream-format=adts,rate=48000,channels=1 ! "
            "aacparse ! avdec_aac ! audioconvert ! audioresample ! "
            "queue max-size-buffers=12 max-size-bytes=0 max-size-time=250000000 "
            "leaky=downstream ! "
            "volume name=mic_volume ! audio_mix. "
            "appsrc name=playback_source is-live=true do-timestamp=true block=true "
            "format=time caps=audio/mpeg,mpegversion=4,stream-format=adts,rate=48000,channels=1 ! "
            "aacparse ! avdec_aac ! audioconvert ! audioresample ! "
            "queue max-size-buffers=12 max-size-bytes=0 max-size-time=250000000 "
            "leaky=downstream ! "
            "volume name=playback_volume ! audio_mix."
        )
        self.source = self.pipeline.get_by_name("mirror_source")
        self.audio_sources = {
            "microphone": self.audio_pipeline.get_by_name("mic_source"),
            "playback": self.audio_pipeline.get_by_name("playback_source"),
        }
        self.audio_volumes = {
            "microphone": self.audio_pipeline.get_by_name("mic_volume"),
            "playback": self.audio_pipeline.get_by_name("playback_volume"),
        }
        sink = self.pipeline.get_by_name("mirror_sink")
        sink.connect("new-sample", self.on_new_sample)
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self.on_pipeline_error)
        audio_bus = self.audio_pipeline.get_bus()
        audio_bus.add_signal_watch()
        audio_bus.connect("message::error", self.on_audio_pipeline_error)
        self.pipeline.set_state(Gst.State.PLAYING)
        self.audio_pipeline.set_state(Gst.State.PLAYING)

        self.attach_connection(connection)
        GLib.timeout_add(33, self.display_latest_frame)
        GLib.timeout_add_seconds(20, self.refresh_phone_status)

    def attach_connection(self, connection):
        if self.closed:
            connection.close()
            return
        self.connection = connection
        self.phone_stopped = False
        self.frame_data = None
        self.frame_surface = None
        self.frame_width = 0
        self.frame_height = 0
        self.frames_in_interval = 0
        self.fps_interval_started = time.monotonic()
        with self.pending_frame_lock:
            self.pending_frame = None
        self.last_device_status = 0.0
        self.status.set_text("Reconnected · waiting for phone video…")
        self.device_status.set_text("Phone status…")
        self.video.queue_draw()
        self.send_command("HELLO 1")
        self.send_command("AUDIO 1")
        self.reader = threading.Thread(
            target=self.read_stream, args=(connection,), daemon=True
        )
        self.reader.start()

    def set_reconnect_acceptor(self, acceptor):
        self.reconnect_acceptor = acceptor

    def reconnect(self):
        if self.closed or self.reconnect_acceptor is None:
            return
        self.status.set_text("Waiting for phone to reconnect · viewer stays open")
        self.reconnect_thread = threading.Thread(
            target=self.wait_for_reconnect, daemon=True
        )
        self.reconnect_thread.start()

    def wait_for_reconnect(self):
        try:
            connection = self.reconnect_acceptor(lambda: self.closed)
        except OSError as error:
            if not self.closed:
                GLib.idle_add(self.show_receiver_error, f"Receiver stopped · {error}")
            return
        if connection is not None:
            GLib.idle_add(self.attach_connection, connection)

    def show_receiver_error(self, message):
        if not self.closed:
            self.status.set_text(message)
            self.device_status.set_text("Receiver unavailable")
        return GLib.SOURCE_REMOVE

    def set_cutout_mode(self, enabled):
        if enabled == self.cutout_mode:
            return
        self.cutout_mode = enabled
        if self.cutout_item.get_active() != enabled:
            self.cutout_item.set_active(enabled)
        context = self.root.get_style_context()
        if enabled:
            if self.get_window() and self.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
                self.unfullscreen()
            self.windowed_size = self.get_size()
            self.windowed_position = self.get_position()
            self.set_decorated(False)
            self.set_keep_above(True)
            context.add_class("cutout")
            self.video.get_style_context().add_class("cutout")
            self.video.set_tooltip_text(
                "Click to tap · hold briefly and drag to move · "
                "right-drag to swipe · scroll to move through the phone"
            )
            self.toolbar.hide()
            self.zoom = 1.0
            self.zoom_label.set_text("Fit")
            width, height = self.cutout_size()
            self.resize(width, height)
        else:
            self.set_keep_above(False)
            self.set_decorated(True)
            context.remove_class("cutout")
            self.video.get_style_context().remove_class("cutout")
            self.video.set_tooltip_text(None)
            self.toolbar.show_all()
            self.resize(*self.windowed_size)
            if self.windowed_position:
                self.move(*self.windowed_position)
        self.video.queue_draw()

    def cutout_size(self):
        if not self.frame_width or not self.frame_height:
            return 320, 640
        scale = min(640 / self.frame_height, 420 / self.frame_width)
        return max(180, round(self.frame_width * scale)), max(
            300, round(self.frame_height * scale)
        )

    def on_configure(self, _widget, event):
        if not self.cutout_mode:
            self.windowed_size = (event.width, event.height)
            self.windowed_position = (event.x, event.y)
        return False

    def install_style(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(
            b"""
            .mirror-root { background-color: #0b1118; }
            .mirror-root.cutout, .video-area.cutout { background-color: transparent; }
            .toolbar { background-color: #121d27; color: #e8f0f3; }
            .toolbar button, .tool-menu-button { color: #e8f0f3; background-image: none; background-color: #1d2c38; border: 1px solid #304554; border-radius: 8px; padding: 5px 10px; }
            .toolbar button:hover, .tool-menu-button:hover { background-color: #294354; }
            .toolbar button:active, .tool-menu-button:active { background-color: #167f78; }
            .method-badge { color: #76e4cf; background-color: #12352f; border-radius: 10px; padding: 5px 9px; font-size: 9pt; font-weight: bold; }
            .status { color: #9eb2bd; padding-right: 8px; }
            menu { background-color: #121d27; color: #e8f0f3; border: 1px solid #304554; }
            menu menuitem { padding: 7px 12px; }
            menu menuitem:hover { background-color: #294354; }
            .video-area { background-color: #070b0f; }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def add_tool_button(self, toolbar, icon, label, tooltip, command):
        button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
        button.set_label(label)
        button.set_tooltip_text(tooltip)
        if command:
            button.connect("clicked", lambda _button: self.send_command(command))
        toolbar.pack_start(button, False, False, 0)
        return button

    def send_command(self, command):
        try:
            with self.send_lock:
                self.connection.sendall((command + "\n").encode("ascii"))
            return True
        except OSError:
            self.status.set_text("Phone disconnected")
            return False

    def refresh_phone_status(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        status_age = time.monotonic() - (self.last_device_status or self.started_at)
        if status_age > 8:
            self.device_status.set_text("Status unavailable · update Android app")
        self.send_command("PING")
        return GLib.SOURCE_CONTINUE

    def on_phone_status(self, message):
        parts = message.split()
        if not parts:
            return
        self.last_device_status = time.monotonic()
        if parts[0] == "STATUS":
            values = dict(part.split("=", 1) for part in parts[1:] if "=" in part)
            self.phone_controls_enabled = values.get("controls") == "1"
            battery = values.get("battery", "?")
            orientation = values.get("orientation", "unknown")
            resolution = values.get("resolution", "—")
            controls = "controls ready" if self.phone_controls_enabled else "enable phone controls"
            self.device_status.set_text(
                f"{battery}% · {orientation} · {resolution} · {controls}"
            )
        elif parts[0] == "ACK" and len(parts) >= 3:
            command, success = parts[1], parts[2] == "1"
            if not success:
                if self.phone_controls_enabled is False:
                    self.status.set_text(
                        "Phone controls are off · enable CAM_REC in Android Accessibility settings"
                    )
                elif command == "TYPE":
                    self.status.set_text(
                        "No focused phone text field · tap a text field on the phone first"
                    )
                elif command == "TEXT":
                    self.status.set_text(
                        "Could not type · tap a phone text field and enable phone controls"
                    )
                else:
                    self.status.set_text(f"Phone did not accept {command.lower()} action")

    def change_zoom(self, amount):
        self.zoom = min(3.0, max(1.0, round(self.zoom + amount, 2)))
        self.zoom_label.set_text("Fit" if self.zoom == 1.0 else f"{self.zoom:.0%}")
        self.video.queue_draw()

    def reset_zoom(self):
        self.zoom = 1.0
        self.zoom_label.set_text("Fit")
        self.video.queue_draw()

    def show_help(self, _item):
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.CLOSE,
            text="Direct Mirror · controls and connection",
        )
        dialog.format_secondary_text(
            "Tap or drag the phone image to interact; use the mouse wheel to scroll the phone. "
            "Backspace/Escape sends Back, F11 toggles fullscreen, and Ctrl + or Ctrl - changes zoom. "
            "To type normally, click a phone text field, then type directly while the mirror window is focused. "
            "Use the normal keyboard, including Shift and input-method composition. "
            "If navigation does not work, enable CAM_REC Phone controls in Android Accessibility settings. "
            "If disconnected, check that adb-cam mirror is still running and start sharing again in the phone app. "
            "The pairing PIN is temporary and is not saved."
        )
        dialog.run()
        dialog.destroy()

    def on_text_commit(self, _context, text):
        self.send_text(text)

    def on_im_focus_in(self, _widget, _event):
        self.im_context.focus_in()
        return False

    def on_im_focus_out(self, _widget, _event):
        self.im_context.focus_out()
        return False

    def on_quality_changed(self, item, bitrate):
        if item.get_active():
            self.send_command(f"QUALITY {bitrate}")

    def on_audio_source_toggled(self, item, track):
        self.audio_muted[track] = not item.get_active()
        self.audio_volumes[track].set_property("mute", self.audio_muted[track])

    def save_screenshot(self, _button):
        if self.frame_surface is None:
            self.status.set_text("No phone frame to save yet")
            return
        dialog = Gtk.FileChooserDialog(
            title="Save phone screenshot",
            parent=self,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT)
        dialog.set_current_name("phone-screenshot.png")
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            try:
                self.frame_surface.write_to_png(dialog.get_filename())
                self.status.set_text("Screenshot saved")
            except OSError as error:
                self.status.set_text(f"Screenshot failed: {error}")
        dialog.destroy()

    def toggle_recording(self, _button):
        if self.record_process is not None:
            self.stop_recording()
            return
        dialog = Gtk.FileChooserDialog(
            title="Record phone mirror",
            parent=self,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Record", Gtk.ResponseType.ACCEPT)
        dialog.set_current_name("phone-mirror.mp4")
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            filename = dialog.get_filename()
            if not filename.lower().endswith(".mp4"):
                filename += ".mp4"
            try:
                self.record_process = subprocess.Popen(
                    [
                        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-framerate", "30", "-f", "h264", "-i", "pipe:0",
                        "-c:v", "copy", "-movflags", "+faststart", filename,
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.record_button.set_label("Stop recording")
                self.status.set_text("Recording mirror")
            except OSError as error:
                self.status.set_text(f"Could not start recording: {error}")
        dialog.destroy()

    def stop_recording(self):
        process = self.record_process
        self.record_process = None
        self.record_button.set_label("Record mirror…")
        if process is not None:
            if process.stdin:
                process.stdin.close()
            try:
                process.wait(timeout=10)
                self.status.set_text("Recording saved")
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait()
                self.status.set_text("Recording stopped")

    def send_clipboard(self, _button):
        text = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
        if not text:
            self.status.set_text("PC clipboard is empty")
            return
        if len(text) > 48000:
            self.status.set_text("Clipboard text is too large to send")
            return
        preview = text[:80] + ("…" if len(text) > 80 else "")
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Send PC clipboard text to the phone?",
        )
        dialog.format_secondary_text(preview)
        accepted = dialog.run() == Gtk.ResponseType.YES
        dialog.destroy()
        if accepted:
            encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
            self.send_command(f"CLIPBOARD {encoded}")

    def send_text(self, text):
        if not text:
            return
        if len(text.encode("utf-8")) > MAX_TYPED_TEXT_BYTES:
            self.status.set_text("Text is too long to send at once")
            return
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        self.send_command(f"TEXT {encoded}")

    def open_phone_tools(self, _button):
        tools_path = pathlib.Path(__file__).with_name("rec-controls.py")
        if not tools_path.is_file():
            self.status.set_text("Phone tools panel is not installed")
            return
        try:
            subprocess.Popen([sys.executable, str(tools_path)], start_new_session=True)
        except OSError as error:
            self.status.set_text(f"Could not open phone tools: {error}")

    def open_phone_files(self, _button):
        manager_path = pathlib.Path(__file__).with_name("phone-file-manager.py")
        if not manager_path.is_file():
            self.status.set_text("Phone file manager is not installed")
            return
        try:
            subprocess.Popen(
                [sys.executable, str(manager_path)], start_new_session=True
            )
        except OSError as error:
            self.status.set_text(f"Could not open phone files: {error}")

    def image_rect(self):
        allocation = self.video.get_allocation()
        if not self.frame_width or not self.frame_height:
            return 0.0, 0.0, float(allocation.width), float(allocation.height)
        scale = min(
            allocation.width / self.frame_width,
            allocation.height / self.frame_height,
        )
        width = self.frame_width * scale * self.zoom
        height = self.frame_height * scale * self.zoom
        return (allocation.width - width) / 2, (allocation.height - height) / 2, width, height

    def normalized_point(self, x, y):
        left, top, width, height = self.image_rect()
        if width <= 0 or height <= 0:
            return None
        x = (x - left) / width
        y = (y - top) / height
        if not 0 <= x <= 1 or not 0 <= y <= 1:
            return None
        return round(x * 10000), round(y * 10000)

    def scrollbar_geometry(self):
        left, top, width, height = self.image_rect()
        track_top = top + height * 0.07
        track_height = height * 0.86
        thumb_height = min(42.0, max(22.0, track_height * 0.1))
        thumb_top = track_top + (track_height - thumb_height) * self.scrollbar_position
        return left + width - 8, track_top, 5.0, track_height, thumb_top, thumb_height

    def is_scrollbar_hit(self, x, y):
        left, top, width, height, _thumb_top, _thumb_height = self.scrollbar_geometry()
        return left - 9 <= x <= left + width + 5 and top <= y <= top + height

    def send_scrollbar_step(self, direction, y):
        left, top, width, height = self.image_rect()
        point = self.normalized_point(left + width * 0.88, min(top + height, max(top, y)))
        if point is not None:
            self.send_command(f"SCROLL {point[0]} {point[1]} {direction}")

    def update_scrollbar_position(self, delta):
        self.scrollbar_position = min(1.0, max(0.0, self.scrollbar_position + delta))
        self.video.queue_draw()

    def on_pointer_down(self, _widget, event):
        if event.button == 1 and self.is_scrollbar_hit(event.x, event.y):
            left, track_top, _width, track_height, thumb_top, thumb_height = (
                self.scrollbar_geometry()
            )
            if thumb_top <= event.y <= thumb_top + thumb_height:
                self.scrollbar_drag_y = event.y
            else:
                direction = "DOWN" if event.y > thumb_top else "UP"
                self.scrollbar_position = min(
                    1.0,
                    max(0.0, (event.y - track_top - thumb_height / 2)
                        / (track_height - thumb_height)),
                )
                self.send_scrollbar_step(direction, event.y)
            self.video.queue_draw()
            return True
        if self.cutout_mode and event.button == 1:
            self.drag_origin = self.normalized_point(event.x, event.y)
            self.cutout_press = (
                event.x_root,
                event.y_root,
                time.monotonic(),
                self.get_position(),
            )
            self.cutout_move_started = False
            self.video.grab_focus()
            return True
        if event.button == 2 or (
            event.button == 1
            and event.state & Gdk.ModifierType.CONTROL_MASK
        ):
            self.drag_origin = None
            self.drag_button = None
            self.begin_move_drag(
                event.button,
                int(event.x_root),
                int(event.y_root),
                event.time,
            )
            return True
        if event.button == 3 and self.cutout_mode:
            self.drag_origin = self.normalized_point(event.x, event.y)
            self.drag_button = event.button
            return True
        if event.button == 1:
            self.drag_origin = self.normalized_point(event.x, event.y)
            self.drag_button = event.button
            self.video.grab_focus()
            return True
        return False

    def on_pointer_up(self, _widget, event):
        if event.button == 1 and self.scrollbar_drag_y is not None:
            self.scrollbar_drag_y = None
            return True
        if self.cutout_mode and event.button == 1 and self.cutout_press is not None:
            start = self.drag_origin
            press_x, press_y, _pressed_at, _window_position = self.cutout_press
            self.cutout_press = None
            self.drag_origin = None
            if not self.cutout_move_started and start is not None:
                end = self.normalized_point(event.x, event.y)
                if end is None:
                    return True
                distance = (
                    abs(start[0] - end[0]) + abs(start[1] - end[1])
                )
                if distance >= 160:
                    self.send_command(
                        f"SWIPE {start[0]} {start[1]} {end[0]} {end[1]} 350"
                    )
                    self.update_scrollbar_position(
                        (start[1] - end[1]) / 10000 * 0.8
                    )
                else:
                    self.send_command(f"TAP {end[0]} {end[1]}")
            self.cutout_move_started = False
            return True
        if self.window_drag_origin is not None and event.button == 1:
            start = self.drag_origin
            origin_x, origin_y = self.window_drag_origin
            moved = abs(event.x_root - origin_x) + abs(event.y_root - origin_y) >= 8
            self.drag_origin = None
            self.window_drag_origin = None
            if not moved and start is not None:
                self.send_command(f"TAP {start[0]} {start[1]}")
            self.video.grab_focus()
            return True
        if event.button != self.drag_button or self.drag_origin is None:
            return False
        start = self.drag_origin
        end = self.normalized_point(event.x, event.y)
        self.drag_origin = None
        self.drag_button = None
        if end is None or start is None:
            return True
        if event.button == 3 and (
            abs(start[0] - end[0]) + abs(start[1] - end[1]) >= 160
        ):
            self.send_command(
                f"SWIPE {start[0]} {start[1]} {end[0]} {end[1]} 350"
            )
            self.update_scrollbar_position((start[1] - end[1]) / 10000 * 0.8)
            return True
        if event.button != 1:
            return True
        if abs(start[0] - end[0]) + abs(start[1] - end[1]) < 160:
            self.send_command(f"TAP {end[0]} {end[1]}")
        else:
            self.send_command(f"SWIPE {start[0]} {start[1]} {end[0]} {end[1]} 350")
            self.update_scrollbar_position((start[1] - end[1]) / 10000 * 0.8)
        self.video.grab_focus()
        return True

    def on_pointer_move(self, _widget, event):
        if self.cutout_press is not None and not self.cutout_move_started:
            press_x, press_y, pressed_at, (window_x, window_y) = self.cutout_press
            distance = abs(event.x_root - press_x) + abs(event.y_root - press_y)
            if distance >= 8 and time.monotonic() - pressed_at >= 0.25:
                self.move(
                    round(window_x + event.x_root - press_x),
                    round(window_y + event.y_root - press_y),
                )
                self.cutout_move_started = True
                return True
        if self.cutout_press is not None and self.cutout_move_started:
            press_x, press_y, _pressed_at, (window_x, window_y) = self.cutout_press
            self.move(
                round(window_x + event.x_root - press_x),
                round(window_y + event.y_root - press_y),
            )
            return True
        if self.scrollbar_drag_y is None:
            return False
        _left, track_top, _width, track_height, _thumb_top, thumb_height = (
            self.scrollbar_geometry()
        )
        delta = event.y - self.scrollbar_drag_y
        step_distance = max(24.0, track_height * 0.16)
        steps = int(abs(delta) / step_distance)
        if steps:
            direction = "DOWN" if delta > 0 else "UP"
            for _ in range(steps):
                self.send_scrollbar_step(direction, event.y)
            self.scrollbar_drag_y += (1 if delta > 0 else -1) * steps * step_distance
        self.scrollbar_position = min(
            1.0,
            max(0.0, (event.y - track_top - thumb_height / 2)
                / (track_height - thumb_height)),
        )
        self.video.queue_draw()
        return True

    def on_scroll(self, _widget, event):
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            has_delta, delta_x, delta_y = event.get_scroll_deltas()
            if not has_delta or abs(delta_y) < 0.01:
                return True
            direction = "DOWN" if delta_y < 0 else "UP"
        elif event.direction == Gdk.ScrollDirection.UP:
            direction = "DOWN"
        elif event.direction == Gdk.ScrollDirection.DOWN:
            direction = "UP"
        else:
            return True
        point = self.normalized_point(event.x, event.y)
        if point is not None:
            self.send_command(f"SCROLL {point[0]} {point[1]} {direction}")
            self.update_scrollbar_position(0.07 if direction == "UP" else -0.07)
        return True

    def on_key_press(self, _widget, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            if event.keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self.change_zoom(0.2)
                return True
            if event.keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self.change_zoom(-0.2)
                return True
            if event.keyval == Gdk.KEY_a:
                self.send_command("SELECT_ALL")
                return True
        if event.keyval == Gdk.KEY_Escape:
            self.send_command("BACK")
            return True
        if event.keyval == Gdk.KEY_BackSpace:
            self.send_command("EDIT_BACKSPACE")
            return True
        if event.keyval == Gdk.KEY_Delete:
            self.send_command("EDIT_DELETE")
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if event.state & Gdk.ModifierType.SHIFT_MASK:
                self.send_command("EDIT_NEWLINE")
            else:
                self.send_command("EDIT_ENTER")
            return True
        if event.keyval == Gdk.KEY_Home:
            self.send_command("HOME")
            return True
        if event.keyval == Gdk.KEY_F11:
            self.toggle_fullscreen()
            return True
        if event.keyval == Gdk.KEY_F10:
            self.set_cutout_mode(not self.cutout_mode)
            return True
        if event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
            return False
        if self.im_context.filter_keypress(event):
            return True
        codepoint = Gdk.keyval_to_unicode(event.keyval)
        if codepoint:
            self.send_text(chr(codepoint))
            return True
        return False

    def on_key_release(self, _widget, event):
        return self.im_context.filter_keypress(event)

    def toggle_fullscreen(self, _button=None):
        if self.get_window() and self.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
            self.unfullscreen()
        else:
            self.fullscreen()

    def on_draw(self, widget, context):
        allocation = widget.get_allocation()
        if self.cutout_mode:
            import cairo

            context.save()
            context.set_operator(cairo.OPERATOR_CLEAR)
            context.paint()
            context.restore()
            radius = min(allocation.width, allocation.height) * 0.09
            self.rounded_rectangle(
                context, 0, 0, allocation.width, allocation.height, radius
            )
            context.clip()
        else:
            context.set_source_rgb(0.02, 0.03, 0.04)
            context.paint()
        if self.frame_data is None:
            if not self.cutout_mode:
                context.set_source_rgb(0.72, 0.78, 0.81)
                context.select_font_face("Sans", 0, 0)
                context.set_font_size(15)
                context.move_to(24, 34)
                context.show_text("Waiting for phone video…")
            return False

        left, top, width, height = self.image_rect()
        scale = width / self.frame_width
        surface = self.frame_surface
        context.save()
        context.translate(left, top)
        context.scale(scale, scale)
        context.set_source_surface(surface, 0, 0)
        context.get_source().set_filter(1)
        context.paint()
        context.restore()
        rail_x, rail_top, rail_width, rail_height, thumb_top, thumb_height = (
            self.scrollbar_geometry()
        )
        context.save()
        context.set_source_rgba(0.02, 0.05, 0.07, 0.48)
        context.set_line_width(rail_width)
        context.move_to(rail_x + rail_width / 2, rail_top)
        context.line_to(rail_x + rail_width / 2, rail_top + rail_height)
        context.stroke()
        context.set_source_rgba(0.42, 0.91, 0.81, 0.9)
        thumb_width = rail_width + 2
        self.rounded_rectangle(
            context,
            rail_x + (rail_width - thumb_width) / 2,
            thumb_top,
            thumb_width,
            thumb_height,
            thumb_width / 2,
        )
        context.fill()
        context.restore()
        return False

    @staticmethod
    def rounded_rectangle(context, x, y, width, height, radius):
        context.new_sub_path()
        context.arc(x + width - radius, y + radius, radius, -1.5708, 0)
        context.arc(x + width - radius, y + height - radius, radius, 0, 1.5708)
        context.arc(x + radius, y + height - radius, radius, 1.5708, 3.1416)
        context.arc(x + radius, y + radius, radius, 3.1416, 4.7124)
        context.close_path()

    def on_new_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.ERROR
        structure = sample.get_caps().get_structure(0)
        width = structure.get_value("width")
        height = structure.get_value("height")
        buffer = sample.get_buffer()
        success, mapped = buffer.map(Gst.MapFlags.READ)
        if not success:
            return Gst.FlowReturn.ERROR
        pixels = bytearray(mapped.data)
        buffer.unmap(mapped)
        with self.pending_frame_lock:
            self.pending_frame = (pixels, width, height)
        return Gst.FlowReturn.OK

    def display_latest_frame(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        with self.pending_frame_lock:
            frame = self.pending_frame
            self.pending_frame = None
        if frame is not None:
            self.update_frame(*frame)
        return GLib.SOURCE_CONTINUE

    def update_frame(self, pixels, width, height):
        if self.closed:
            return GLib.SOURCE_REMOVE
        first_frame = not self.frame_width or not self.frame_height
        self.frame_data = pixels
        self.frame_width = width
        self.frame_height = height
        self.frame_surface = cairo_surface(pixels, width, height)
        if self.cutout_mode and first_frame:
            self.resize(*self.cutout_size())
        self.frames_in_interval += 1
        now = time.monotonic()
        elapsed = now - self.fps_interval_started
        if elapsed >= 1.0:
            self.current_fps = self.frames_in_interval / elapsed
            self.frames_in_interval = 0
            self.fps_interval_started = now
        phone_orientation = "landscape" if width > height else "portrait"
        self.status.set_text(
            f"LIVE · {self.current_fps:.0f} fps · {width} × {height} · {phone_orientation}"
        )
        self.video.queue_draw()
        return GLib.SOURCE_REMOVE

    def read_stream(self, connection):
        disconnect_message = "Phone disconnected · waiting for the same session to reconnect"
        try:
            while not self.closed and self.connection is connection:
                header = receive_exact(connection, 4)
                if header is None:
                    break
                size = int.from_bytes(header, "big", signed=True)
                if size == STOP_PACKET_MARKER:
                    self.phone_stopped = True
                    GLib.idle_add(self.finish_phone_stop, connection)
                    return
                if size == STATUS_PACKET_MARKER:
                    status_size_bytes = receive_exact(connection, 4)
                    if status_size_bytes is None:
                        break
                    status_size = int.from_bytes(status_size_bytes, "big")
                    if status_size <= 0 or status_size > MAX_STATUS_SIZE:
                        raise ValueError(f"Invalid phone status size: {status_size}")
                    status_message = receive_exact(connection, status_size)
                    if status_message is None:
                        break
                    GLib.idle_add(self.on_phone_status, status_message.decode("utf-8", "replace"))
                    continue
                if size == AUDIO_PACKET_MARKER:
                    track_bytes = receive_exact(connection, 4)
                    size_bytes = receive_exact(connection, 4)
                    if track_bytes is None or size_bytes is None:
                        break
                    track_id = int.from_bytes(track_bytes, "big")
                    track = AUDIO_TRACKS.get(track_id)
                    audio_size = int.from_bytes(size_bytes, "big")
                    if track is None or not 0 < audio_size <= MAX_PACKET_SIZE:
                        raise ValueError("Invalid phone audio packet.")
                    audio_packet = receive_exact(connection, audio_size)
                    if audio_packet is None:
                        break
                    buffer = Gst.Buffer.new_allocate(None, audio_size, None)
                    buffer.fill(0, audio_packet)
                    self.audio_sources[track].emit("push-buffer", buffer)
                    continue
                if size <= 0 or size > MAX_PACKET_SIZE:
                    raise ValueError(f"Invalid video packet size: {size}")
                packet = receive_exact(connection, size)
                if packet is None:
                    break
                if self.record_process is not None and self.record_process.stdin:
                    try:
                        self.record_process.stdin.write(packet)
                    except (BrokenPipeError, OSError):
                        GLib.idle_add(self.stop_recording)
                buffer = Gst.Buffer.new_allocate(None, size, None)
                buffer.fill(0, packet)
                self.source.emit("push-buffer", buffer)
        except (OSError, ValueError) as error:
            disconnect_message = f"Connection ended · {error}"
        finally:
            if not self.closed and not self.phone_stopped and self.connection is connection:
                GLib.idle_add(self.show_disconnected, disconnect_message, connection)

    def finish_phone_stop(self, connection):
        if self.closed or self.connection is not connection:
            return GLib.SOURCE_REMOVE
        self.status.set_text("Mirroring stopped by phone.")
        self.destroy()
        return GLib.SOURCE_REMOVE

    def show_disconnected(self, message, connection):
        if not self.closed:
            if self.connection is not connection:
                return GLib.SOURCE_REMOVE
            try:
                connection.close()
            except OSError:
                pass
            self.status.set_text(message)
            self.device_status.set_text("Phone disconnected")
            if self.reconnect_acceptor is not None:
                self.reconnect()
        return GLib.SOURCE_REMOVE

    def on_pipeline_error(self, _bus, message):
        error, debug = message.parse_error()
        print(f"mirror viewer: {error.message}: {debug or ''}")
        self.status.set_text("Video decode error; check GStreamer H.264 support")

    def on_audio_pipeline_error(self, _bus, message):
        error, debug = message.parse_error()
        print(f"mirror audio: {error.message}: {debug or ''}")
        self.status.set_text(f"Phone audio unavailable · {error.message}")

    def on_destroy(self, *_args):
        self.closed = True
        self.send_command("DISCONNECT")
        try:
            self.connection.close()
        except OSError:
            pass
        if self.record_process is not None:
            self.stop_recording()
        self.pipeline.set_state(Gst.State.NULL)
        self.audio_pipeline.set_state(Gst.State.NULL)
        try:
            self.connection.shutdown(2)
        except OSError:
            pass
        Gtk.main_quit()


def cairo_surface(pixels, width, height):
    import cairo

    return cairo.ImageSurface.create_for_data(
        pixels, cairo.FORMAT_RGB24, width, height, width * 4
    )


def show_mirror(connection, reconnect_acceptor=None):
    Gtk.init([])
    Gst.init(None)
    viewer = MirrorViewer(connection)
    viewer.set_reconnect_acceptor(reconnect_acceptor)
    viewer.show_all()
    Gtk.main()