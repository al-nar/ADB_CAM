#!/usr/bin/env python3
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
        self.drag_origin = None
        self.closed = False
        self.record_process = None
        self.zoom = 1.0
        self.current_fps = 0.0
        self.frames_in_interval = 0
        self.fps_interval_started = time.monotonic()
        self.phone_controls_enabled = None
        self.last_device_status = 0.0
        self.started_at = time.monotonic()

        self.set_default_size(1100, 820)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_resizable(True)
        icon_path = pathlib.Path(__file__).with_name("cam-rec-mirror.svg")
        if icon_path.is_file():
            self.set_icon_from_file(str(icon_path))
        self.connect("destroy", self.on_destroy)
        self.connect("key-press-event", self.on_key_press)
        self.connect("key-release-event", self.on_key_release)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.get_style_context().add_class("mirror-root")
        self.add(root)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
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

        tools_menu.append(Gtk.SeparatorMenuItem())
        adb_tools_item = Gtk.MenuItem.new_with_label("Open ADB tools…")
        adb_tools_item.connect("activate", self.open_phone_tools)
        tools_menu.append(adb_tools_item)
        help_item = Gtk.MenuItem.new_with_label("Connection & controls help")
        help_item.connect("activate", self.show_help)
        tools_menu.append(help_item)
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
            | Gdk.EventMask.SCROLL_MASK
        )
        self.video.connect("draw", self.on_draw)
        self.video.connect("button-press-event", self.on_pointer_down)
        self.video.connect("button-release-event", self.on_pointer_up)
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
        self.source = self.pipeline.get_by_name("mirror_source")
        sink = self.pipeline.get_by_name("mirror_sink")
        sink.connect("new-sample", self.on_new_sample)
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self.on_pipeline_error)
        self.pipeline.set_state(Gst.State.PLAYING)

        self.reader = threading.Thread(target=self.read_stream, daemon=True)
        self.reader.start()
        self.send_command("HELLO 1")
        GLib.timeout_add_seconds(20, self.refresh_phone_status)

    def install_style(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(
            b"""
            .mirror-root { background-color: #0b1118; }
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

    def on_pointer_down(self, _widget, event):
        if event.button == 1:
            self.drag_origin = self.normalized_point(event.x, event.y)
            return True
        return False

    def on_pointer_up(self, _widget, event):
        if event.button != 1 or self.drag_origin is None:
            return False
        start = self.drag_origin
        end = self.normalized_point(event.x, event.y)
        self.drag_origin = None
        if end is None or start is None:
            return True
        if abs(start[0] - end[0]) + abs(start[1] - end[1]) < 160:
            self.send_command(f"TAP {end[0]} {end[1]}")
        else:
            self.send_command(f"SWIPE {start[0]} {start[1]} {end[0]} {end[1]} 350")
        self.video.grab_focus()
        return True

    def on_scroll(self, _widget, event):
        if event.direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.LEFT):
            direction = "UP"
        else:
            direction = "DOWN"
        self.send_command(f"SCROLL {direction}")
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
        context.set_source_rgb(0.02, 0.03, 0.04)
        context.paint()
        if self.frame_data is None:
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
        return False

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
        GLib.idle_add(self.update_frame, pixels, width, height)
        return Gst.FlowReturn.OK

    def update_frame(self, pixels, width, height):
        if self.closed:
            return GLib.SOURCE_REMOVE
        self.frame_data = pixels
        self.frame_width = width
        self.frame_height = height
        self.frame_surface = cairo_surface(pixels, width, height)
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

    def read_stream(self):
        disconnect_message = (
            "Phone disconnected · check the receiver, then start sharing again on the phone"
        )
        try:
            while not self.closed:
                header = receive_exact(self.connection, 4)
                if header is None:
                    break
                size = int.from_bytes(header, "big", signed=True)
                if size == STATUS_PACKET_MARKER:
                    status_size_bytes = receive_exact(self.connection, 4)
                    if status_size_bytes is None:
                        break
                    status_size = int.from_bytes(status_size_bytes, "big")
                    if status_size <= 0 or status_size > MAX_STATUS_SIZE:
                        raise ValueError(f"Invalid phone status size: {status_size}")
                    status_message = receive_exact(self.connection, status_size)
                    if status_message is None:
                        break
                    GLib.idle_add(self.on_phone_status, status_message.decode("utf-8", "replace"))
                    continue
                if size <= 0 or size > MAX_PACKET_SIZE:
                    raise ValueError(f"Invalid video packet size: {size}")
                packet = receive_exact(self.connection, size)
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
            if not self.closed:
                self.source.emit("end-of-stream")
                GLib.idle_add(self.show_disconnected, disconnect_message)
                GLib.timeout_add_seconds(2, self.close_disconnected_window)

    def show_disconnected(self, message):
        if not self.closed:
            self.status.set_text(message)
            self.device_status.set_text("Phone disconnected")
        return GLib.SOURCE_REMOVE

    def close_disconnected_window(self):
        if not self.closed:
            self.destroy()
        return GLib.SOURCE_REMOVE

    def on_pipeline_error(self, _bus, message):
        error, debug = message.parse_error()
        print(f"mirror viewer: {error.message}: {debug or ''}")
        self.status.set_text("Video decode error; check GStreamer H.264 support")

    def on_destroy(self, *_args):
        self.closed = True
        self.send_command("DISCONNECT")
        if self.record_process is not None:
            self.stop_recording()
        self.pipeline.set_state(Gst.State.NULL)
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


def show_mirror(connection):
    Gtk.init([])
    Gst.init(None)
    viewer = MirrorViewer(connection)
    viewer.show_all()
    Gtk.main()