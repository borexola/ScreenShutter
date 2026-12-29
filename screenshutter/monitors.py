"""Reads the connected monitors from the desktop."""
from __future__ import annotations

from gi.repository import Gdk, Gio, GLib

from .geometry import Layout, Monitor, Rect


def from_gnome() -> dict:
    """What GNOME says about its monitors: {connector: (scale, is the main one)}. Empty on other desktops."""
    try:
        state = Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig",
            "GetCurrentState", None, None, Gio.DBusCallFlags.NO_AUTO_START, 1000, None).unpack()
    except GLib.Error:
        return {}
    return {names[0]: (scale, primary) for _x, _y, scale, _turned, primary, monitors, _ in state[2] for names in monitors}


def scale_from_gtk(reported: float, width: float, height: float) -> float:
    """GTK (seen in 4.22) divides the wrong sides for a monitor that is turned on its side: 1.78 instead of 1 for
    2560 x 1440. Used only when GNOME cannot be asked."""
    return reported * width / height if height > width else reported


class Monitors:
    """Keeps the layout up to date and tells when a monitor was plugged in, removed, moved, turned or scaled."""

    def __init__(self, changed):
        self.changed = changed
        self.items = Gdk.Display.get_default().get_monitors()
        self.items.connect("items-changed", lambda *_: self._later())
        self._watched: list = []
        self._waiting = 0
        self.layout: Layout | None = None
        self._read()

    def _later(self):
        if not self._waiting:  # one change arrives as many small ones
            self._waiting = GLib.timeout_add(150, self._refresh)

    def _refresh(self):
        self._waiting = 0
        before = self.layout
        self._read()
        if self.layout is not None and self.layout != before:
            self.changed()
        return GLib.SOURCE_REMOVE

    def _read(self):
        for monitor, handler in self._watched:
            monitor.disconnect(handler)
        self._watched = [(monitor, monitor.connect("notify", lambda *_: self._later())) for monitor in self.items]
        known = from_gnome()
        found = []
        for monitor in self.items:
            area = monitor.get_geometry()
            if monitor.is_valid() and area.width > 0 and area.height > 0:
                connector = monitor.get_connector() or f"monitor-{len(found) + 1}"
                scale, primary = known.get(connector) or (
                    scale_from_gtk(monitor.get_scale(), area.width, area.height), False)
                found.append(Monitor(connector, Rect(area.x, area.y, area.width, area.height), scale,
                                     monitor.get_manufacturer() or "", monitor.get_model() or "", primary))
        if found:
            self.layout = Layout(found)

    def gdk(self, monitor: Monitor):
        return next((item for item in self.items if (item.get_connector() or "") == monitor.connector), None)
