"""Covers every monitor of the private session with a picture. show.py pattern | show.py <folder with 1.png, 2.png>
| show.py window (an ordinary one) | show.py taking <file> (takes files that are dropped on it) | show.py moving (a block that moves 8 pixels per frame, and a frame counter as black and white bits)."""
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk

sys.path[:0] = [__file__.rsplit("/", 1)[0], __file__.rsplit("/", 3)[0]]
import driver
from screenshutter.monitors import Monitors


class Picture(Gtk.Widget):
    def __init__(self, texture):
        super().__init__(hexpand=True, vexpand=True)
        self.texture = texture
        self.set_cursor_from_name("none" if sys.argv[1] == "moving" else "default")

    def do_snapshot(self, snapshot):
        area = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())
        snapshot.append_scaled_texture(self.texture, Gsk.ScalingFilter.NEAREST, area)


STARTED = time.monotonic()  # the same for every monitor


class Moving(Gtk.Widget):
    """Bands in known colours; at the top 16 squares count the pictures in binary."""

    def __init__(self, base):
        super().__init__(hexpand=True, vexpand=True)
        self.base, self.count = base, 0
        self.add_tick_callback(self.tick)

    def tick(self, *_):
        self.count = int((time.monotonic() - STARTED) * 60)
        self.queue_draw()
        return True

    def do_snapshot(self, snapshot):
        def box(colour, x, y, w, h):
            rgba = Gdk.RGBA()
            rgba.parse(colour)
            snapshot.append_color(rgba, Graphene.Rect().init(x, y, w, h))
        width, height = self.get_width(), self.get_height()
        box(self.base, 0, 0, width, height)
        box("#ff0000", 0, 0, 100, 100)  # corners, so a turned or shifted picture is noticed
        box("#00ff00", width - 100, 0, 100, 100)
        box("#0000ff", 0, height - 100, 100, 100)
        box("#ffff00", width - 100, height - 100, 100, 100)
        for bit in range(16):
            box("#ffffff" if self.count >> bit & 1 else "#000000", 200 + bit * 40, 200, 40, 40)
        box("#ffffff", self.count * 8 % width, height / 2, 80, 80)


def main(app):
    if sys.argv[1] == "window":  # an ordinary window that fills the screen below the top bar
        window = Gtk.Window(application=app, child=Gtk.Label(label="Another program"), title="Another program")
        window.maximize()
        window.present()
        return
    known = Monitors(lambda: None)
    if sys.argv[1] == "taking":  # another program, on the tall monitor, that files can be dropped on; it notes their paths
        window = Gtk.Window(application=app, child=Gtk.Label(label="Drop it here"), decorated=False, title="Taking")
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.connect("drop", lambda _t, files, _x, _y: open(sys.argv[2], "a").write(
            "".join(file.get_path() + "\n" for file in files.get_files())) > 0)
        window.add_controller(target)
        window.fullscreen_on_monitor(known.gdk(known.layout.monitors[1]))
        window.present()
        return
    for number, monitor in enumerate(known.layout.monitors):
        area, scale = monitor.rect, monitor.scale
        if sys.argv[1] == "moving":
            child = Moving(("#204060", "#602040", "#206040")[number])
        elif sys.argv[1] == "pattern":
            image = driver.pattern(*(round(value * scale) for value in (area.x, area.y, area.width, area.height)))
            child = Picture(Gdk.MemoryTexture.new(image.width, image.height, Gdk.MemoryFormat.R8G8B8,
                                                  GLib.Bytes.new(image.tobytes()), image.width * 3))
        else:
            child = Picture(Gdk.Texture.new_from_filename(f"{sys.argv[1]}/{number + 1}.png"))
        window = Gtk.Window(application=app, child=child, decorated=False, title="Picture")
        window.fullscreen_on_monitor(known.gdk(monitor))
        window.present()


app = Gtk.Application(application_id="test.show.Picture", flags=Gio.ApplicationFlags.NON_UNIQUE)
app.connect("activate", main)
app.run(None)
