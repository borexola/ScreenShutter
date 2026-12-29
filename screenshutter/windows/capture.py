"""Takes the picture of the whole desktop.

One copy from the screen (GDI) gives all monitors at the same moment, in real pixels, however they are turned and scaled,
and nothing flashes. The other two ways Windows has take one monitor at a time: desktop duplication waits until something
moves there and hands out turned monitors unturned, and Windows.Graphics.Capture draws a yellow frame on older versions."""
from __future__ import annotations

import ctypes
import threading

from gi.repository import GLib
from PIL import Image

from . import api

COPY = 0x00CC0020


def grab() -> Image.Image:
    """The desktop, from the top left corner of all monitors together. Empty corners are black."""
    left, top, width, height = (api.user32.GetSystemMetrics(number) for number in (76, 77, 78, 79))
    screen = api.user32.GetDC(None)
    memory = api.gdi32.CreateCompatibleDC(screen)
    bits = ctypes.c_void_p()
    bitmap = api.gdi32.CreateDIBSection(screen, api.bitmap_head(width, height), 0, ctypes.byref(bits), None, 0)
    try:
        if not bitmap:
            raise OSError("There is too little memory for the picture.")
        before = api.gdi32.SelectObject(memory, bitmap)
        done = api.gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, COPY)
        why = api.problem()
        api.gdi32.SelectObject(memory, before)
        if not done:
            raise OSError(f"Windows does not give the screen away now. {why}")
        data = (ctypes.c_char * (width * height * 4)).from_address(bits.value)
        return Image.frombuffer("RGB", (width, height), data, "raw", "BGRX", 0, 1).convert("RGBA")
    finally:
        if bitmap:
            api.gdi32.DeleteObject(bitmap)
        api.gdi32.DeleteDC(memory)
        api.user32.ReleaseDC(None, screen)


class Capture:
    """One picture. `ready(value)` gets what `prepare(picture)` made of it in the background; `failed(kind, text)` is called
    instead when there is none. The same as on Linux, where the kind can also be "refused", "busy" or "cancelled".
    `waiting` is always empty: Windows leaves no copy of its own that the program would have to wait for."""
    waiting: set = set()

    def __init__(self, prepare, ready, failed):
        self.closed = False

        def work():
            try:
                value, error = prepare(grab()), None
            except Exception as problem:  # anything wrong with the picture is told, not lost in a thread
                value, error = None, problem
            GLib.idle_add(done, value, error, priority=GLib.PRIORITY_HIGH)

        def done(value, error):
            if self.closed:
                return GLib.SOURCE_REMOVE
            if error is None:
                ready(value)
            else:
                failed("error", str(error))
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def abandon(self):
        """Nobody wants the picture any more."""
        self.closed = True
