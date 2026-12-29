"""Starting on Windows: one program for everything, its messages and its key."""
from __future__ import annotations

import os
import sys
import time

from .. import APP_ID, APP_NAME
from .. import settings as options
from ..shortcuts import PRINT, InUse, shown
from . import api, instance
from .autostart import wanted
from .shortcut import Shortcut


MENU_GONE = 250  # milliseconds until a menu that was closed has faded away


def record_path():
    return options.config_dir() / "key-before.json"


def again_path():
    return options.config_dir() / "key-again-before.json"


def start_path():
    """The owner's own wish to start at sign-in."""
    return options.config_dir() / "start-at-sign-in.json"


def begin(app):
    """The last part of App.do_startup: everything that needs the running program."""
    from gi.repository import GLib, Gtk

    from .notices import Notices
    from .windows import text_size

    def run(action, value=None):
        app.activate_action(action, GLib.Variant("s", value) if value is not None else None)

    def command(words):
        from ..__main__ import understand
        found = understand(words)
        if found:
            run(*found)

    def leaving():
        app.ask_to_leave()
        return not app.lookup_action("quit").get_state().unpack()

    def sign_out(ending, _kind):
        if ending:  # what is in the file can be played; the next start makes the MP4
            app.recorder.stop()

    def fit_text(*_):
        layout = app.monitors.layout
        first = next((monitor for monitor in layout.monitors if monitor.primary), layout.monitors[0])
        text_size(Gtk.Settings.get_default(), first.zoom)
        if layout != before[-1]:
            before[:] = [layout]
            for window in app.get_windows():
                if window.is_visible():  # GTK repaints only parts after another size or scale, and in the wrong place
                    window.set_visible(False)
                    window.set_visible(True)
    before = [app.monitors.layout]
    own_font(Gtk.Settings.get_default())
    if not start_path().exists() and (options.read_json(options.config_dir() / "settings.json") or {}).get("start") is True:
        options.write_json(start_path(), {"on": True})  # 1.1 kept the wish among the settings
    try:
        app.notices = Notices(run, options.state_dir() / "messages", api.HOME / "bin/ScreenShutter.png")
    except OSError as error:  # messages turned off for programs, for example: the rest still works
        print("No messages:", error, file=sys.stderr)
        app.notices = NoNotices()
    app.shortcut = Shortcut(record_path(), lambda: menu_first(app, app.key_pressed), lambda: wanted(start_path()))
    fit_text()
    for message in (api.WM_DISPLAYCHANGE, api.WM_DPICHANGED, api.WM_SETTINGCHANGE):
        api.listener().listen(message, lambda *_: GLib.timeout_add(300, lambda: fit_text() and False) and None)
    api.listener().listen(api.WM_ENDSESSION, sign_out)
    instance.listen(command, leaving, lambda on: change_key(app, on), lambda: app.recorder.progress.active)
    app.again_shortcut = Shortcut(again_path(), lambda: menu_first(app, lambda: app.take("again")),
                                  lambda: wanted(start_path()), number=2)
    trouble = "\n".join(filter(None, [app.shortcut.resume(), app.again_shortcut.resume()]))
    if trouble:
        app.tell("key", f"{shown(PRINT)} does not work now", trouble)


class NoNotices:
    def show(self, *_args, **_more):
        pass

    def withdraw(self, _key):
        pass


def menu_first(app, run):
    """The tray's menu must not be in the picture."""
    from gi.repository import GLib
    if app.tray is not None and app.tray.close_menu():
        GLib.timeout_add(MENU_GONE, lambda: run() and False)
    else:
        run()


def into_tray(app, window):
    """Minimizing the main window takes it off the taskbar. Without an icon to bring it back it stays an ordinary one."""
    from gi.repository import GLib

    from .windows import handle, keep_inside
    keep_inside(window, app.monitors)

    def hide():  # GTK still says "minimized" for a moment while the window is coming back, so Windows is asked
        if app.tray is not None and app.tray.available and window.is_visible() and api.user32.IsIconic(handle(window)):
            app.minimize()
        return GLib.SOURCE_REMOVE

    def changed(*_):
        GLib.idle_add(hide)
    window.connect("realize", lambda *_: window.get_surface().connect("notify::state", changed))


def own_font(settings):
    """The program brings the font it has on Linux, so it looks the same. Known to this program only, not installed."""
    from gi.repository import PangoCairo
    fonts = PangoCairo.FontMap.get_default()
    try:
        for path in sorted((api.HOME / "share/fonts").glob("*.ttf")):
            fonts.add_font_file(str(path))
        settings.set_property("gtk-font-name", "Ubuntu Sans 11")
    except Exception as error:  # it looks a little different then, with the font of Windows
        print("The font could not be loaded:", error, file=sys.stderr)


def change_key(app, on: bool) -> bool:
    from ..app import trace
    done = True
    if on:
        try:
            app.shortcut.turn_on(PRINT)
        except (InUse, OSError) as error:
            app.tell("key", "The key could not be taken over", str(error))
            done = False
    else:
        app.shortcut.turn_off()
    trace(f"key {app.shortcut.current() or 'none'}")
    if app.window is not None:
        app.window.fill()
    return done


def key(words: list[str]) -> int:
    """`screenshutter key [on|off]`. The key belongs to the program that runs, so that one is asked to do it."""
    if words not in ([], ["on"], ["off"]):
        from ..__main__ import HELP
        print(HELP)
        return 2
    shortcut = Shortcut(record_path(), None, lambda: wanted(start_path()))
    done = True
    if words:
        done = instance.change_key(words == ["on"])
        if done is None and words == ["off"]:
            shortcut.turn_off()
        elif done is None:
            os.startfile(str(api.HOME / "bin/ScreenShutter.exe"), arguments="--service")
            end = time.monotonic() + 30
            while done is None and time.monotonic() < end:
                time.sleep(0.2)
                done = instance.change_key(True)
    now = shortcut.wanted()
    print(f"{APP_NAME} uses: {shown(now)}" if now else f"{APP_NAME} has no key.")
    if words == ["on"] and not done:
        print("Another program is using Print Screen. Turn it off there first, then try again.", file=sys.stderr)
        return 1
    if not now:
        for item in shortcut.users(PRINT):
            print(f"Print Screen opens: {item['name']}")
    return 0


def main(arguments: list[str], command) -> int:
    """The Windows half of __main__.main."""
    if command == ("quit", None):
        code, text = instance.leave()
        if text:
            print(text, file=sys.stderr if code else sys.stdout)
        return code
    if command and (command[0] == "pause" or command == ("record", "stop")):
        if not instance.forward(arguments):
            print(f"{APP_NAME} is not running.")
        return 0
    words = [] if command is None else arguments
    if command and instance.forward(words):
        return 0
    if not instance.first():  # another one is running, or started at this very moment
        return 0 if command is None or instance.forward(words) else 1
    api.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    from gi.repository import Gio, GLib

    from ..app import App
    GLib.set_prgname(APP_ID)
    GLib.set_application_name(APP_NAME)
    first = None
    if command and command != ("main", None):
        first = command[0], GLib.Variant("s", command[1]) if command[1] is not None else None
    app = App(first)
    if command is None:
        app.set_flags(Gio.ApplicationFlags.IS_SERVICE | Gio.ApplicationFlags.NON_UNIQUE)
        app.set_inactivity_timeout(0)
    return app.run(None)
