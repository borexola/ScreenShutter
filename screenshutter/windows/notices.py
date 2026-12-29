"""Messages the way Windows 10 and 11 show them, with a picture and buttons. Spoken directly to Windows (WinRT), whose
functions are found by their place in a table; the places come from windows.ui.notifications.h."""
from __future__ import annotations

import ctypes
import os
import sys
import uuid
import winreg
from ctypes import wintypes as w
from pathlib import Path
from xml.sax.saxutils import quoteattr, escape

from gi.repository import GLib

from .. import APP_ID, APP_NAME

P = ctypes.c_void_p
combase = ctypes.WinDLL("combase")
combase.WindowsCreateString.argtypes = w.LPCWSTR, w.UINT, ctypes.POINTER(P)
combase.WindowsDeleteString.argtypes = (P,)
combase.WindowsGetStringRawBuffer.argtypes, combase.WindowsGetStringRawBuffer.restype = (P, P), w.LPCWSTR
combase.RoGetActivationFactory.argtypes = P, ctypes.c_char_p, ctypes.POINTER(P)
combase.RoActivateInstance.argtypes = P, ctypes.POINTER(P)

MANAGER, FACTORY = "Windows.UI.Notifications.ToastNotificationManager", "Windows.UI.Notifications.ToastNotification"
XML = "Windows.Data.Xml.Dom.XmlDocument"
IDS = {name: uuid.UUID(text).bytes_le for name, text in {
    "manager": "50ac103f-d235-4598-bbef-98fe4d1a3ad4", "manager2": "7ab93c52-0e48-4750-ba9d-1a4113981847",
    "factory": "04124b20-82c6-4229-b109-fd9ed4662b53", "toast2": "9dfb9fd1-143a-490e-90bf-b9fba7132de7",
    "clicked": "ab54de2d-97d9-5528-b6ad-105afe156530", "arguments": "e3bf92f3-c197-436f-8265-0625824f8dac",
    "xml": "f7f3a506-1e87-42d6-bcfb-b8c809fa5494", "xmlio": "6cd0e74e-ee65-4489-9ebf-ca43e87ba637",
    "unknown": "00000000-0000-0000-c000-000000000046", "agile": "94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90"}.items()}


class Text:
    def __init__(self, value: str):
        self.handle = P()
        combase.WindowsCreateString(value, len(value.encode("utf-16-le")) // 2, ctypes.byref(self.handle))

    def __del__(self):
        combase.WindowsDeleteString(self.handle)


def check(code: int):
    if code < 0:
        raise OSError(f"Windows' messages answered 0x{code & 0xFFFFFFFF:08X}")


class Thing:
    """An object of Windows. call(place in its table, types, arguments)."""

    def __init__(self, pointer: P):
        self.pointer = pointer

    def raw(self, place: int, types=(), *arguments, result=ctypes.c_long):
        table = ctypes.cast(ctypes.cast(self.pointer, ctypes.POINTER(P))[0], ctypes.POINTER(P))
        return ctypes.WINFUNCTYPE(result, P, *types)(table[place])(self.pointer, *arguments)

    def call(self, place: int, types=(), *arguments):
        check(self.raw(place, types, *arguments))

    def get(self, place: int, types=(), *arguments) -> "Thing":
        found = P()
        self.call(place, (*types, ctypes.POINTER(P)), *arguments, ctypes.byref(found))
        return Thing(found)

    def as_(self, name: str) -> "Thing":
        return self.get(0, (ctypes.c_char_p,), IDS[name])

    def __del__(self):
        if self.pointer and not sys.is_finalizing():
            self.raw(2, result=ctypes.c_ulong)


def factory(name: str, wanted: str) -> Thing:
    found, text = P(), Text(name)
    check(combase.RoGetActivationFactory(text.handle, IDS[wanted], ctypes.byref(found)))
    return Thing(found)


class Clicked:
    """The object Windows calls when a message is clicked. It comes on a thread of Windows' own."""

    ASK = ctypes.WINFUNCTYPE(ctypes.c_long, P, P, ctypes.POINTER(P))
    COUNT = ctypes.WINFUNCTYPE(ctypes.c_ulong, P)
    INVOKE = ctypes.WINFUNCTYPE(ctypes.c_long, P, P, P)

    def __init__(self, call):
        self.call = call
        self.functions = (self.ASK(self._ask), self.COUNT(lambda _me: 2), self.COUNT(lambda _me: 1), self.INVOKE(self._invoke))
        self.table = (P * 4)(*(ctypes.cast(function, P) for function in self.functions))
        self.body = (P * 1)(ctypes.addressof(self.table))
        self.pointer = P(ctypes.addressof(self.body))

    def _ask(self, me, wanted, found):
        if ctypes.string_at(wanted, 16) in (IDS["unknown"], IDS["agile"], IDS["clicked"]):
            found[0] = me
            return 0
        found[0] = None
        return -0x7FFFBFFE  # E_NOINTERFACE

    def _invoke(self, _me, _sender, details):
        try:
            text = P()
            given = P()
            table = ctypes.cast(ctypes.cast(P(details), ctypes.POINTER(P))[0], ctypes.POINTER(P))
            ctypes.WINFUNCTYPE(ctypes.c_long, P, ctypes.c_char_p, ctypes.POINTER(P))(table[0])(details, IDS["arguments"], ctypes.byref(given))
            Thing(given).call(6, (ctypes.POINTER(P),), ctypes.byref(text))
            words = combase.WindowsGetStringRawBuffer(text, None) or ""
            combase.WindowsDeleteString(text)
            GLib.idle_add(lambda: self.call(words) and False)
        except OSError:
            pass
        return 0


def register(icon: Path | None):
    """Windows shows messages only from programs it knows by name. uninstall takes this away again."""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_ID}", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        if icon is not None:
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon))


