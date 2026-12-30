"""Puts a picture on the clipboard in the forms Windows programs ask for: PNG (Office, browsers, everything that knows
transparency) and the classic bitmap (Paint and the rest). Windows makes its other old forms from that one."""
from __future__ import annotations

import ctypes
import struct
import threading
import time

from gi.repository import GLib
from PIL import Image

from .. import pixels
from . import api

BITMAP, TEXT, FILES = 8, 13, 15  # CF_DIB, CF_UNICODETEXT, CF_HDROP
COPY = 1  # DROPEFFECT_COPY: Explorer copies a pasted file instead of moving it


def bitmap(image: Image.Image) -> bytes:
    """Without transparency; empty places become white, as in a JPEG."""
    if image.mode == "RGBA" and image.getextrema()[3][0] < 255:
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        image = flat
    image = image.convert("RGB")
    rows = image.tobytes("raw", "BGR", (image.width * 3 + 3) // 4 * 4, -1)  # from the bottom to the top
    return struct.pack("<IiiHHIIiiII", 40, *image.size, 1, 24, 0, len(rows), 0, 0, 0, 0) + rows


def forms(image: Image.Image) -> list[tuple[int, bytes]]:
    """Not also a bitmap with transparency (CF_DIBV5): Windows would make the oldest form out of that one, and Paint and
    others would show the empty corners black."""
    return [(api.user32.RegisterClipboardFormatW("PNG"), pixels.png(image.convert("RGBA"))), (BITMAP, bitmap(image))]


def from_texture(texture) -> Image.Image:
    from gi.repository import Gdk
    downloader = Gdk.TextureDownloader.new(texture)
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = downloader.download_bytes()
    return Image.frombuffer("RGBA", (texture.get_width(), texture.get_height()), data.get_data(), "raw", "RGBA", stride, 1)


def text_forms(text: str) -> list[tuple[int, bytes]]:
    return [(TEXT, (text + "\0").encode("utf-16-le"))]


def file_forms(path) -> list[tuple[int, bytes]]:
    """DROPFILES with one wide name, what Explorer, chats and mail programs paste as a file."""
    names = (str(path) + "\0\0").encode("utf-16-le")
    return [(FILES, struct.pack("<IiiII", 20, 0, 0, 0, 1) + names),
            (api.user32.RegisterClipboardFormatW("Preferred DropEffect"), struct.pack("<I", COPY))]


def _give(kind: int, data: bytes) -> bool:
    memory = api.kernel32.GlobalAlloc(2, len(data))
    if not memory:
        return False
    ctypes.memmove(api.kernel32.GlobalLock(memory), data, len(data))
    api.kernel32.GlobalUnlock(memory)
    if api.user32.SetClipboardData(kind, memory):
        return True  # it belongs to Windows now
    api.kernel32.GlobalFree(memory)
    return False


def put(found, window) -> bool:
    for _ in range(20):  # another program may be looking at it at this very moment
        if api.user32.OpenClipboard(window):
            break
        time.sleep(0.02)
    else:
        return False
    try:
        api.user32.EmptyClipboard()
        return all([_give(kind, data) for kind, data in found])
    finally:
        api.user32.CloseClipboard()


class Clipboard:
    def __init__(self, _app):
        self.newest = 0  # each copy gets the next number; only the newest one may land
        self.sequence = None  # Windows' count of clipboard changes right after our last copy

    def reserve(self) -> int:
        """A number for a copy that comes later (Mark up waits for the focus): anything after it is newer."""
        self.newest += 1
        return self.newest

    def _put(self, found) -> bool:
        ok = put(found, api.listener().window)
        self.sequence = api.user32.GetClipboardSequenceNumber() if ok else None
        return ok

    def put(self, image, done=lambda ok: None, texture=None, ticket=None):
        """`texture` is for Linux; here the forms are packed from `image`."""
        mine = self.reserve() if ticket is None else ticket
        if mine != self.newest:
            done(False)  # something newer was copied meanwhile
            return

        def work():  # a picture of several monitors takes a moment to pack
            try:
                found = forms(image)
            except (OSError, ValueError, MemoryError):
                found = None
            GLib.idle_add(finish, found)

        def finish(found):
            if mine == self.newest:  # or something newer was copied meanwhile
                done(found is not None and self._put(found))
            else:
                done(False)
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def put_texture(self, texture, done=lambda ok: None):
        """What Mark up, the viewer and the main window copy: a texture, as on Linux."""
        try:
            image = from_texture(texture)
        except (GLib.Error, ValueError, MemoryError):
            done(False)
            return
        self.put(image, done)

    def text(self, text: str, done=lambda ok: None):
        self.newest += 1
        done(self._put(text_forms(text)))

    def file(self, path, done=lambda ok: None):
        self.newest += 1
        done(self._put(file_forms(path)))

    def take_back(self, ticket) -> bool:
        """Emptied again, only while it is still that copy of ours: Windows counts every change of the clipboard."""
        if ticket != self.newest or self.sequence is None or api.user32.GetClipboardSequenceNumber() != self.sequence:
            return False
        window = api.listener().window
        if not api.user32.OpenClipboard(window):
            return False
        try:
            api.user32.EmptyClipboard()
        finally:
            api.user32.CloseClipboard()
        self.sequence = None
        return True
