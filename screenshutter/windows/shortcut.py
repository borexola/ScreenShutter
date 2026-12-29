"""The shortcut key on Windows: taking it over, and giving it back exactly as it was.

Windows gives a key to the first program that asks for it. Only that one key is asked for; no other key is seen here.
Windows 11 uses Print Screen for its own Snipping Tool, by a setting that is off while the key is ours and that gets its
old value back afterwards, or is removed again when it was not there.

The key works only while the program runs, so with the key comes an entry that starts it at sign-in, and with the key it
goes away. All of it is for this user only and needs no administrator."""
from __future__ import annotations

import struct
import sys
import time
import winreg
from pathlib import Path

from .. import APP_NAME
from ..settings import read_json, write_json
from ..shortcuts import PRINT, InUse, parse, same
from . import api

KEYBOARD, SNIPPING = r"Control Panel\Keyboard", "PrintScreenKeyForSnippingEnabled"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"  # Task Manager's on and off
LET_GO = 0.5  # seconds until Windows has read its setting; it took less than 0.1
TAKEN = 1409  # ERROR_HOTKEY_ALREADY_REGISTERED
MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4, "super": 8}
NO_REPEAT = 0x4000
KEYS = {"print": 0x2C, "pause": 0x13, "scroll_lock": 0x91, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
        "page_up": 0x21, "page_down": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "space": 0x20, "tab": 0x09,
        "return": 0x0D, "backspace": 0x08, "escape": 0x1B}
OTHERS = {"sharex": "ShareX", "greenshot": "Greenshot", "lightshot": "Lightshot", "flameshot": "Flameshot", "picpick": "PicPick",
          "snagit32": "Snagit", "snagiteditor": "Snagit", "onedrive": "OneDrive", "dropbox": "Dropbox", "gyazo": "Gyazo",
          "screenpresso": "Screenpresso", "powertoys": "PowerToys", "snippingtool": "Snipping Tool"}


