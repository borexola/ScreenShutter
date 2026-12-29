"""The icon beside the clock, for as long as the program runs, and its menu.

It lives on a thread of its own with its own hidden window: Windows stops the thread that shows a menu until the menu is
closed, and a recording must not stand still for that. What is chosen is run on the main thread."""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes as w

from gi.repository import GLib
from PIL import Image, ImageDraw

from .. import APP_ID, APP_NAME
from . import api

ADD, CHANGE, REMOVE, VERSION = 0, 1, 2, 4
MESSAGE, REFRESH, END = api.WM_APP + 1, api.WM_APP + 2, api.WM_APP + 3
IDLE, RECORDING, PAUSED = "idle", "recording", "paused"


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT), ("uCallbackMessage", w.UINT),
                ("hIcon", w.HICON), ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD),
                ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", w.BOOL), ("xHotspot", w.DWORD), ("yHotspot", w.DWORD), ("hbmMask", w.HBITMAP), ("hbmColor", w.HBITMAP)]


def icon(image: Image.Image) -> int:
    width, height = image.size
    head = api.bitmap_head(width, height)
    bits = ctypes.c_void_p()
    colour = api.gdi32.CreateDIBSection(None, head, 0, ctypes.byref(bits), None, 0)
    data = image.convert("RGBA").tobytes("raw", "BGRA")
    ctypes.memmove(bits, data, len(data))
    mask = api.gdi32.CreateBitmap(width, height, 1, 1, None)
    made = api.user32.CreateIconIndirect(ctypes.byref(ICONINFO(True, 0, 0, mask, colour)))
    api.gdi32.DeleteObject(colour)
    api.gdi32.DeleteObject(mask)
    return made


def draw(size: int, state: str) -> Image.Image:
    """The program's own icon, drawn for exactly this size; while recording a red dot, or two bars when paused. All of them
    have their own ground, so they can be seen on a light and on a dark taskbar."""
    if state == IDLE:
        with Image.open(api.HOME / "bin/ScreenShutter.ico") as file:
            sizes = sorted(file.info["sizes"])
            file.size = next((s for s in sizes if s[0] >= size), sizes[-1])
            return file.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    big = size * 8
    image = Image.new("RGBA", (big, big))
    paint = ImageDraw.Draw(image)
    paint.ellipse((big * .06, big * .06, big * .94, big * .94), "#e5243b" if state == RECORDING else "#6b6780", "#ffffff",
                  int(big * .07))
    if state == PAUSED:
        for left in (.34, .55):
            paint.rounded_rectangle((big * left, big * .31, big * (left + .11), big * .69), big * .03, "#ffffff")
    return image.resize((size, size), Image.Resampling.LANCZOS)


