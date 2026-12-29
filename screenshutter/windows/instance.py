"""One program for everything: a second one hands its command to the first and ends. packaging/windows/launcher.c does the same for
the everyday commands without starting Python, so both sides have to agree on the numbers here."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes as w

from .. import APP_ID, APP_NAME
from . import api

COMMAND, LEAVE, KEY = 0x53530001, 0x53530002, 0x53530003  # what the message is; the words follow, with a zero after each
# From the installer (packaging/windows/msi/actions.c): leave, but not in the middle of a recording, which LEAVE stops and saves.
FOR_INSTALL = 0x53530004
TAKEN, REFUSED, RECORDING = 0x5353, 0x5354, 0x5355  # the answers; REFUSED: a picture is not saved


class COPYDATASTRUCT(ctypes.Structure):
    _fields_ = [("dwData", ctypes.c_size_t), ("cbData", w.DWORD), ("lpData", ctypes.c_void_p)]


def _send(kind: int, words, patience: float) -> int:
    """The answer of the running program, 0 when there is none."""
    window = api.user32.FindWindowW(APP_ID, None)
    if not window:
        return 0
    process = w.DWORD()
    api.user32.GetWindowThreadProcessId(window, ctypes.byref(process))
    api.user32.AllowSetForegroundWindow(process.value)
    text = "".join(word + "\0" for word in words) + "\0"
    buffer = ctypes.create_unicode_buffer(text, len(text))
    data = COPYDATASTRUCT(kind, ctypes.sizeof(buffer), ctypes.cast(buffer, ctypes.c_void_p))
    answer = ctypes.c_size_t()
    api.user32.SendMessageTimeoutW(window, api.WM_COPYDATA, 0, ctypes.byref(data), 2, int(patience * 1000), ctypes.byref(answer))
    return answer.value


def forward(words) -> bool:
    """False when no program is running."""
    return _send(COMMAND, words, 10) == TAKEN


def change_key(on: bool) -> bool | None:
    """Whether the running program could do it, None when there is none."""
    answer = _send(KEY, ["on" if on else "off"], 15)
    return answer == TAKEN if answer else None


_mutex = None


def first() -> bool:
    """True for the first program. A second one that is started at the same moment waits until the first can listen."""
    global _mutex
    _mutex = api.kernel32.CreateMutexW(None, False, "Local\\" + APP_ID)
    if ctypes.get_last_error() != 183:  # there was none
        return True
    end = time.monotonic() + 15
    while time.monotonic() < end and not api.user32.FindWindowW(APP_ID, None):
        time.sleep(0.05)
    return False


def leave() -> tuple[int, str]:
    """Ends the running program and waits until it is gone. (exit code, what to say)"""
    window = api.user32.FindWindowW(APP_ID, None)
    if not window:
        return 0, f"{APP_NAME} is not running."
    number = w.DWORD()
    api.user32.GetWindowThreadProcessId(window, ctypes.byref(number))
    process = api.kernel32.OpenProcess(0x100000, False, number.value)
    try:
        if _send(LEAVE, [], 25) == REFUSED:
            return 1, f"{APP_NAME} stays open: there is a picture that is not saved. Save it or close it, then try again."
        if process and api.kernel32.WaitForSingleObject(process, 25000) == 0:  # a recording is closed properly first
            return 0, ""
        return 1, f"{APP_NAME} is still busy. Please try again in a moment."
    finally:
        if process:
            api.kernel32.CloseHandle(process)


def listen(run, ask_to_leave, turn_key, recording=lambda: False):
    """`run(words)`: a command from another start of the program. `ask_to_leave()`: False when it has to stay.
    `turn_key(on)`: False when the key cannot be had. `recording()`: whether one runs, for the installer."""
    from gi.repository import GLib

    def received(_wparam, lparam):
        data = ctypes.cast(lparam, ctypes.POINTER(COPYDATASTRUCT)).contents
        if data.dwData == FOR_INSTALL and recording():
            return RECORDING
        if data.dwData in (LEAVE, FOR_INSTALL):
            return TAKEN if ask_to_leave() else REFUSED
        if data.dwData not in (COMMAND, KEY) or data.cbData % 2 or data.cbData > 2048:
            return None
        words = ctypes.wstring_at(data.lpData, data.cbData // 2).split("\0\0")[0]
        if data.dwData == KEY:
            return TAKEN if turn_key(words == "on") else REFUSED
        # Answered first: the other program would wait, and it is the one in front until it ends.
        GLib.idle_add(lambda: run([word for word in words.split("\0") if word]) and False, priority=GLib.PRIORITY_HIGH)
        return TAKEN
    api.listener().listen(api.WM_COPYDATA, received)
