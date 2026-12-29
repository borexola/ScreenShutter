"""The command line."""
from __future__ import annotations

import sys

from . import APP_ID, APP_NAME, VERSION
from .paths import choose_renderer

HELP = f"""{APP_NAME} {VERSION}

screenshutter                    open the window
screenshutter shot               do what the shortcut key does (stops a running recording)
screenshutter area               pick an area, or click a monitor
screenshutter monitor [N]        take monitor N, or choose one
screenshutter all                take all monitors
screenshutter text               copy the text in an area, or read a QR code
screenshutter again              take the same area as last time
screenshutter ruler              measure something on the screen
screenshutter record             choose what to record
screenshutter record area
screenshutter record monitor N
screenshutter record all
screenshutter record again       record the same area as last time
screenshutter record pause       pause, or go on
screenshutter record stop        stop and save
screenshutter key [on|off]       use Print Screen, or give it back; without a word: say what it does now
screenshutter background         start it without a window; it waits in the top bar
screenshutter silent-check       try shots without flash and sound here. Prints times, keeps no picture
screenshutter quit               end the background program (not while a marked picture is unsaved)
screenshutter --version
"""


def understand(words: list[str]):
    """(action, parameter) for the running program, or None when it is not a command."""
    match words:
        case []:
            return "main", None
        case ["shot" | "ruler" | "quit" | "background" as action]:
            return action, None
        case ["area" | "all" | "monitor" | "text" | "again" as what]:
            return "take", what
        case ["monitor", number] if number.isdecimal():
            return "take", f"monitor:{int(number)}"
        case ["record"]:
            return "record", ""
        case ["record", "area" | "all" | "again" | "stop" as what]:
            return "record", what
        case ["record", "pause"]:
            return "pause", None
        case ["record", "monitor", number] if number.isdecimal():
            return "record", f"monitor:{int(number)}"
    return None


def key(words: list[str]) -> int:
    if sys.platform == "win32":
        from .windows.start import key as start
        return start(words)
    from .gsettings_store import GSettingsStore
    from .paths import command
    from .settings import config_dir
    from .shortcuts import PRINT, both, shown, told
    store = GSettingsStore()
    if not store.usable:
        print("This desktop keeps its shortcut keys somewhere else.")
        return 1
    shortcut, again = both(store, config_dir(), command)
    if words == ["on"]:
        shortcut.turn_on(PRINT)
    elif words == ["off"]:
        for text in (told(shortcut.turn_off()), told(again.turn_off())):
            if text:
                print(text + ".")
    elif words:
        print(HELP)
        return 2
    now = shortcut.current()
    users = ", ".join(item["name"] for item in shortcut.users(PRINT))
    print(f"{APP_NAME} uses: {shown(now)}" if now else f"{APP_NAME} has no key.")
    if again.current():
        print(f"The same area again: {shown(again.current())}")
    if users:
        print(f"Print Screen opens: {users}")
    return 0


def main(arguments: list[str]) -> int:
    choose_renderer()
    if arguments in (["--version"], ["-v"]):
        print(f"{APP_NAME} {VERSION}")
        return 0
    if arguments[:1] == ["key"]:
        return key(arguments[1:])
    if arguments == ["silent-check"]:
        return silent_check()
    service = arguments == ["--service"]
    command = understand(arguments)
    if sys.platform == "win32" and (command is not None or service):
        from .windows.start import main as start
        return start(arguments, command)
    if command is None and not service:
        wanted = arguments in (["--help"], ["-h"], ["help"])
        print(HELP, file=sys.stdout if wanted else sys.stderr, end="")
        return 0 if wanted else 2
    if command == ("quit", None):
        return leave()
    if command and (command[0] == "pause" or command == ("record", "stop")):
        if not forward(*command, start=False):
            print(f"{APP_NAME} is not running.")
        return 0
    if command and forward(*command):
        return 0
    connection = introduce()  # kept, or GTK would open another one that is not known by this name
    from gi.repository import Gio, GLib

    from .app import App
    GLib.set_prgname(APP_ID)
    GLib.set_application_name(APP_NAME)
    first = (command[0], GLib.Variant("s", command[1]) if command[1] is not None else None) if command else None
    if first == ("main", None):
        first = None
    app = App(first)
    if service:
        app.set_flags(Gio.ApplicationFlags.IS_SERVICE)
        app.set_inactivity_timeout(0)
    code = app.run(None)
    del connection
    return code


def silent_check() -> int:
    from .settings import config_dir
    from .share import Token
    token = Token(config_dir() / "share-token")
    if not token.read():
        print("GNOME has not been asked yet. Make one recording first, or turn on “Without flash and sound” in the settings.")
        return 1
    connection = introduce()  # kept until the end
    from .stream import try_out
    code = try_out(token)
    del connection
    return code


def leave() -> int:
    """Ends the program in the background and waits until it is gone. 1 when it stays."""
    import time

    from gi.repository import Gio, GLib
    if not forward("quit", None, start=False):
        print(f"{APP_NAME} is not running.")
        return 0
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def ask(name, path, interface, method, parameters):
        return bus.call_sync(name, path, interface, method, parameters, None, Gio.DBusCallFlags.NO_AUTO_START, 5000,
                             None).unpack()
    end = time.monotonic() + 25  # a recording is closed properly first
    while time.monotonic() < end:
        if not ask("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                   GLib.Variant("(s)", (APP_ID,)))[0]:
            return 0
        try:
            _enabled, _type, state = ask(APP_ID, "/" + APP_ID.replace(".", "/"), "org.gtk.Actions", "Describe",
                                         GLib.Variant("(s)", ("quit",)))[0]
        except GLib.Error:
            state = []  # it has just gone
        if state == [True]:
            print(f"{APP_NAME} stays open: there is a picture that is not saved. Save it or close it, then try again.",
                  file=sys.stderr)
            return 1
        time.sleep(0.05)
    print(f"{APP_NAME} is still busy. Please try again in a moment.", file=sys.stderr)
    return 1


def introduce():
    """Tells GNOME's permission service who we are, so that a permission counts for ScreenShutter and not for every
    program without a name. It has to be the first thing said to it, and GTK speaks to it as soon as it is loaded."""
    from gi.repository import Gio, GLib
    connection = Gio.bus_get_sync(Gio.BusType.SESSION)
    try:
        connection.call_sync(
            "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.host.portal.Registry",
            "Register", GLib.Variant("(sa{sv})", (APP_ID, {})), None, Gio.DBusCallFlags.NONE, 5000, None)
    except GLib.Error as error:
        print("GNOME did not take our name:", error.message, file=sys.stderr)  # an older portal, or not installed
    return connection


def forward(action: str, parameter: str | None, start: bool = True) -> bool:
    """Gives the command to the program in the background, which D-Bus starts when it is installed. False when there
    is none, then this process becomes it."""
    import os

    from gi.repository import Gio, GLib
    values = [GLib.Variant("s", parameter)] if parameter is not None else []
    platform = {"activation-token": GLib.Variant("s", os.environ.get("XDG_ACTIVATION_TOKEN", ""))}
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            APP_ID, "/" + APP_ID.replace(".", "/"), "org.freedesktop.Application", "ActivateAction",
            GLib.Variant("(sava{sv})", (action, values, platform)), None,
            Gio.DBusCallFlags.NONE if start else Gio.DBusCallFlags.NO_AUTO_START, 25000, None)
        return True
    except GLib.Error:
        return False


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
