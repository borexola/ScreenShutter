"""Windows' own functions, and one window that nobody sees, for the messages Windows sends to a program."""
from __future__ import annotations

import ctypes
import os
import struct
import sys
import traceback
from ctypes import wintypes as w
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shcore = ctypes.WinDLL("shcore")
dwmapi = ctypes.WinDLL("dwmapi")

HOME = Path(os.path.abspath(__file__)).parents[3]  # where the program is installed
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)


def _declare(library, result, name, *arguments):
    function = getattr(library, name)
    function.restype, function.argtypes = result, arguments


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
                ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]


P = ctypes.c_void_p
for line in (
        (user32, w.ATOM, "RegisterClassW", ctypes.POINTER(WNDCLASS)),
        (user32, w.HWND, "CreateWindowExW", w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU,
         w.HINSTANCE, P),
        (user32, LRESULT, "DefWindowProcW", w.HWND, w.UINT, w.WPARAM, w.LPARAM),
        (user32, w.BOOL, "DestroyWindow", w.HWND),
        (user32, w.HWND, "FindWindowW", w.LPCWSTR, w.LPCWSTR),
        (user32, LRESULT, "SendMessageTimeoutW", w.HWND, w.UINT, w.WPARAM, P, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t)),
        (user32, w.BOOL, "GetMessageW", ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT),
        (user32, LRESULT, "DispatchMessageW", ctypes.POINTER(w.MSG)),
        (user32, None, "PostQuitMessage", ctypes.c_int),
        (user32, ctypes.c_int, "GetSystemMetricsForDpi", ctypes.c_int, w.UINT),
        (user32, w.HMONITOR, "MonitorFromPoint", w.POINT, w.DWORD),
        (user32, w.BOOL, "PostMessageW", w.HWND, w.UINT, w.WPARAM, w.LPARAM),
        (user32, w.UINT, "RegisterWindowMessageW", w.LPCWSTR),
        (user32, w.BOOL, "AllowSetForegroundWindow", w.DWORD),
        (user32, w.DWORD, "GetWindowThreadProcessId", w.HWND, ctypes.POINTER(w.DWORD)),
        (user32, w.BOOL, "SetForegroundWindow", w.HWND),
        (user32, w.BOOL, "IsIconic", w.HWND),
        (user32, w.HWND, "GetForegroundWindow"),
        (user32, w.BOOL, "SetWindowPos", w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT),
        (user32, ctypes.c_ssize_t, "GetWindowLongPtrW", w.HWND, ctypes.c_int),
        (user32, ctypes.c_ssize_t, "SetWindowLongPtrW", w.HWND, ctypes.c_int, ctypes.c_ssize_t),
        (user32, w.BOOL, "GetWindowRect", w.HWND, ctypes.POINTER(w.RECT)),
        (user32, w.BOOL, "GetCursorPos", ctypes.POINTER(w.POINT)),
        (user32, w.UINT, "SendInput", w.UINT, P, ctypes.c_int),
        (user32, w.BOOL, "PeekMessageW", ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT),
        (user32, w.HDC, "GetDC", w.HWND),
        (user32, ctypes.c_int, "ReleaseDC", w.HWND, w.HDC),
        (user32, w.BOOL, "EnumDisplayMonitors", w.HDC, P, MONITORENUMPROC, w.LPARAM),
        (user32, w.BOOL, "GetMonitorInfoW", w.HMONITOR, P),
        (user32, w.LONG, "GetDisplayConfigBufferSizes", w.UINT, ctypes.POINTER(w.UINT), ctypes.POINTER(w.UINT)),
        (user32, w.LONG, "QueryDisplayConfig", w.UINT, ctypes.POINTER(w.UINT), P, ctypes.POINTER(w.UINT), P, P),
        (user32, w.LONG, "DisplayConfigGetDeviceInfo", P),
        (user32, w.BOOL, "RegisterHotKey", w.HWND, ctypes.c_int, w.UINT, w.UINT),
        (user32, w.BOOL, "UnregisterHotKey", w.HWND, ctypes.c_int),
        (user32, w.BOOL, "OpenClipboard", w.HWND),
        (user32, w.BOOL, "EmptyClipboard"),
        (user32, w.BOOL, "CloseClipboard"),
        (user32, w.DWORD, "GetClipboardSequenceNumber"),
        (user32, w.HANDLE, "SetClipboardData", w.UINT, w.HANDLE),
        (user32, w.UINT, "RegisterClipboardFormatW", w.LPCWSTR),
        (user32, w.HMENU, "CreatePopupMenu"),
        (user32, w.BOOL, "AppendMenuW", w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR),
        (user32, w.BOOL, "DestroyMenu", w.HMENU),
        (user32, ctypes.c_int, "TrackPopupMenu", w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, P),
        (user32, w.HICON, "CreateIconIndirect", P),
        (user32, w.BOOL, "DestroyIcon", w.HICON),
        (user32, ctypes.c_int, "GetSystemMetrics", ctypes.c_int),
        (user32, w.BOOL, "SystemParametersInfoW", w.UINT, w.UINT, P, w.UINT),
        (gdi32, w.HDC, "CreateCompatibleDC", w.HDC),
        (gdi32, w.HBITMAP, "CreateDIBSection", w.HDC, P, w.UINT, ctypes.POINTER(P), w.HANDLE, w.DWORD),
        (gdi32, w.HBITMAP, "CreateBitmap", ctypes.c_int, ctypes.c_int, w.UINT, w.UINT, P),
        (gdi32, w.HGDIOBJ, "SelectObject", w.HDC, w.HGDIOBJ),
        (gdi32, w.BOOL, "BitBlt", w.HDC, *[ctypes.c_int] * 4, w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD),
        (gdi32, w.BOOL, "DeleteObject", w.HGDIOBJ),
        (gdi32, w.BOOL, "DeleteDC", w.HDC),
        (kernel32, w.HMODULE, "GetModuleHandleW", w.LPCWSTR),
        (kernel32, w.HGLOBAL, "GlobalAlloc", w.UINT, ctypes.c_size_t),
        (kernel32, w.HGLOBAL, "GlobalFree", w.HGLOBAL),
        (kernel32, P, "GlobalLock", w.HGLOBAL),
        (kernel32, w.BOOL, "GlobalUnlock", w.HGLOBAL),
        (kernel32, w.HANDLE, "CreateMutexW", P, w.BOOL, w.LPCWSTR),
        (kernel32, w.BOOL, "CloseHandle", w.HANDLE),
        (kernel32, w.HANDLE, "OpenProcess", w.DWORD, w.BOOL, w.DWORD),
        (kernel32, w.DWORD, "WaitForSingleObject", w.HANDLE, w.DWORD),
        (kernel32, w.HANDLE, "GetCurrentProcess"),
        (kernel32, w.BOOL, "SetProcessWorkingSetSize", w.HANDLE, ctypes.c_size_t, ctypes.c_size_t),
        (shell32, w.BOOL, "Shell_NotifyIconW", w.DWORD, P),
        (shell32, ctypes.c_int, "SHFileOperationW", P),
        (shell32, P, "ILCreateFromPathW", w.LPCWSTR),
        (shell32, None, "ILFree", P),
        (shell32, w.LONG, "SHOpenFolderAndSelectItems", P, w.UINT, P, w.DWORD),
        (shell32, w.LONG, "SetCurrentProcessExplicitAppUserModelID", w.LPCWSTR),
        (shcore, w.LONG, "GetDpiForMonitor", w.HMONITOR, ctypes.c_int, ctypes.POINTER(w.UINT), ctypes.POINTER(w.UINT)),
        (dwmapi, w.LONG, "DwmSetWindowAttribute", w.HWND, w.DWORD, P, w.DWORD),
        (dwmapi, w.LONG, "DwmFlush")):
    _declare(*line)

