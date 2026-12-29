"""Dragging a file into another program. GTK's own drag on Windows gives no file that Explorer, chats or mail take, so
Explorer's own is used: the file's shell data object, handed to SHDoDragDrop, which shows Explorer's picture of it."""
from __future__ import annotations

import ctypes
import uuid
from ctypes import wintypes as w
from pathlib import Path

from . import api

P = ctypes.c_void_p
ole32 = ctypes.WinDLL("ole32")
ole32.OleInitialize.argtypes = (P,)
api.shell32.SHCreateItemFromParsingName.argtypes = w.LPCWSTR, P, P, ctypes.POINTER(P)
api.shell32.SHCreateItemFromParsingName.restype = ctypes.c_long
api.shell32.SHDoDragDrop.argtypes = w.HWND, P, P, w.DWORD, ctypes.POINTER(w.DWORD)
api.shell32.SHDoDragDrop.restype = ctypes.c_long
api.user32.ReleaseCapture.restype = w.BOOL
ole32.OleInitialize(None)  # GTK has done it on this thread already; once more only counts up

SHELL_ITEM = uuid.UUID("43826d1e-e718-42ee-bc55-a1e261c37bfe").bytes_le
DATA_OBJECT = uuid.UUID("0000010e-0000-0000-c000-000000000046").bytes_le
FOR_DATA = uuid.UUID("b8c0bd9f-ed24-455c-83e6-d5390c4fe8c4").bytes_le  # BHID_DataObject
COPY, DROPPED = 1, 0x40100  # DROPEFFECT_COPY, DRAGDROP_S_DROP


def _method(thing: int, place: int, *types):
    """A function from the thing's table; `place` counts from 0, IUnknown's three first."""
    table = ctypes.cast(ctypes.c_void_p.from_address(thing).value, ctypes.POINTER(P))
    return ctypes.WINFUNCTYPE(ctypes.c_long, P, *types)(table[place])


def _release(thing: int):
    if thing:
        _method(thing, 2)(thing)


def drag(path: Path, window: int) -> bool:
    """Until the mouse button is let go. True when another program took the file."""
    item, data = P(), P()
    guid = ctypes.create_string_buffer(SHELL_ITEM, 16)
    if api.shell32.SHCreateItemFromParsingName(str(path), None, guid, ctypes.byref(item)) != 0:
        return False
    try:
        bind = _method(item.value, 3, P, P, P, ctypes.POINTER(P))  # IShellItem.BindToHandler
        if bind(item.value, None, ctypes.create_string_buffer(FOR_DATA, 16), ctypes.create_string_buffer(DATA_OBJECT, 16),
                ctypes.byref(data)) != 0:
            return False
        api.user32.ReleaseCapture()  # GTK holds the mouse since the press; Windows' drag needs it now
        effect = w.DWORD()
        return api.shell32.SHDoDragDrop(window, data, None, COPY, ctypes.byref(effect)) == DROPPED
    finally:
        _release(data.value)
        _release(item.value)
