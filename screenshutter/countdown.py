"""The large number before a recording."""
from __future__ import annotations

import cairo
from gi.repository import GLib, Gtk

from .system import WINDOWS


class Countdown:
    """On the monitor in use. Clicks go through to the programs below. It is a small window, which GNOME places, because
    behind a see-through window of the size of a monitor GNOME paints black. Whoever opens it closes it before anything
    is taken."""

    def __init__(self, app, seconds, done):
        self.left, self.done = seconds, done
        self.number = Gtk.Label(label=str(seconds))
        self.number.add_css_class("ss-count")
        self.window = Gtk.Window(application=app, title="ScreenShutter", decorated=False, resizable=False, child=self.number)
        self.window.add_css_class("ss-hidden")
        if WINDOWS:
            from .windows.windows import untouchable
            self.window.connect("map", lambda window: untouchable(window, app.monitors.under_pointer()))
        else:
            self.window.connect("map", lambda window: window.get_surface().set_input_region(cairo.Region()))
        self.window.present()
        self.timer = GLib.timeout_add(1000, self._second)

    def _second(self):
        self.left -= 1
        if self.left > 0:
            self.number.set_label(str(self.left))
            return GLib.SOURCE_CONTINUE
        self.timer = 0
        self.close()
        self.done()
        return GLib.SOURCE_REMOVE

    def close(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.window is not None:
            self.window.destroy()
            self.window = None
