#!/usr/bin/env python3
import os, sys, math, signal, gi, cairo
gi.require_version('Gtk', '3.0')
gi.require_version('Gst', '1.0')
from gi.repository import Gtk, Gst, Gdk, GLib

# Camera device. record-toggle.sh sets CAM_DEVICE (phone = /dev/video10,
# PC camera = /dev/video0). An argument also works: circle-cam.py /dev/video10
DEVICE = sys.argv[1] if len(sys.argv) > 1 else (os.environ.get("CAM_DEVICE") or "/dev/video0")
# Mirror the preview (natural for a front camera). Set CAM_MIRROR=0 to disable.
MIRROR = os.environ.get("CAM_MIRROR", "1") != "0"
# Layout: "circle" = small round overlay (default), "fullscreen" = the camera
# fills the whole screen (black bars if the picture is not the same shape).
FULLSCREEN = (os.environ.get("CAM_LAYOUT") or "circle").lower() in ("full", "fullscreen")

if not os.path.exists(DEVICE):
    sys.exit(1)

# Rotation of the picture in 90-degree steps (0, 90, 180, 270 clockwise).
# Middle-click the circle to turn it. The choice is remembered per camera
# (front / back / pc) so you only have to set it once.
FACING = os.environ.get("CAM_FACING") or "default"
ROT_FILE = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "record-toggle", f"rotation_{FACING}")


# Digital zoom (centred). Steps are chosen so each press is clearly visible.
ZOOM_LEVELS = [1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0]
# record-toggle.sh writes "in" / "out" / "reset" lines here and sends SIGUSR2.
CMD_FILE = os.environ.get("CAM_CMD_FILE", "")


def step_zoom_index(idx, delta):
    return max(0, min(len(ZOOM_LEVELS) - 1, idx + delta))


GEOM_FILE = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "record-toggle", "circle_geometry")


def load_geometry(bounds):
    """Saved circle position/size as (x, y, size), or None if missing or off-screen."""
    try:
        with open(GEOM_FILE) as f:
            x, y, size = (int(v) for v in f.read().split())
        bx, by, bw, bh = bounds
        if 100 <= size <= 550 and bx <= x <= bx + bw - 60 and by <= y <= by + bh - 60:
            return x, y, size
    except Exception:
        pass
    return None


try:
    DEFAULT_ROT = int(os.environ.get("CAM_ROTATE_DEFAULT") or 0) % 4
except ValueError:
    DEFAULT_ROT = 0


def load_rotation():
    # Your saved choice wins; otherwise use the orientation worked out from the phone.
    try:
        with open(ROT_FILE) as f:
            return int(f.read().strip()) % 4
    except Exception:
        return DEFAULT_ROT


def save_rotation(value):
    try:
        os.makedirs(os.path.dirname(ROT_FILE), exist_ok=True)
        with open(ROT_FILE, "w") as f:
            f.write(str(value % 4))
    except Exception:
        pass

Gst.init(None)