class Notices:
    """`run(action, value)`: what a click on the message or a button asks for, with the names of the program's actions."""

    def __init__(self, run, folder: Path, icon: Path | None = None):
        self.run, self.folder = run, folder
        self.kept: dict = {}  # key -> what has to stay alive as long as the message can be clicked
        combase.RoInitialize(0)
        register(icon)
        program = Text(APP_ID)
        self.notifier = factory(MANAGER, "manager").get(7, (P,), program.handle)

    def _clicked(self, words: str):
        action, _, value = words.partition("|")
        self.run(action.removeprefix("app."), value or None)

    def show(self, key: str, title: str, text: str, buttons=(), default="app.main", value=None, picture: bytes | None = None):
        def words(action, argument):
            return quoteattr(f"{action}|{argument}" if argument is not None else action)
        image = ""
        if picture is not None:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"message-{key}-{os.getpid()}.png"
            path.write_bytes(picture)
            image = f'<image placement="appLogoOverride" src={quoteattr(path.as_uri())}/>'
        lines = "".join(f"<text>{escape(line)}</text>" for line in (title, text) if line)
        actions = "".join(f"<action content={quoteattr(name)} arguments={words(action, argument)}/>" for name, action, argument in buttons)
        source = (f'<toast launch={words(default, value)}><visual><binding template="ToastGeneric">{lines}{image}</binding></visual>'
                  f"<actions>{actions}</actions><audio silent=\"true\"/></toast>")
        document = P()
        name = Text(XML)
        check(combase.RoActivateInstance(name.handle, ctypes.byref(document)))
        document = Thing(document)
        content = Text(source)
        document.as_("xmlio").call(6, (P,), content.handle)
        toast = factory(FACTORY, "factory").get(6, (P,), document.as_("xml").pointer)
        tag, group = Text(key), Text(APP_NAME)
        extra = toast.as_("toast2")
        extra.call(6, (P,), tag.handle)
        extra.call(8, (P,), group.handle)
        clicked = Clicked(self._clicked)
        number = ctypes.c_int64()
        toast.call(11, (P, ctypes.POINTER(ctypes.c_int64)), clicked.pointer, ctypes.byref(number))
        self.notifier.call(6, (P,), toast.pointer)
        self.kept[key] = toast, clicked

    def withdraw(self, key: str):
        toast, _clicked = self.kept.pop(key, (None, None))
        if toast is None:
            return
        try:
            self.notifier.call(7, (P,), toast.pointer)
        except OSError:
            pass  # it is gone already
        history = factory(MANAGER, "manager2").get(6)
        tag, group, program = Text(key), Text(APP_NAME), Text(APP_ID)
        history.raw(8, (P, P, P), tag.handle, group.handle, program.handle)
