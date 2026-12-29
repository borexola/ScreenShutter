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
        self.newest = 0

    def put(self, image, done=lambda ok: None):
        self.newest += 1
        mine = self.newest

        def work():  # a picture of several monitors takes a moment to pack
            try:
                found = forms(image)
            except (OSError, ValueError, MemoryError):
                found = None
            GLib.idle_add(finish, found)

        def finish(found):
            if mine == self.newest:  # or something newer was copied meanwhile
                done(found is not None and put(found, api.listener().window))
            else:
                done(True)
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def text(self, text: str, done=lambda ok: None):
        self.newest += 1
        done(put(text_forms(text), api.listener().window))

    def file(self, path, done=lambda ok: None):
        self.newest += 1
        done(put(file_forms(path), api.listener().window))
