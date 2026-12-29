"""Asks GNOME for the picture of the monitors, moving (the ScreenCast portal). GNOME shows its own window for this,
in which the owner ticks what may be recorded; its answer can be remembered, and then it does not ask again."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from gi.repository import Gio, GLib

from .paths import small_text

BUS, OBJECT, SCREENCAST = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.ScreenCast"
# What it says for ever after its own helper crashed; that happens when a program is killed while it takes a screenshot.
OUT_OF_ORDER = "Unavailable "
MONITORS, HIDDEN, EMBEDDED, UNTIL_REVOKED = 1, 1, 2, 2


class Token:
    """What GNOME gave us to be recognised next time. Whoever has it could record without being asked, so only the
    owner's account can read the file."""

    def __init__(self, path: Path):
        self.path = path

    def read(self) -> str:
        try:
            return small_text(self.path, "ascii").strip()
        except (OSError, ValueError):
            return ""

    def write(self, value: str):
        if not value:
            self.forget()
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".new")
        temporary.unlink(missing_ok=True)
        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "w", encoding="ascii") as file:
            file.write(value + "\n")
        os.replace(temporary, self.path)

    def forget(self):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass  # GNOME takes each one only once anyway


class Share:
    """`ready(streams, fd)`: streams are (node, details). `failed(kind, text)`: "cancelled" or "error".
    `ended()`: GNOME ended it, for instance because the owner clicked its own sharing sign."""

    def __init__(self, token: Token, pointer: bool, ready, failed, ended):
        self.token, self.pointer = token, pointer
        self.ready, self.failed, self.ended = ready, failed, ended
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.session, self.closed, self.subscriptions = "", False, []
        self.asking = ""  # the question that GNOME has not answered yet
        self.exchanging = False  # GNOME has taken the remembered permission and not given us the next one yet
        self._request("CreateSession", "(a{sv})", [], self._created,
                      {"session_handle_token": GLib.Variant("s", "screenshutter_" + uuid.uuid4().hex)})

    def _request(self, method, signature, arguments, answered, options=None):
        name = "screenshutter_" + uuid.uuid4().hex
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{OBJECT}/request/{sender}/{name}"

        def response(_bus, _sender, _path, _interface, _signal, parameters):
            self.bus.signal_unsubscribe(subscription)
            self.asking = ""
            code, values = parameters.unpack()
            if self.closed and not self.exchanging:
                return
            if code:
                self.exchanging = False
                self._fail("cancelled" if code == 1 else "error", "GNOME did not share the screen.")
            else:
                answered(values)
        subscription = self.bus.signal_subscribe(BUS, "org.freedesktop.portal.Request", "Response", path, None,
                                                 Gio.DBusSignalFlags.NONE, response)
        self.asking = path
        options = {**(options or {}), "handle_token": GLib.Variant("s", name)}
        self.bus.call(BUS, OBJECT, SCREENCAST, method, GLib.Variant(signature, (*arguments, options)), None,
                      Gio.DBusCallFlags.NONE, 30000, None, self._called)

    def _called(self, bus, result):
        try:
            bus.call_finish(result)
        except GLib.Error as error:
            Gio.DBusError.strip_remote_error(error)
            text = error.message
            if text.startswith(OUT_OF_ORDER):
                text = "GNOME's part for sharing the screen has crashed. It works again after you sign out and in."
            self._fail("error", text)

    def _created(self, values):
        self.session = values["session_handle"]
        self.subscriptions.append(self.bus.signal_subscribe(
            BUS, "org.freedesktop.portal.Session", "Closed", self.session, None, Gio.DBusSignalFlags.NONE,
            lambda *_: self._ended()))
        options = {"types": GLib.Variant("u", MONITORS), "multiple": GLib.Variant("b", True),
                   "cursor_mode": GLib.Variant("u", EMBEDDED if self.pointer else HIDDEN),
                   "persist_mode": GLib.Variant("u", UNTIL_REVOKED)}
        if self.token.read():
            options["restore_token"] = GLib.Variant("s", self.token.read())
            self.exchanging = True
        self._request("SelectSources", "(oa{sv})", [self.session], self._selected, options)

    def _selected(self, _values):
        self._request("Start", "(osa{sv})", [self.session, ""], self._started)

    def _started(self, values):
        try:
            self.token.write(values.get("restore_token", ""))  # each one works once; this is the one for next time
        except (OSError, ValueError):
            pass  # a full disk, for example: then GNOME asks again next time, but this time goes on
        self.exchanging = False
        if self.closed:
            self._end()
            return
        self.streams = values.get("streams", [])
        self.bus.call_with_unix_fd_list(BUS, OBJECT, SCREENCAST, "OpenPipeWireRemote",
                                        GLib.Variant("(oa{sv})", (self.session, {})), GLib.VariantType("(h)"),
                                        Gio.DBusCallFlags.NONE, 10000, None, None, self._opened)

    def _opened(self, bus, result):
        try:
            answer, files = bus.call_with_unix_fd_list_finish(result)
        except GLib.Error as error:
            self._fail("error", error.message)
            return
        if not self.closed:
            self.ready(self.streams, files.get(answer.unpack()[0]))

    def _fail(self, kind, text):
        self.exchanging = False
        if self.closed:
            self._end()
        else:
            self.close()
            self.failed(kind, text)

    def _ended(self):
        if not self.closed:
            self.close()
            self.ended()

    def close(self):
        """Also takes GNOME's sharing sign away. In the middle of the exchange of permissions that has to wait for its
        end, or the permission would be gone and GNOME would ask again next time."""
        if self.closed:
            return
        self.closed = True
        if self.exchanging:
            GLib.timeout_add_seconds(5, lambda: (self._end(), GLib.SOURCE_REMOVE)[1])
        else:
            self._end()

    def cancel(self):
        """At once, also in the middle: a question of GNOME that is on the screen goes away. A remembered permission is
        used up by that."""
        self.closed = True
        if self.asking:
            self.bus.call(BUS, self.asking, "org.freedesktop.portal.Request", "Close", None, None,
                          Gio.DBusCallFlags.NONE, 5000, None, None)
        self._end()

    def _end(self):
        for subscription in self.subscriptions:
            self.bus.signal_unsubscribe(subscription)
        self.subscriptions = []
        self.exchanging = False
        if self.session:
            self.bus.call(BUS, self.session, "org.freedesktop.portal.Session", "Close", None, None,
                          Gio.DBusCallFlags.NONE, 5000, None, None)
            self.session = ""
