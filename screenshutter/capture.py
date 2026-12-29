"""Takes the picture of the whole desktop through the desktop portal, the way GNOME offers it to programs."""
from __future__ import annotations

import math
import os
import re
import stat
import threading
import time
import uuid
from pathlib import Path

from gi.repository import Gio, GLib

from . import pixels
from . import settings as options
from .asking import screenshots_permission

BUS, OBJECT = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
PATIENCE = 2.5  # seconds; the picture is normally there after half a second
PNG_END = bytes.fromhex("0000000049454e44ae426082")
MOST = 4 * pixels.MOST_PIXELS  # GNOME's own picture is never refused: monitors with different scales make it larger


def _folder() -> Path:
    pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    return Path(pictures) if pictures and os.path.isdir(pictures) else Path.home()


def _expected_file() -> Path:
    """GNOME writes the picture to the Pictures folder under the first free name of this pattern."""
    folder = _folder()
    path, number = folder / "Screenshot.png", 0
    while path.exists():
        number += 1
        path = folder / f"Screenshot-{number}.png"
    return path


def _is_complete(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            if handle.seek(0, os.SEEK_END) < 64:
                return False
            handle.seek(-len(PNG_END), os.SEEK_END)
            return handle.read() == PNG_END
    except OSError:
        return False


def note() -> Path:
    """While GNOME takes a picture, this says where it will be: it shows everything, and it must not stay there when the
    program is stopped in the middle."""
    return options.state_dir() / "capture.json"


def _write(data):
    try:
        options.write_json(note(), data)
    except OSError:
        pass


def _identity(path) -> list:
    details = os.lstat(path)
    return [details.st_ino, details.st_size, details.st_mtime_ns] if stat.S_ISREG(details.st_mode) else []


def left_behind() -> Path | None:
    """After a crash: removes GNOME's picture when it was certainly the one for us, which only GNOME's answer tells.
    Returns one that probably was: it could be somebody else's from that very second, so its owner has to look."""
    data = options.read_json(note())
    note().unlink(missing_ok=True)
    try:
        path, asked = Path(options.clean(data["path"])), float(data["asked"])
        if path.parent != _folder() or not re.fullmatch(r"Screenshot(-\d+)?\.png", path.name):
            return None
        found = _identity(path)
        if found and found == data.get("answered"):
            path.unlink()
        elif found and asked - 0.1 <= found[2] / 1e9 <= asked + 15:
            return path
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


class Capture:
    """One picture. `ready(value)` gets what `prepare(picture)` made of it in the background; `failed(kind, text)`
    is called instead when there is none. kind: "refused" (no permission), "busy", "cancelled" or "error".

    GNOME answers only after its white flash has faded, half a second later, although the picture is finished long
    before. The file it is writing for this request is therefore picked up as soon as it is complete, and the answer
    is used to check that it really was ours, and to remove GNOME's extra copy from the Pictures folder.
    `waiting`: all that GNOME has not answered yet. Until then the program must not end, or that copy would stay.
    """
    waiting: set = set()

    def __init__(self, prepare, ready, failed):
        self.prepare, self.ready, self.failed = prepare, ready, failed
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.expected = _expected_file()
        self.patience = time.monotonic() + PATIENCE
        self.loading: Path | None = None
        self.answered = self.closed = False
        self.asked = time.time()
        _write({"path": str(self.expected), "asked": self.asked})
        Capture.waiting.add(self)
        token = "screenshutter_" + uuid.uuid4().hex
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        self.request = f"{OBJECT}/request/{sender}/{token}"
        self.subscription = self.bus.signal_subscribe(
            BUS, "org.freedesktop.portal.Request", "Response", self.request, None, Gio.DBusSignalFlags.NONE,
            self._response)
        options = {"handle_token": GLib.Variant("s", token), "interactive": GLib.Variant("b", False)}
        self.bus.call(BUS, OBJECT, "org.freedesktop.portal.Screenshot", "Screenshot",
                      GLib.Variant("(sa{sv})", ("", options)), GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE,
                      30000, None, self._called)
        self.watch = GLib.timeout_add(8, self._look)

    def _called(self, bus, result):
        try:
            bus.call_finish(result)
        except GLib.Error as error:
            Gio.DBusError.strip_remote_error(error)
            self._done_waiting()
            self._fail("error", error.message)

    def _look(self):
        if _is_complete(self.expected):
            self.watch = 0
            self._load(self.expected)
            return GLib.SOURCE_REMOVE
        if time.monotonic() > self.patience:
            # GNOME never answers when it is busy with a picture for somebody else. While it still has to ask the
            # owner, there is no hurry.
            self.patience = math.inf
            if not self.expected.exists() and screenshots_permission() == "yes":
                self.watch = 0
                self._done_waiting()
                self._fail("busy", "GNOME is busy with another picture. Please try again.")
                return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _stop_looking(self):
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0

    def _response(self, _bus, _sender, _path, _interface, _signal, parameters):
        code, values = parameters.unpack()
        self.answered = True
        self._stop_looking()
        self.bus.signal_unsubscribe(self.subscription)
        uri = values.get("uri", "")
        if code != 0 or not uri:
            self._done_waiting()
            self._fail("cancelled" if code == 1 else "refused", "")
            return
        path = Path(GLib.filename_from_uri(uri)[0])
        if self.closed or self.loading == path:
            self._remove(path)
        else:  # not picked up early, or the early one belonged to another program
            self._load(path)

    def _load(self, path: Path):
        self.loading = path
        data = None
        try:
            data = pixels.read(path)  # now, so the file can be removed as soon as GNOME is done with it
        except (OSError, ValueError) as error:
            if self.answered:
                self._remove(path)
            self._fail("error", str(error))
            return
        if self.answered:
            self._remove(path)

        def work():
            try:
                outcome = self.prepare(pixels.load_bytes(data, MOST)), None
            except Exception as error:  # anything wrong with the picture is told, not lost in a thread
                outcome = None, error
            GLib.idle_add(self._loaded, path, *outcome)
        threading.Thread(target=work, daemon=True).start()

    def _remove(self, path: Path):
        try:
            _write({"path": str(path), "asked": self.asked, "answered": _identity(path)})
            path.unlink(missing_ok=True)
        except OSError:
            pass  # it is gone already
        self._done_waiting()

    def _done_waiting(self):
        if self in Capture.waiting:
            Capture.waiting.discard(self)
            if not Capture.waiting:
                try:
                    note().unlink(missing_ok=True)
                except OSError:
                    pass

    def abandon(self):
        """Nobody wants the picture any more. It is still removed when GNOME's answer comes."""
        self.closed = True
        self._stop_looking()
        self.prepare = self.ready = self.failed = None  # what they hold is large

    def _loaded(self, path, value, error):
        if self.closed or path != self.loading:
            return GLib.SOURCE_REMOVE
        if error is not None:
            self._fail("error", str(error))
        else:
            ready = self.ready
            if self.answered:
                self.prepare = self.ready = self.failed = None  # what they hold is large
            ready(value)
        return GLib.SOURCE_REMOVE

    def _fail(self, kind, text):
        if not self.closed:
            failed = self.failed
            self.abandon()
            failed(kind, text)