WM_CANCELMODE = 0x1F
WM_DESTROY, WM_QUERYENDSESSION, WM_ENDSESSION, WM_SETTINGCHANGE = 0x02, 0x11, 0x16, 0x1A
WM_COPYDATA, WM_DISPLAYCHANGE, WM_DPICHANGED, WM_HOTKEY, WM_APP = 0x4A, 0x7E, 0x2E0, 0x312, 0x8000


def bitmap_head(width: int, height: int) -> bytes:
    """BITMAPINFOHEADER for rows from top to bottom, 4 bytes a pixel."""
    return struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)


def main_dots() -> int:
    """Dots per inch of the main monitor: 96 is 100 %."""
    across, down = w.UINT(96), w.UINT(96)
    shcore.GetDpiForMonitor(user32.MonitorFromPoint(w.POINT(0, 0), 1), 0, ctypes.byref(across), ctypes.byref(down))
    return across.value


def problem() -> str:
    """What Windows says about the last thing that did not work, in the language of the PC."""
    return ctypes.FormatError(ctypes.get_last_error()).strip()


class Listener:
    """`listen(message, call)`: call(wparam, lparam) is run for that message; what it returns is the answer, None
    leaves the answer to Windows. Messages arrive on the main thread, through GTK's own loop."""

    def __init__(self, name: str):
        self.calls: dict[int, list] = {}
        self._procedure = WNDPROC(self._message)  # kept: Windows only has the address
        self._class = WNDCLASS(lpfnWndProc=self._procedure, hInstance=kernel32.GetModuleHandleW(None), lpszClassName=name)
        if not user32.RegisterClassW(ctypes.byref(self._class)):
            raise OSError(problem())
        # An ordinary window that is never shown: the kind for messages only is not told about monitors and sign-out.
        self.window = user32.CreateWindowExW(0x80, name, name, 0x80000000, 0, 0, 0, 0, None, None, self._class.hInstance, None)
        if not self.window:
            raise OSError(problem())

    def listen(self, message: int, call):
        self.calls.setdefault(message, []).append(call)

    def stop(self, message: int, call):
        if call in self.calls.get(message, []):
            self.calls[message].remove(call)

    def _message(self, window, message, wparam, lparam):
        answer = None
        for call in list(self.calls.get(message, [])):
            try:
                given = call(wparam, lparam)
                answer = given if given is not None else answer
            except Exception:  # Windows cannot be told, so it is written down and the program goes on
                traceback.print_exc(file=sys.stderr)
        return answer if answer is not None else user32.DefWindowProcW(window, message, wparam, lparam)


_listener = None


def listener() -> Listener:
    """The one of this program. launcher.c and instance.py find the running program by its name."""
    global _listener
    if _listener is None:
        from .. import APP_ID
        _listener = Listener(APP_ID)
    return _listener
