"""What GTK leaves open about its windows on Windows."""
from __future__ import annotations

import ctypes

import gi

gi.require_version("GdkWin32", "4.0")
from gi.repository import GdkWin32, Gtk  # noqa: F401  GdkWin32 is what gives a surface its handle

from . import api

TOPMOST, NO_SIZE, NO_MOVE, NO_ACTIVATE, FRAME_CHANGED = -1, 1, 2, 0x10, 0x20
STYLE_EXTRA, LAYERED, CLICK_THROUGH, NO_FOCUS, NO_BUTTON = -20, 0x80000, 0x20, 0x08000000, 0x80


def handle(window: Gtk.Window) -> int:
    surface = window.get_surface()
    return surface.get_handle() if surface is not None else 0


def _set(hwnd, attribute, value):
    api.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(ctypes.c_int(value)), 4)


def cover(window: Gtk.Window, monitors, monitor):
    """Shows a window over all of a monitor, the taskbar too, at once and without Windows' fade."""
    window.realize()
    hwnd = handle(window)
    _set(hwnd, 3, 1)  # no animation
    _set(hwnd, 33, 1)  # no round corners
    target = monitors.gdk(monitor)
    if target is not None:
        window.fullscreen_on_monitor(target)
    area = monitor.rect

    def place(*_):
        # On top of the taskbar of a monitor that is not in use, which a full-screen window alone is not.
        api.user32.SetWindowPos(hwnd, TOPMOST, int(area.x), int(area.y), int(area.width), int(area.height), NO_ACTIVATE)
    window.connect("map", place)


def hide_at_once(window: Gtk.Window):
    """For a shot: Windows' fade would still show it in the picture."""
    hwnd = handle(window)
    if hwnd:
        _set(hwnd, 3, 1)  # no animation
    window.set_visible(False)


def to_front(window: Gtk.Window):
    """Windows lets only the program that got the last key or click come to the front. After a timer that is another one,
    so an empty movement of the mouse is sent first, which counts."""
    hwnd = handle(window)
    if hwnd and api.user32.GetForegroundWindow() != hwnd and not api.user32.SetForegroundWindow(hwnd):
        nothing = ctypes.create_string_buffer(40)  # an INPUT for the mouse, all zero
        api.user32.SendInput(1, nothing, 40)
        api.user32.SetForegroundWindow(hwnd)


def untouchable(window: Gtk.Window, monitor=None):
    """Clicks go through to what is below, it takes no focus, and it stays in front. In the middle of `monitor`."""
    hwnd = handle(window)
    style = api.user32.GetWindowLongPtrW(hwnd, STYLE_EXTRA)
    api.user32.SetWindowLongPtrW(hwnd, STYLE_EXTRA, style | LAYERED | CLICK_THROUGH | NO_FOCUS | NO_BUTTON)
    x = y = 0
    if monitor is not None:
        size = api.w.RECT()
        api.user32.GetWindowRect(hwnd, ctypes.byref(size))
        x = int(monitor.rect.x + (monitor.rect.width - size.right + size.left) / 2)
        y = int(monitor.rect.y + (monitor.rect.height - size.bottom + size.top) / 2)
    api.user32.SetWindowPos(hwnd, TOPMOST, x, y, 0, 0, NO_SIZE | NO_ACTIVATE | (0 if monitor is not None else NO_MOVE))


def keep_inside(window: Gtk.Window, monitors):
    """Not taller than the room above the taskbar, before it is shown for the first time."""
    room = api.w.RECT()
    if api.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(room), 0):  # of the main monitor, in pixels
        view = next((monitor.view for monitor in monitors.layout.monitors if monitor.primary), 1)
        width, height = window.get_default_size()
        window.set_default_size(min(width, int((room.right - room.left) / view) - 40),
                                min(height, int((room.bottom - room.top) / view) - 40))


def text_size(settings: Gtk.Settings, dots: float):
    """GTK draws only in whole steps here (100 %, 200 %). In between, the text is made larger, as GNOME does it for
    "Large text", and everything around the text grows with it. `dots`: what Windows wants, 1.5 for 150 %."""
    settings.set_property("gtk-xft-dpi", round(96 * 1024 * dots / max(1, int(dots))))
