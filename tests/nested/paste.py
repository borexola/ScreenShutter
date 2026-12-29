"""Another program that pastes: writes what is on the clipboard to standard output. paste.py [picture | text | files]"""
import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Gdk

WHAT = sys.argv[1] if len(sys.argv) > 1 else "picture"


def main(app):
    window = Gtk.Window(application=app, title="Paste", default_width=200, default_height=100)

    def got(clipboard, result):
        try:
            if WHAT == "text":
                data = clipboard.read_text_finish(result).encode()
            elif WHAT == "files":
                data = "\n".join(file.get_path() for file in clipboard.read_value_finish(result).get_files()).encode()
            else:
                data = clipboard.read_texture_finish(result).save_to_png_bytes().get_data()
            sys.stdout.buffer.write(data)
        except GLib.Error as error:
            print(error.message, clipboard.get_formats().to_string(), file=sys.stderr)
        app.quit()

    def paste():
        clipboard = window.get_clipboard()
        if WHAT == "text":
            clipboard.read_text_async(None, got)
        elif WHAT == "files":
            clipboard.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None, got)
        else:
            clipboard.read_texture_async(None, got)
        return GLib.SOURCE_REMOVE

    def active(*_):
        if window.is_active():
            GLib.timeout_add(200, paste)
    window.connect("notify::is-active", active)
    window.present()


app = Gtk.Application(application_id="test.paste.Program")
app.connect("activate", main)
GLib.timeout_add_seconds(10, app.quit)
app.run(None)