def read(path: str, name: str):
    """(value, type), or None when it is not set."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return None


def write(path: str, name: str, value):
    """`value`: (value, type), or None to remove it."""
    if value is not None:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, value[1], value[0])
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def tell_windows():
    """The setting is looked at again without signing out."""
    answer = api.ctypes.c_size_t()
    text = api.ctypes.create_unicode_buffer(KEYBOARD)
    api.user32.SendMessageTimeoutW(0xFFFF, api.WM_SETTINGCHANGE, 0, text, 2, 1000, api.ctypes.byref(answer))


def codes(accelerator: str) -> tuple[int, int]:
    """(modifiers, key) for Windows. Raises InUse when there is no such key here."""
    names, key = parse(accelerator)
    code = KEYS.get(key)
    if code is None and len(key) == 1 and (key.isascii() and key.isalnum()):
        code = ord(key.upper())
    if code is None and key[:1] == "f" and key[1:].isdecimal() and 1 <= int(key[1:]) <= 24:
        code = 0x6F + int(key[1:])
    if code is None or names - MODIFIERS.keys():
        raise InUse("Windows cannot use that key for a program. Please choose another one.")
    return sum(MODIFIERS[name] for name in names), code


def suspects() -> list[str]:
    """Windows does not say who has the key. These programs are known for it and run now."""
    import subprocess
    try:
        text = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", timeout=10,
                              creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    running = {line.split('","')[0].strip('"').lower().removesuffix(".exe") for line in text.splitlines()}
    return sorted({name for program, name in OTHERS.items() if program in running})


class Shortcut:
    """The same as shortcuts.Shortcut has for the window: current, before, users, is_ours, turn_on and turn_off.
    `number`: 1 for the key for a shot, 2 for the one for the same area again."""

    running: list = []  # the keys of the running program

    def __init__(self, record: Path, pressed, start_anyway=lambda: False, start_command: str = "", number: int = 1):
        """`start_anyway()`: whether the owner wants the start at sign-in without the key too."""
        self.record, self.registered, self.start_anyway, self.NUMBER = record, "", start_anyway, number
        self.start_command = start_command or f'"{api.HOME / "bin/ScreenShutter.exe"}" --service'
        if pressed is not None:  # None: only to look or to give it back, from the command line
            Shortcut.running.append(self)
            api.listener().listen(api.WM_HOTKEY, lambda number, _keys: pressed() and None if number == self.NUMBER else None)

    # ----- the key itself

    def _register(self, accelerator: str):
        modifiers, code = codes(accelerator)
        self._unregister()
        if not api.user32.RegisterHotKey(api.listener().window, self.NUMBER, modifiers | NO_REPEAT, code):
            if api.ctypes.get_last_error() != TAKEN:
                raise InUse(f"Windows did not give the key away. {api.problem()}")
            raise InUse(self._in_use())
        self.registered = accelerator

    @staticmethod
    def _in_use() -> str:
        names = suspects()
        return "Another program is using that key" + (f", perhaps {' or '.join(names)}" if names else "") \
            + ". Turn it off there first, then try again."

    @staticmethod
    def _arrives() -> bool:
        """Presses Print Screen once and looks whether it comes here. A program that took the key while Windows had it too
        still keeps it from us, and Windows does not say so. The press is taken out again, so nothing happens by it."""
        for up in (0, 2):
            api.user32.SendInput(1, struct.pack("<IxxxxHHIIxxxxQ8x", 1, 0x2C, 0, up, 0, 0), 40)
        message, end = api.w.MSG(), time.monotonic() + 0.5
        while time.monotonic() < end:
            if api.user32.PeekMessageW(api.ctypes.byref(message), api.listener().window, api.WM_HOTKEY, api.WM_HOTKEY, 1):
                return True
            time.sleep(0.01)
        return False

    def _unregister(self):
        if self.registered:
            api.user32.UnregisterHotKey(api.listener().window, self.NUMBER)
            self.registered = ""

    def resume(self) -> str:
        """At the start: the key that was chosen earlier. Returns what to tell the owner when that did not work."""
        wanted = self.wanted()
        if not wanted:
            return ""
        try:
            if same(wanted, PRINT) and self._snipping() == 1:  # it was turned on again, for example by a Windows update
                write(KEYBOARD, SNIPPING, (0, winreg.REG_DWORD))
                tell_windows()
                time.sleep(LET_GO)
            self._register(wanted)
            self._start_at_sign_in(True)  # the program may have been moved
        except (InUse, OSError) as error:
            return str(error)
        return ""

    def current(self) -> str:
        return self.registered

    def before(self) -> list[str]:
        """What gets the key when it is turned off, by name."""
        return [str(item.get("name") or "?") for item in (read_json(self.record) or {}).get("taken") or []]

    def is_ours(self, accelerator: str) -> bool:
        """Whether the other key of the program is this one already."""
        return any(other is not self and same(other.wanted(), accelerator) for other in Shortcut.running)

    def wanted(self) -> str:
        """The key that was chosen, whether the program runs or not."""
        return (read_json(self.record) or {}).get("key") or ""

    # ----- what Windows does with Print Screen

    @staticmethod
    def _snipping() -> int | None:
        value = read(KEYBOARD, SNIPPING)
        return value[0] if value is not None else None

    def users(self, accelerator: str) -> list[dict]:
        """What has this key now, as far as Windows says."""
        if not same(accelerator, PRINT) or same(self.registered, PRINT):
            return []
        before = self._snipping()
        # Not set means on since the 2023 updates of Windows 11, and off before.
        on = before == 1 or before is None and sys.getwindowsversion().build >= 22621
        return [{"kind": "snipping", "name": "Snipping Tool", "before": before}] if on else []

    # ----- on and off

    def turn_on(self, accelerator: str) -> list[dict]:
        """Raises InUse, with everything as it was, when the key cannot be had."""
        if same(self.registered, accelerator) and read_json(self.record) is not None:
            return []
        codes(accelerator)
        self.turn_off()
        taken = self.users(accelerator)
        before = read(KEYBOARD, SNIPPING) if same(accelerator, PRINT) else None
        write_json(self.record, {"key": accelerator, "taken": taken, "print_screen": same(accelerator, PRINT),
                                 "setting_before": list(before) if before else None})
        try:
            if same(accelerator, PRINT):
                write(KEYBOARD, SNIPPING, (0, winreg.REG_DWORD))
                tell_windows()
                if taken:
                    # While Windows itself has Print Screen, everybody may ask for it and nobody is told of the others.
                    time.sleep(LET_GO)
            self._register(accelerator)
            if taken and not self._arrives():
                raise InUse(self._in_use() + " If you know of none, sign out of Windows and in again first.")
            self._start_at_sign_in(True)
        except (InUse, OSError):
            self.turn_off()
            raise
        return taken

    def turn_off(self) -> list[dict]:
        """Gives the key back. A setting that was changed by hand in the meantime stays the way it is now."""
        self._unregister()
        record = read_json(self.record)
        if not isinstance(record, dict):
            return []
        if record.get("print_screen") and self._snipping() == 0:
            before = record.get("setting_before")
            write(KEYBOARD, SNIPPING, tuple(before) if before else None)
            tell_windows()
        self._start_at_sign_in(False)
        self.record.unlink(missing_ok=True)
        return record.get("taken") or []

    def update_start(self):
        """After the owner's own switch was changed."""
        self._start_at_sign_in(bool(self.wanted()))

    def _start_at_sign_in(self, on: bool):
        """One entry for both: it stays as long as either the key or the owner's own switch wants it."""
        on = on or self.start_anyway() or any(other.wanted() for other in Shortcut.running if other is not self)
        if on and read(RUN, APP_NAME) == (self.start_command, winreg.REG_SZ):
            return  # and when it is turned off in Task Manager, it stays off
        write(RUN, APP_NAME, (self.start_command, winreg.REG_SZ) if on else None)
        write(APPROVED, APP_NAME, None)