class CircleCam(Gtk.Window):
    def __init__(self, device=DEVICE, size=240):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.size = size
        self.surface = None
        self.reported_first_frame = False
        self.resizing = False
        self.quitting = False
        self.rotation = load_rotation()
        self.zoom_idx = 0
        self.zoom = ZOOM_LEVELS[0]
        self.drag_start_x = 0
        self.drag_start_y = 0
        self.start_size = size

        self.set_app_paintable(True)
        self.set_can_focus(True)
        screen = self.get_screen()
        if FULLSCREEN:
            # A normal window: title bar with minimize / maximize / close, resizable,
            # shown in the taskbar so it can be restored after minimizing.
            self.set_title("Camera")
            self.set_decorated(True)
            self.set_resizable(True)
            self.set_type_hint(Gdk.WindowTypeHint.NORMAL)
            self.set_skip_taskbar_hint(False)
        else:
            self.set_decorated(False)
            self.set_keep_above(True)
            self.stick()
            self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
            self.set_skip_taskbar_hint(True)
            self.set_default_size(size, size)
            visual = screen.get_rgba_visual()
            if visual:
                self.set_visual(visual)

        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        geom = monitor.get_geometry()
        if FULLSCREEN:
            # Start maximized on the primary monitor; the window can be resized,
            # un-maximized, minimized or moved like any other.
            self.set_default_size(int(geom.width * 0.8), int(geom.height * 0.8))
            self.move(geom.x + int(geom.width * 0.1), geom.y + int(geom.height * 0.1))
            self.maximize()
        else:
            saved = load_geometry((geom.x, geom.y, geom.width, geom.height))
            if saved:
                x, y, self.size = saved          # come back where it was left
                self.set_default_size(self.size, self.size)
                self.move(x, y)
            else:
                # Include the monitor offset so it also works on multi-monitor setups.
                self.move(geom.x + geom.width - size - 30, geom.y + geom.height - size - 50)

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK |
            Gdk.EventMask.BUTTON_RELEASE_MASK |
            Gdk.EventMask.POINTER_MOTION_MASK |
            Gdk.EventMask.SCROLL_MASK |
            Gdk.EventMask.SMOOTH_SCROLL_MASK |
            Gdk.EventMask.KEY_PRESS_MASK
        )
        self.connect("button-press-event", self.on_button_press)
        self.connect("button-release-event", self.on_button_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("scroll-event", self.on_scroll)
        self.connect("key-press-event", self.on_key_press)

        self.darea = Gtk.DrawingArea()
        self.darea.connect("draw", self.on_draw)
        self.add(self.darea)

        flip = "videoflip method=horizontal-flip ! " if MIRROR else ""
        # 0 = none, 1 = 90 clockwise, 2 = 180, 3 = 90 counter-clockwise
        rot = f"videoflip name=rot method={self.rotation} ! "
        tail = (
            f"videoscale ! video/x-raw,format=BGRx,width=640,height=640 ! "
            f"appsink name=sink emit-signals=True max-buffers=1 drop=True"
        )
        # Centre-crop to a square first so 16:9 phone video is not squashed
        # into a circle; fall back to the plain pipeline if the element is missing.
        if FULLSCREEN:
            # Keep the camera's own shape and resolution; it is fitted to the screen when drawn.
            tail_full = (
                "videoconvert ! video/x-raw,format=BGRx ! "
                "appsink name=sink emit-signals=True max-buffers=1 drop=True"
            )
            candidates = [f"v4l2src device={device} ! videoconvert ! {rot}{flip}{tail_full}"]
        else:
            candidates = [
                f"v4l2src device={device} ! videoconvert ! {rot}aspectratiocrop aspect-ratio=1/1 ! {flip}{tail}",
                f"v4l2src device={device} ! videoconvert ! {rot}{flip}{tail}",
            ]
        self.pipeline = None
        for pipe_str in candidates:
            try:
                self.pipeline = Gst.parse_launch(pipe_str)
                break
            except Exception:
                self.pipeline = None
        if self.pipeline is None:
            sys.exit(1)

        self.rot = self.pipeline.get_by_name("rot")
        sink = self.pipeline.get_by_name("sink")
        sink.connect("new-sample", self.on_new_sample)

        # Quit (and release the camera) if the stream dies, instead of
        # leaving a frozen/blank overlay behind.
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self.on_bus_problem)
        bus.connect("message::eos", self.on_bus_problem)

        self.connect("destroy", self.on_quit)
        self.show_all()
        if not FULLSCREEN:
            self.set_keep_above(True)
            GLib.timeout_add(1000, self.keep_top)

        # Release the camera cleanly on SIGTERM/SIGINT (sent by record-toggle.sh).
        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.on_signal)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self.on_rotate_signal)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, self.on_cmd_signal)

        ret = self.pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            sys.exit(1)

    def keep_top(self):
        if not FULLSCREEN:
            self.set_keep_above(True)
        return True

    def on_new_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample:
            buf = sample.get_buffer()
            st = sample.get_caps().get_structure(0)
            w, h = st.get_value("width"), st.get_value("height")
            ok, mapinfo = buf.map(Gst.MapFlags.READ)
            if ok:
                data = bytearray(mapinfo.data)
                self.surface = cairo.ImageSurface.create_for_data(
                    data, cairo.FORMAT_RGB24, w, h, w * 4
                )
                buf.unmap(mapinfo)
                if not self.reported_first_frame:
                    self.reported_first_frame = True
                    print(f"CAMERA_FRAME_READY {os.getpid()}", flush=True)
                GLib.idle_add(self.darea.queue_draw)
        return Gst.FlowReturn.OK

    def on_draw(self, widget, cr):
        if FULLSCREEN:
            alloc = widget.get_allocation()
            W, H = alloc.width, alloc.height
            cr.set_source_rgb(0, 0, 0)
            cr.paint()
            surf = self.surface
            if surf:
                w, h = surf.get_width(), surf.get_height()
                scale = max(W / w, H / h) * self.zoom   # fill the window, cropping excess, then zoom
                cr.translate(W / 2, H / 2)
                cr.scale(scale, scale)
                cr.translate(-w / 2, -h / 2)
                cr.set_source_surface(surf, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_BEST)
                cr.paint()
            return False

        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        cr.arc(self.size / 2, self.size / 2, self.size / 2, 0, 2 * math.pi)
        cr.clip()

        if self.surface:
            scale = self.size / 640.0 * self.zoom
            cr.translate(self.size / 2, self.size / 2)
            cr.scale(scale, scale)
            cr.translate(-320, -320)          # centre of the 640x640 picture
            cr.set_source_surface(self.surface, 0, 0)
            cr.paint()
        return False

    def on_button_press(self, widget, event):
        if FULLSCREEN and event.button != 2:
            return   # fullscreen: only middle-click (rotate) is active
        if event.button == 1:
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
        elif event.button == 2:
            self.rotate_step()
        elif event.button == 3:
            self.resizing = True
            self.drag_start_x = event.x_root
            self.drag_start_y = event.y_root
            self.start_size = self.size

    def zoom_step(self, delta):
        self.zoom_idx = step_zoom_index(self.zoom_idx, delta)
        self.zoom = ZOOM_LEVELS[self.zoom_idx]
        self.darea.queue_draw()

    def zoom_reset(self):
        self.zoom_idx = 0
        self.zoom = ZOOM_LEVELS[0]
        self.darea.queue_draw()

    def on_cmd_signal(self):
        # Commands from the keyboard shortcuts (record-toggle.sh zoom in|out|reset).
        cmds = []
        try:
            with open(CMD_FILE) as f:
                cmds = f.read().split()
            open(CMD_FILE, "w").close()
        except Exception:
            pass
        for c in cmds:
            if c == "in":
                self.zoom_step(1)
            elif c == "out":
                self.zoom_step(-1)
            elif c == "reset":
                self.zoom_reset()
        return GLib.SOURCE_CONTINUE

    def rotate_step(self):
        self.rotation = (self.rotation + 1) % 4
        self.apply_rotation()
        save_rotation(self.rotation)

    def on_rotate_signal(self):
        self.rotate_step()
        return GLib.SOURCE_CONTINUE      # keep listening for more

    def on_key_press(self, widget, event):
        if event.keyval in (Gdk.KEY_r, Gdk.KEY_R):
            self.rotate_step()
            return True
        if event.keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom_step(1)
            return True
        if event.keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom_step(-1)
            return True
        if event.keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
            self.zoom_reset()
            return True
        return False

    def apply_rotation(self):
        # Change the live pipeline; no restart needed.
        try:
            Gst.util_set_object_arg(self.rot, "method", str(self.rotation))
        except Exception as e:
            print(f"circle-cam: could not rotate: {e}", file=sys.stderr)

    def on_button_release(self, widget, event):
        if event.button == 3:
            self.resizing = False

    def on_motion(self, widget, event):
        if FULLSCREEN:
            return
        if self.resizing:
            delta = max(event.x_root - self.drag_start_x, event.y_root - self.drag_start_y)
            new_size = int(max(100, min(550, self.start_size + delta)))
            if new_size != self.size:
                self.size = new_size
                self.resize(self.size, self.size)
                self.darea.queue_draw()

    def on_scroll(self, widget, event):
        d = 0
        if event.direction == Gdk.ScrollDirection.UP or event.delta_y < 0:
            d = 1
        elif event.direction == Gdk.ScrollDirection.DOWN or event.delta_y > 0:
            d = -1
        if d == 0:
            return
        if FULLSCREEN or (event.state & Gdk.ModifierType.CONTROL_MASK):
            self.zoom_step(d)               # window: scroll zooms; circle: Ctrl+scroll zooms
            return
        new_size = max(100, min(550, self.size + 20 * d))
        self.size = new_size
        self.resize(self.size, self.size)
        self.darea.queue_draw()

    def on_bus_problem(self, bus, message):
        if message.type == Gst.MessageType.ERROR:
            err, _dbg = message.parse_error()
            print(f"circle-cam: {err.message}", file=sys.stderr)
        self.on_quit()

    def save_geometry(self):
        if FULLSCREEN:
            return
        try:
            x, y = self.get_position()
            os.makedirs(os.path.dirname(GEOM_FILE), exist_ok=True)
            with open(GEOM_FILE, "w") as f:
                f.write(f"{x} {y} {self.size}")
        except Exception:
            pass

    def on_signal(self):
        self.save_geometry()
        self.on_quit()
        return GLib.SOURCE_REMOVE

    def on_quit(self, *args):
        if self.quitting:
            return
        self.quitting = True
        self.pipeline.set_state(Gst.State.NULL)
        Gtk.main_quit()


CircleCam()
Gtk.main()
