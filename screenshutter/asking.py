"""A small window that says what GNOME is about to ask, before it asks."""
from __future__ import annotations

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID
from .ties import Ties

STORE = "org.freedesktop.impl.portal.PermissionStore"


def screenshots_permission() -> str:
    """"yes", "no", or "" when nobody was asked yet. Only reads; the answer is changed in GNOME's own settings."""
    try:
        permissions, _ = Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            STORE, "/" + STORE.replace(".", "/"), STORE, "Lookup", GLib.Variant("(ss)", ("screenshot", "screenshot")),
            None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
    except GLib.Error:
        return ""
    return "".join(permissions.get(APP_ID, []))


class Explain(Adw.ApplicationWindow):
    """`go()` is called with this window still open and in front: GNOME answers only the program in use."""

    def __init__(self, application, icon, title, text, go, cancelled):
        super().__init__(application=application, title="ScreenShutter", default_width=480, resizable=False,
                         icon_name=APP_ID)
        self.go, self.cancelled, self.answered, self.ties = go, cancelled, False, Ties()
        from .settings import config_dir
        from .takeover import NEW_NAME, moved_here
        if moved_here(config_dir()):
            text += "\n\n" + NEW_NAME
        picture = Gtk.Image(icon_name=icon, pixel_size=34, halign=Gtk.Align.CENTER)
        picture.add_css_class("ss-badge")
        heading = Gtk.Label(label=title, wrap=True, justify=Gtk.Justification.CENTER)
        heading.add_css_class("title-2")
        body = Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER, use_markup=True)
        cancel, self.button = Gtk.Button(label="Cancel"), Gtk.Button(label="Continue")
        self.button.add_css_class("suggested-action")
        buttons = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=10)
        for button in (cancel, self.button):
            button.add_css_class("pill")
            buttons.append(button)
        self.ties(cancel, "clicked", lambda *_: self.close())
        self.ties(self.button, "clicked", self._continue)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=6, margin_bottom=30,
                      margin_start=36, margin_end=36)
        for item in (picture, heading, body, buttons):
            box.append(item)
        view = Adw.ToolbarView(content=box)
        header = Adw.HeaderBar(show_title=False)
        view.add_top_bar(header)
        self.set_content(view)
        self.set_default_widget(self.button)
        self.button.grab_focus()
        keys = Gtk.EventControllerKey()
        self.ties(keys, "key-pressed", lambda _c, value, *_: value == Gdk.KEY_Escape and (self.close() or True))
        self.add_controller(keys)
        self.ties(self, "close-request", self._closing)
        self.present()

    def _continue(self, *_):
        if not self.answered:
            self.answered = True
            self.button.set_sensitive(False)
            self.go()

    def _closing(self, *_):
        if not self.answered:
            self.answered = True
            self.cancelled()
        GLib.idle_add(self._let_go)
        return False

    def destroy(self):
        super().destroy()
        GLib.idle_add(self._let_go)

    def _let_go(self):
        self.ties.cut()
        return GLib.SOURCE_REMOVE
