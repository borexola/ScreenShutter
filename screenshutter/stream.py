"""A shot without GNOME's flash and sound: the first frame of the screen sharing that recordings use, with the same
remembered permission. The sharing lasts for that one frame. For GNOME (the ScreenCast portal and PipeWire)."""
from __future__ import annotations

import os
import threading
import time

from gi.repository import GLib
from PIL import Image

from . import recording as rules
from .geometry import Layout
from .share import Share, Token

PATIENCE = 0.9  # seconds from asking to the last frame. It normally takes less than a tenth of that
GONE = 700  # milliseconds until a question of GNOME that was closed has faded from the screen


def compose(layout: Layout, frames: dict) -> Image.Image:
    """The picture of the whole desktop, like the one GNOME makes, out of one for each monitor {connector: picture}."""
    size = rules.whole_picture(layout)
    picture = Image.new("RGBA", size, (0, 0, 0, 0))
    for monitor in layout.monitors:
        left, top, right, bottom = layout.source(monitor, size)
        frame = frames[monitor.connector]
        if frame.size != (right - left, bottom - top):
            frame = frame.resize((right - left, bottom - top), Image.Resampling.NEAREST)
        picture.paste(frame, (left, top))
    return picture


def warm_up():
    """Loading the parts takes longer than the shot itself, so it is done before the first one."""
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)
    return Gst if Gst.ElementFactory.find("pipewiresrc") and Gst.parse_launch("pipewiresrc ! appsink") else None


