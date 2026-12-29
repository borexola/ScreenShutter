"""A message that is gone when it has been read. GNOME writes the usual messages of programs to a file on the disk, to
show them again after a restart; one that is marked as passing is never written anywhere. For what was read from the
screen."""
from __future__ import annotations

from gi.repository import Gio, GLib

from . import APP_ID, APP_NAME

NAME, OBJECT = "org.freedesktop.Notifications", "/org/freedesktop/Notifications"


class Passing:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.number = 0

    def show(self, title: str, text: str):
        def answered(bus, result):
            try:
                self.number = bus.call_finish(result).unpack()[0]
            except GLib.Error:
                pass  # no desktop that shows messages
        hints = {"transient": GLib.Variant("b", True), "desktop-entry": GLib.Variant("s", APP_ID)}
        self.bus.call(NAME, OBJECT, NAME, "Notify", GLib.Variant("(susssasa{sv}i)", (
            APP_NAME, self.number, APP_ID, title, GLib.markup_escape_text(text), [], hints, -1)),
            GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 3000, None, answered)

    def close(self):
        if self.number:
            self.bus.call(NAME, OBJECT, NAME, "CloseNotification", GLib.Variant("(u)", (self.number,)), None,
                          Gio.DBusCallFlags.NONE, 3000, None, None)
            self.number = 0
