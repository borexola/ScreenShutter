"""Another program that copies: says "ready" once it has the focus, puts the text it is given on the clipboard at the
next key press (Wayland takes a copy only right after an input), says "copied", and stays a few seconds so that it can
be pasted. copyother.py <text>"""
import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

TEXT = sys.argv[1]


def main(app):
    window = Gtk.Window(application=app, title="Copy", default_width=200, default_height=100)
    keys = Gtk.EventControllerKey()

    def pressed(*_):
        window.get_clipboard().set_content(Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8",
                                                                             GLib.Bytes.new(TEXT.encode())))
        print("copied", flush=True)
        return True
    keys.connect("key-pressed", pressed)
    window.add_controller(keys)
    window.connect("notify::is-active", lambda *_: window.is_active() and print("ready", flush=True))
    window.present()


app = Gtk.Application(application_id="test.copy.Program")
app.connect("activate", main)
GLib.timeout_add_seconds(15, app.quit)
app.run(None)