class Tray:
    """The same for the program as the GNOME one (tray.py): `chosen(action)`, `opened(token)`, `menu_changed(is_open)`,
    `available_changed(bool)`, `show(entries, label, paused)`. `available`: whether Windows shows the icon. Without it a
    hidden window could not be found again."""

    def __init__(self, chosen, opened, menu_changed, available_changed):
        self.chosen, self.opened, self.menu_changed, self.available_changed = chosen, opened, menu_changed, available_changed
        self.state, self.tip, self.entries = IDLE, APP_NAME, ()
        self.available = self.menu_open = False
        self.token = ""  # Windows needs none
        self.icons: dict = {}
        self.window, self.trouble = None, None
        ready = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(ready,), daemon=True)
        self.thread.start()
        ready.wait(5)
        if not self.window:  # App._make_tray: then there is no tray
            raise ValueError(f"no tray icon: {self.trouble or 'Windows did not answer'}")

    # ----- for the program

    def show(self, entries, label: str = "", paused: bool = False):
        """`entries`: see menu.py. `label`: the time of a running recording, else empty."""
        self.entries = entries
        state = (PAUSED if paused else RECORDING) if label else IDLE
        tip = f"{'Paused' if paused else 'Recording'}  {label}" if label else APP_NAME
        if (state, tip) != (self.state, self.tip):
            self.state, self.tip = state, tip
            api.user32.PostMessageW(self.window, REFRESH, 0, 0)

    def close_menu(self) -> bool:
        """True when it was open: it needs a moment to be gone from the screen."""
        if not self.menu_open:
            return False
        api.user32.PostMessageW(self.window, api.WM_CANCELMODE, 0, 0)
        return True

    def close(self):
        """Takes the icon away. Windows would leave it there until the mouse is moved over it."""
        api.user32.PostMessageW(self.window, END, 0, 0)
        self.thread.join(3)

    def _set_available(self, yes):
        if yes != self.available:
            self.available = yes
            GLib.idle_add(lambda: self.available_changed(yes) and False)

    # ----- on its own thread

    def _run(self, ready):
        try:
            self._listen(ready)
        except (OSError, ValueError) as error:
            self.trouble, self.window = error, None
            ready.set()

    def _listen(self, ready):
        listener = api.Listener(APP_ID + ".Tray")
        self.window = listener.window
        self.data = NOTIFYICONDATA(cbSize=ctypes.sizeof(NOTIFYICONDATA), hWnd=self.window, uID=1, uFlags=1 | 2 | 4 | 0x80,
                                   uCallbackMessage=MESSAGE, uVersion=4)
        # Explorer says this when it has started again; the icons it had are gone then.
        listener.listen(api.user32.RegisterWindowMessageW("TaskbarCreated"), self._add)
        listener.listen(MESSAGE, self._used)
        listener.listen(REFRESH, self._refresh)
        for message in (api.WM_DISPLAYCHANGE, api.WM_DPICHANGED, api.WM_SETTINGCHANGE):
            listener.listen(message, lambda *_: self._refresh() and None)  # another scale needs another size
        listener.listen(END, lambda *_: api.user32.PostQuitMessage(0))
        self._add()
        ready.set()
        message = w.MSG()
        while api.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            api.user32.DispatchMessageW(ctypes.byref(message))
        api.shell32.Shell_NotifyIconW(REMOVE, ctypes.byref(self.data))
        self._set_available(False)
        api.user32.DestroyWindow(self.window)

    def _look(self):
        """The icon and text for now, in the size of small icons on the main monitor, where the clock is."""
        size = api.user32.GetSystemMetricsForDpi(49, api.main_dots())
        if (size, self.state) not in self.icons:
            self.icons[size, self.state] = icon(draw(max(16, size), self.state))
        self.data.hIcon = self.icons[size, self.state]
        self.data.szTip = self.tip[:127]

    def _add(self, *_):
        self._look()
        api.shell32.Shell_NotifyIconW(REMOVE, ctypes.byref(self.data))
        self._set_available(bool(api.shell32.Shell_NotifyIconW(ADD, ctypes.byref(self.data))))
        api.shell32.Shell_NotifyIconW(VERSION, ctypes.byref(self.data))

    def _refresh(self, *_):
        self._look()
        if not api.shell32.Shell_NotifyIconW(CHANGE, ctypes.byref(self.data)):
            self._add()  # at sign-in the taskbar can come later than the program

    def _used(self, place, event):
        kind = event & 0xFFFF
        if kind in (0x203, 0x401):  # a double click, or Enter
            api.user32.SetForegroundWindow(self.window)  # we have the click, so we may; the window follows
            GLib.idle_add(lambda: self.opened("") and False)
        elif kind == 0x7B and not self.menu_open:  # the right button, or the menu key
            self._menu(*(ctypes.c_short(place >> shift & 0xFFFF).value for shift in (0, 16)))
        return 0

    def _menu(self, x, y):
        actions = []

        def build(entries):
            menu = api.user32.CreatePopupMenu()
            for entry in entries:
                if entry.is_line:
                    api.user32.AppendMenuW(menu, 0x800, 0, None)
                elif entry.inside:
                    api.user32.AppendMenuW(menu, 0x10 | (0 if entry.enabled else 1), build(entry.inside), entry.text.replace("&", "&&"))
                else:
                    actions.append(entry.action)
                    api.user32.AppendMenuW(menu, 0 if entry.enabled else 1, len(actions), entry.text.replace("&", "&&"))
            return menu
        menu = build(self.entries)
        api.user32.SetForegroundWindow(self.window)  # or it would stay open after a click somewhere else
        self.menu_open = True
        GLib.idle_add(lambda: self.menu_changed(True) and False)
        chosen = api.user32.TrackPopupMenu(menu, 0x100 | 0x2 | 0x80, x, y, 0, self.window, None)  # says what was chosen
        self.menu_open = False
        GLib.idle_add(lambda: self.menu_changed(False) and False)
        api.user32.PostMessageW(self.window, 0, 0, 0)
        api.user32.DestroyMenu(menu)
        if chosen:
            GLib.idle_add(lambda: self.chosen(actions[chosen - 1]) and False)
