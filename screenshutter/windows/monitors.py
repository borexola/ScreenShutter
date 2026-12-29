"""The monitors as Windows places them. Windows counts its desktop in real pixels, whatever the scale of each monitor,
so here one desktop unit is one pixel (scale 1). `view` is how many of them GTK uses for one of its own units on that
monitor, and `zoom` is what Windows' settings say."""
from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes as w
from dataclasses import replace

from gi.repository import Gdk, GLib

from ..geometry import Layout, Monitor, Rect
from . import api

SOCKETS = {0: "VGA", 4: "DVI", 5: "HDMI", 6: "LVDS", 8: "D-JPN", 9: "SDI", 10: "DP", 11: "eDP", 12: "UDI", 13: "UDI",
           15: "Miracast", 16: "Indirect", 17: "Virtual", 18: "DP-USB", 0x80000000: "Built-in"}


class MONITORINFOEX(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD), ("szDevice", w.WCHAR * 32)]


def sockets() -> dict:
    """{\\\\.\\DISPLAY1: (socket, maker, model)}: what is written on the monitor and where it is plugged in."""
    paths, modes = w.UINT(), w.UINT()
    api.user32.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(modes))  # 2: the ones in use
    path = ctypes.create_string_buffer(72 * max(1, paths.value))
    mode = ctypes.create_string_buffer(64 * max(1, modes.value))
    if api.user32.QueryDisplayConfig(2, ctypes.byref(paths), path, ctypes.byref(modes), mode, None):
        return {}  # a remote session, for instance
    found = {}
    for i in range(paths.value):
        source_adapter, source, _mode, _status, target_adapter, target = struct.unpack_from("<QIIIQI", path.raw, 72 * i)
        name = ctypes.create_string_buffer(struct.pack("<iIQI", 1, 84, source_adapter, source), 84)
        details = ctypes.create_string_buffer(struct.pack("<iIQI", 2, 420, target_adapter, target), 420)
        if api.user32.DisplayConfigGetDeviceInfo(name) or api.user32.DisplayConfigGetDeviceInfo(details):
            continue
        _flags, kind, maker, _product, number = struct.unpack_from("<IIHHI", details.raw, 20)
        maker = int.from_bytes(maker.to_bytes(2, "little"), "big")  # three letters of 5 bits each
        letters = "".join(chr(64 + (maker >> shift & 31)) for shift in (10, 5, 0)) if maker else ""
        model = details.raw[36:36 + 128].decode("utf-16-le").split("\0")[0]
        found[name.raw[20:84].decode("utf-16-le").split("\0")[0]] = (f"{SOCKETS.get(kind, 'Display')}-{number}", letters, model)
    return found


def handles() -> list:
    found = []
    api.user32.EnumDisplayMonitors(None, None, api.MONITORENUMPROC(lambda handle, *_: found.append(handle) or 1), 0)
    return found


def read() -> list[tuple[Monitor, int, int]]:
    """[(monitor, its handle, dots per inch)]"""
    known, found, used = sockets(), [], set()
    for handle in handles():
        info = MONITORINFOEX(cbSize=ctypes.sizeof(MONITORINFOEX))
        if not api.user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            continue
        across, down = w.UINT(96), w.UINT(96)
        api.shcore.GetDpiForMonitor(handle, 0, ctypes.byref(across), ctypes.byref(down))
        name = info.szDevice.removeprefix("\\\\.\\")
        socket, maker, model = known.get(info.szDevice, (name, "", ""))
        if socket in used:
            socket = f"{socket} ({name})"
        used.add(socket)
        area = info.rcMonitor
        rect = Rect(area.left, area.top, area.right - area.left, area.bottom - area.top)
        if rect.width > 0 and rect.height > 0:
            found.append((Monitor(socket, rect, 1.0, maker, model, bool(info.dwFlags & 1), float(max(1, across.value // 96)),
                                  across.value / 96), handle, across.value))
    return found


class Monitors:
    """Keeps the layout up to date and tells when a monitor was plugged in, removed, moved, turned or scaled."""

    def __init__(self, changed):
        self.changed, self._waiting = changed, 0
        self.layout: Layout | None = None
        self.handles: dict = {}
        self.items = Gdk.Display.get_default().get_monitors()
        self.items.connect("items-changed", lambda *_: self._later())
        for message in (api.WM_DISPLAYCHANGE, api.WM_DPICHANGED, api.WM_SETTINGCHANGE):
            api.listener().listen(message, lambda *_: self._later())
        self._read()

    def _later(self):
        if self._waiting:  # one change arrives as many small ones, and GTK needs a moment to follow
            GLib.source_remove(self._waiting)
        self._waiting = GLib.timeout_add(200, self._refresh)

    def _refresh(self):
        self._waiting = 0
        before = self.layout
        self._read()
        if self.layout != before:
            self.changed()
        return GLib.SOURCE_REMOVE

    def _read(self):
        found = read()
        if found:
            drawn = [(monitor, self.gdk(monitor)) for monitor, _handle, _dots in found]
            self.layout = Layout([replace(monitor, view=item.get_scale()) if item else monitor for monitor, item in drawn])
            self.handles = {monitor.connector: handle for monitor, handle, _dots in found}

    def gdk(self, monitor: Monitor):
        """GTK's own object for it. GTK gives no names here, but says where it is, in units of its own scale."""
        def is_it(item):
            area, scale = item.get_geometry(), item.get_scale()
            wanted = monitor.rect
            return max(abs(area.x * scale - wanted.x), abs(area.y * scale - wanted.y), abs(area.width * scale - wanted.width),
                       abs(area.height * scale - wanted.height)) <= 2 * scale
        return next((item for item in self.items if is_it(item)), None)

    def under_pointer(self) -> Monitor | None:
        place = w.POINT()
        api.user32.GetCursorPos(ctypes.byref(place))
        return self.layout.at(place.x, place.y)
