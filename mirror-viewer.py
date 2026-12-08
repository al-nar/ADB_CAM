#!/usr/bin/env python3
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Gst", "1.0")
from gi.repository import Gdk, GLib, Gst, Gtk


APP_NAME = "CAM_REC Phone Mirror"
MAX_PACKET_SIZE = 8 * 1024 * 1024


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
        self.frame_width = 0
        self.frame_height = 0
        self.drag_origin = None
        self.closed = False

        self.set_default_size(1100, 760)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_resizable(True)
        self.connect("destroy", self.on_destroy)
        self.connect("key-press-event", self.on_key_press)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.get_style_context().add_class("mirror-root")
        self.add(root)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.set_border_width(10)
        toolbar.get_style_context().add_class("toolbar")
        root.pack_start(toolbar, False, False, 0)

        self.add_tool_button(toolbar, "go-previous-symbolic", "Back", "Go back", "BACK")
        self.add_tool_button(toolbar, "go-home-symbolic", "Home", "Go to home screen", "HOME")
        self.add_tool_button(toolbar, "view-grid-symbolic", "Recents", "Show recent apps", "RECENTS")

        separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        toolbar.pack_start(separator, False, False, 4)

        fit_button = self.add_tool_button(
            toolbar, "zoom-fit-best-symbolic", "Fit", "Fit the full phone screen", None
        )
        fit_button.connect("clicked", lambda _button: self.video.queue_draw())
        self.fullscreen_button = self.add_tool_button(
            toolbar, "view-fullscreen-symbolic", "Fullscreen", "Toggle fullscreen", None
        )
        self.fullscreen_button.connect("clicked", self.toggle_fullscreen)

        self.status = Gtk.Label(label="Connecting to phone…", xalign=1)
        self.status.get_style_context().add_class("status")
        toolbar.pack_end(self.status, True, True, 6)

        self.video = Gtk.DrawingArea()
        self.video.set_can_focus(True)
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

    def install_style(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(
            b"""
            .mirror-root { background-color: #111820; }
            .toolbar { background-color: #1d2933; color: #eef4f7; }
            .toolbar button { color: #eef4f7; background-image: none; background-color: #293945; border: 1px solid #405461; border-radius: 6px; padding: 6px 12px; }
            .toolbar button:hover { background-color: #36515c; }
            .toolbar button:active { background-color: #176f70; }
            .status { color: #a9bac2; padding-right: 8px; }
            .video-area { background-color: #05080b; }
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
        except OSError:
            self.status.set_text("Phone disconnected")

    def image_rect(self):
        allocation = self.video.get_allocation()
        if not self.frame_width or not self.frame_height:
            return 0.0, 0.0, float(allocation.width), float(allocation.height)
        scale = min(
            allocation.width / self.frame_width,
            allocation.height / self.frame_height,
        )
        width = self.frame_width * scale
        height = self.frame_height * scale
        return (allocation.width - width) / 2, (allocation.height - height) / 2, width, height

    def normalized_point(self, x, y):
        left, top, width, height = self.image_rect()
        if width <= 0 or height <= 0:
            return None
        x = min(1.0, max(0.0, (x - left) / width))
        y = min(1.0, max(0.0, (y - top) / height))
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
        if event.keyval in (Gdk.KEY_Escape, Gdk.KEY_BackSpace):
            self.send_command("BACK")
            return True
        if event.keyval == Gdk.KEY_F11:
            self.toggle_fullscreen()
            return True
        return False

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
        self.status.set_text(f"LIVE  ·  {width} × {height}")
        self.video.queue_draw()
        return GLib.SOURCE_REMOVE

    def read_stream(self):
        try:
            while not self.closed:
                header = receive_exact(self.connection, 4)
                if header is None:
                    break
                size = int.from_bytes(header, "big")
                if size <= 0 or size > MAX_PACKET_SIZE:
                    raise ValueError(f"Invalid video packet size: {size}")
                packet = receive_exact(self.connection, size)
                if packet is None:
                    break
                buffer = Gst.Buffer.new_allocate(None, size, None)
                buffer.fill(0, packet)
                self.source.emit("push-buffer", buffer)
        except (OSError, ValueError) as error:
            GLib.idle_add(self.status.set_text, f"Stream ended: {error}")
        finally:
            if not self.closed:
                self.source.emit("end-of-stream")
                GLib.idle_add(self.status.set_text, "Phone disconnected")

    def on_pipeline_error(self, _bus, message):
        error, debug = message.parse_error()
        print(f"mirror viewer: {error.message}: {debug or ''}")
        self.status.set_text("Video decode error; check GStreamer H.264 support")

    def on_destroy(self, *_args):
        self.closed = True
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