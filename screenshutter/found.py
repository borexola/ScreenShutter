"""The window that shows what a QR code says. Nothing is opened or copied until the owner clicks."""
from __future__ import annotations

import os

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import APP_ID, handover
from .system import WINDOWS
from .ties import Ties


class Found(Adw.ApplicationWindow):
    """`copy(text, done)` puts text on the clipboard."""

    def __init__(self, application, codes, copy, also: str = ""):
        super().__init__(application=application, title="QR code", default_width=520, resizable=False, icon_name=APP_ID)
        self.copy, self.ties = copy, Ties()
        self.ties(self, "close-request", self._closing)
        picture = Gtk.Image(icon_name="screenshutter-code-symbolic", pixel_size=30, halign=Gtk.Align.CENTER)
        picture.add_css_class("ss-badge")
        heading = Gtk.Label(label="A QR code" if len(codes) == 1 else f"{len(codes)} QR codes")
        heading.add_css_class("title-2")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=4, margin_bottom=28, margin_start=32,
                      margin_end=32)
        box.append(picture)
        box.append(heading)
        if also:
            box.append(Gtk.Label(label=also, wrap=True, justify=Gtk.Justification.CENTER, css_classes=["dim-label"]))
        first, cards = None, Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for code in codes[:6]:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.add_css_class("ss-code")
            text = Gtk.Label(label=code.shown, wrap=True, wrap_mode=2, selectable=True, focusable=False, xalign=0,
                             max_width_chars=52)
            text.add_css_class("ss-said")
            card.append(text)
            row = Gtk.Box(spacing=8)
            where = Gtk.Label(label=f"Leads to {code.site}" if code.address else
                              "This address is written in a way that hides where it leads, so it cannot be opened from here"
                              if code.doubtful else "Not a web address", xalign=0, hexpand=True,
                              wrap=True, wrap_mode=2, css_classes=["dim-label", "ss-small"])
            row.append(where)
            button = Gtk.Button(label="Copy", valign=Gtk.Align.CENTER)
            self.ties(button, "clicked", self._copy, code)
            row.append(button)
            first = first or button
            if code.address:
                button = Gtk.Button(label="Open in browser", valign=Gtk.Align.CENTER)
                self.ties(button, "clicked", self._open, code)
                row.append(button)
            card.append(row)
            cards.append(card)
        box.append(Gtk.ScrolledWindow(child=cards, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                      max_content_height=460))
        self.toasts = Adw.ToastOverlay(child=box)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.set_content(view)
        self.set_focus(first)
        keys = Gtk.EventControllerKey()
        self.ties(keys, "key-pressed", self._key)
        self.add_controller(keys)

    def _closing(self, *_):
        GLib.idle_add(lambda: (self.ties.cut(), GLib.SOURCE_REMOVE)[1])
        return False

    def _key(self, _controller, value, _code, state):
        if value == Gdk.KEY_Escape or state & Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_to_lower(value) == Gdk.KEY_w:
            self.close()
            return True
        return False

    def _say(self, text):
        self.toasts.dismiss_all()
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=2))

    def _copy(self, _button, code):
        self.copy(code.text, lambda ok: self._say("Copied" if ok else "It could not be copied"))

    def _open(self, _button, code):
        try:
            if WINDOWS:
                os.startfile(code.address)
            else:
                Gio.AppInfo.launch_default_for_uri(code.address, handover.launch())
        except (OSError, GLib.Error) as error:
            self._say(str(getattr(error, "message", None) or error))