def one_frame(Gst, fd: int, node: int, until: float) -> Image.Image | None:
    pipeline = Gst.parse_launch(f"pipewiresrc fd={fd} path={node} num-buffers=1 ! video/x-raw,format=BGRx "
                                "! appsink name=out sync=false max-buffers=1")
    try:
        pipeline.set_state(Gst.State.PLAYING)
        sample = pipeline.get_by_name("out").emit("try-pull-sample", max(0, int((until - time.monotonic()) * Gst.SECOND)))
        if sample is None:
            return None
        details, buffer = sample.get_caps().get_structure(0), sample.get_buffer()
        size = details.get_value("width"), details.get_value("height")
        done, info = buffer.map(Gst.MapFlags.READ)
        if not done:
            return None
        try:
            return Image.frombuffer("RGB", size, info.data, "raw", "BGRX", info.size // size[1], 1).convert("RGBA")
        finally:
            buffer.unmap(info)
    finally:
        pipeline.set_state(Gst.State.NULL)


class StreamCapture:
    """One picture, used like `capture.Capture`: `ready(value)` gets what `prepare(picture)` made of it. `failed(kind, text)`
    says why there is none; whoever asked then takes it the usual way. kind: "unavailable", or "revoked" when GNOME does
    not know the permission any more. `marks`: how long each step took."""

    def __init__(self, layout: Layout, token: Token, pointer: bool, prepare, ready, failed):
        self.layout, self.token, self.pointer = layout, token, pointer
        self.prepare, self.ready, self.failed = prepare, ready, failed
        self.closed, self.share, self.marks, self.sizes = False, None, [], {}
        self.began = time.monotonic()
        threading.Thread(target=self._load, daemon=True).start()

    def _mark(self, name):
        self.marks.append((name, time.monotonic() - self.began))

    def _load(self):
        try:
            self.Gst = warm_up()
        except (ValueError, ImportError, GLib.Error):
            self.Gst = None
        GLib.idle_add(self._ask)

    def _ask(self):
        self._mark("loaded")
        if self.Gst is None:
            self._fail("GStreamer's part for the screen is not installed.")
        elif not self.token.read():
            self._fail("GNOME has not been asked yet.")
        else:
            self.until = time.monotonic() + PATIENCE
            GLib.timeout_add(int(PATIENCE * 1000) + 100, self._too_late)
            self.share = Share(self.token, self.pointer, self._shared, lambda _kind, text: self._fail(text),
                               lambda: self._fail("The sharing was ended."))
        return GLib.SOURCE_REMOVE

    def _too_late(self):
        """When GNOME still does not answer, it is asking the owner, in a window that would be in the picture."""
        if not self.closed and self.share.exchanging:
            self.share.cancel()
            self.token.forget()
            self.closed, failed = True, self.failed
            GLib.timeout_add(GONE, lambda: (failed("revoked", "GNOME asked again."), GLib.SOURCE_REMOVE)[1])
        else:
            self._fail("No picture came in time.")
        return GLib.SOURCE_REMOVE

    def abandon(self):
        """Nobody waits for it any more."""
        self.closed = True
        if self.share is not None:
            self.share.close()

    def _shared(self, streams, fd):
        self._mark("permission")
        nodes = rules.match_streams(self.layout, streams)
        if self.closed or rules.missing(self.layout.monitors, nodes):
            os.close(fd)
            self._fail("Not every monitor is shared.")
            return
        frames, wanted = {}, len(nodes)

        def fetch(connector, node):
            frame = one_frame(self.Gst, fd, node, self.until)
            GLib.idle_add(arrived, connector, frame)

        def arrived(connector, frame):
            frames[connector] = frame
            if frame is not None:
                self._mark(f"frame {connector}")
                self.sizes[connector] = frame.size
            if len(frames) == wanted:
                os.close(fd)
                if None in frames.values():
                    self._fail("No picture came in time.")
                elif not self.closed:
                    self.share.close()
                    threading.Thread(target=self._finish, args=(frames,), daemon=True).start()
            return GLib.SOURCE_REMOVE
        for connector, node in nodes.items():
            threading.Thread(target=fetch, args=(connector, node), daemon=True).start()

    def _finish(self, frames):
        try:
            value, problem = self.prepare(compose(self.layout, frames)), ""
        except Exception as error:  # told, not lost in a thread
            value, problem = None, str(error) or type(error).__name__
        GLib.idle_add(self._finished, value, problem)

    def _finished(self, value, problem):
        if problem:
            self._fail(problem)
        elif not self.closed:
            self._mark("picture")
            self.closed, ready = True, self.ready
            self.prepare = self.ready = self.failed = None  # what they hold is large
            ready(value)
        return GLib.SOURCE_REMOVE

    def _fail(self, text):
        if self.share is not None:
            self.share.close()
        if not self.closed:
            self.closed = True
            self.failed("unavailable", text)


def try_out(token: Token) -> int:
    """`screenshutter silent-check`: takes the picture a few times, throws it away, and prints how long it took."""
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    from .monitors import Monitors
    Gtk.init()
    layout, loop, fine = Monitors(lambda: None).layout, GLib.MainLoop(), []
    print(f"{len(layout.monitors)} monitors. No picture is kept. GNOME shows its orange sharing sign for a moment.")

    def again(number):
        def ready(_nothing):
            sizes = [f"{taken.sizes[m.connector][0]} × {taken.sizes[m.connector][1]}"
                     + ("" if taken.sizes[m.connector] == m.pixels else " instead of {} × {}".format(*m.pixels))
                     for m in layout.monitors]
            fine.append(all(taken.sizes[m.connector] == m.pixels for m in layout.monitors))
            print(f"{number}: " + ", ".join(f"{name} {after * 1000:.0f} ms" for name, after in taken.marks)
                  + "; " + ", ".join(sizes), flush=True)
            GLib.timeout_add(700, following)

        def failed(_kind, text):
            fine.append(False)
            print(f"{number}: no picture. {text}", flush=True)
            GLib.timeout_add(700, following)

        def following():
            loop.quit() if number == 5 else again(number + 1)
            return GLib.SOURCE_REMOVE
        taken = StreamCapture(layout, token, False, lambda _picture: None, ready, failed)
    again(1)
    loop.run()
    print("It works here." if all(fine) else "It does not work every time here. ScreenShutter then takes the usual way by itself.")
    return 0 if all(fine) else 1
