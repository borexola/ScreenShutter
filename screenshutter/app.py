"""The running program. It stays in the background after the first use, so the next shot starts at once, and does
nothing at all while it waits."""
from __future__ import annotations

import ctypes
import gc
import os
import signal
import threading
import time
from datetime import datetime
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from . import APP_ID, APP_NAME, capture, handover, menu, naming, overlay, paths, pixels, recents, shortcuts, style, takeover
from . import settings as options
from .areas import Areas
from .asking import Explain
from .geometry import LayoutMismatch
from .overlay import Overlay, PointerFinder
from .recorder import Recorder
from .recording import State, time_text
from .system import WINDOWS
from .ties import Ties

if WINDOWS:
    from .windows.capture import Capture
    from .windows.monitors import Monitors

    def screenshots_permission() -> str:
        return "yes"  # Windows does not ask
else:
    from .asking import screenshots_permission
    from .capture import Capture
    from .gsettings_store import GSettingsStore
    from .monitors import Monitors

KEEP_PICTURE = 120  # seconds a saved shot stays in memory, for "Mark up" in the notification
LEAVING = 3  # seconds to wait for GNOME's answer before the program ends
WRITING = 20  # and for a file that is being written, perhaps to a slow server
BANNER = 6  # seconds GNOME shows a message at the top of the screen
MENU_GONE = 350  # milliseconds until the menu of the tray icon has left the screen
PERMISSION_HELP = "GNOME did not allow it. In Settings, open Apps, then ScreenShutter, and allow screenshots."


def trace(event: str) -> None:
    """For the tests: when something happened, on the clock that all programs share."""
    path = os.environ.get("SCREENSHUTTER_TRACE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{time.monotonic():.4f} {event}\n")


def tame_memory() -> None:
    """The C library keeps a store of free memory for every thread, and does not give the end of it back. A recording has
    a dozen threads that handle whole pictures, so 300 MB stayed after some of them. Two stores are enough, and what is
    larger than 1 MB goes straight back to the system."""
    if WINDOWS:
        return  # no glibc; CDLL(None) is a TypeError there
    try:
        limit = ctypes.CDLL(None).mallopt
        limit(-8, 2)  # M_ARENA_MAX
        limit(-3, 1024 * 1024)  # M_MMAP_THRESHOLD
    except (AttributeError, OSError):
        pass  # not glibc


def hide_for_shot(window) -> None:
    if WINDOWS:
        from .windows.windows import hide_at_once
        hide_at_once(window)
    else:
        window.set_visible(False)


def give_back_memory() -> bool:
    """A picture of all monitors is 50 MB, and there are several of them during a shot. The windows and what they
    show refer to each other, so Python lets go of them only when it cleans up, and the C library keeps the space."""
    gc.collect()
    if WINDOWS:
        return GLib.SOURCE_REMOVE  # freed memory goes back by itself there
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except AttributeError:
        pass  # not glibc
    return GLib.SOURCE_REMOVE


def shot_title(copied, saved) -> str:
    """The first line of the message about a shot. Each is True, False when it went wrong, or None when nobody asked."""
    done = [word for word, right in (("copied", copied), ("saved", saved)) if right]
    failed = [word for word, right in (("copied", copied), ("saved", saved)) if right is False]
    if not done and not failed:
        return "Screenshot taken"
    return "Screenshot " + ", ".join(part for part in (" and ".join(done), "not " + " and not ".join(failed) if failed else "") if part)


def screen_is_locked() -> bool:
    try:
        return Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "GetActive", None, None,
            Gio.DBusCallFlags.NO_AUTO_START, 1000, None).unpack()[0]
    except GLib.Error:
        return False


class Clipboard:
    """Wayland takes the clipboard only from a program that has the focus, so when none of our windows has it, an
    invisible one asks for it for an instant."""

    def __init__(self, app):
        self.app = app
        self.newest = 0  # each copy gets the next number; only the newest one may land
        self.content = None  # what we put there last

    def reserve(self) -> int:
        """A number for a copy that comes later (Mark up waits for the focus): anything after it is newer."""
        self.newest += 1
        return self.newest

    def put(self, image, done=lambda ok: None, texture=None, ticket=None):
        """`texture`: the same picture made already (Mark up has one), so no second copy of it is made."""
        self.put_texture(texture or overlay.texture(image.convert("RGBA")), done, ticket)

    def put_texture(self, texture, done=lambda ok: None, ticket=None):
        # Said to be a Gdk.Texture: the exact type of the object is one that no other program knows how to ask for.
        self.give(Gdk.ContentProvider.new_for_value(GObject.Value(Gdk.Texture, texture)), done, ticket)

    def give(self, content, done=lambda ok: None, ticket=None):
        mine = self.reserve() if ticket is None else ticket
        if mine != self.newest:
            done(False)  # something newer was copied meanwhile
            return
        if any(window.is_active() for window in self.app.windows()):
            self.content = content
            Gdk.Display.get_default().get_clipboard().set_content(content)
            done(True)
            return
        window = Gtk.Window(application=self.app, title=APP_NAME, decorated=False, default_width=1, default_height=1)
        window.add_css_class("ss-hidden")
        window.set_child(Gtk.Box())
        state = {"open": True}

        def finish(ok):
            if state["open"]:
                state["open"] = False
                ok = ok and mine == self.newest
                if ok:
                    self.content = content
                    window.get_clipboard().set_content(content)
                GLib.timeout_add(60, lambda: (ties.cut(), window.destroy(), GLib.SOURCE_REMOVE)[2])
                done(ok)
            return GLib.SOURCE_REMOVE
        ties = Ties()
        ties(window, "notify::is-active", lambda *_: window.is_active() and finish(True))
        GLib.timeout_add(1500, finish, False)
        window.present()

    def take_back(self, ticket) -> bool:
        """Off the clipboard again, only while it is still that copy of ours: never another program's, nor a newer one.
        Emptied, not given up: GNOME keeps what a program leaves behind, and would give the picture out again."""
        clipboard = Gdk.Display.get_default().get_clipboard()
        if ticket != self.newest or self.content is None or not clipboard.is_local() or clipboard.get_content() != self.content:
            return False
        self.content = Gdk.ContentProvider.new_union([])
        clipboard.set_content(self.content)
        return True


class App(Adw.Application):
    def __init__(self, first=None):
        tame_memory()
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE if WINDOWS
                         else Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.first = first  # what the command that started the program asked for
        self.settings = options.Settings()
        self.monitors = self.shortcut = self.window = self.overlay = self.capture = self.recorder = None
        self.wait = 0  # the running delay before a shot
        self.waiting_for = None
        self.waited = False  # whether the timer ran before the shot that is being taken
        self.last = (None, None)  # picture, where it was saved
        self.reopen = False
        self.hidden = []  # Mark up windows away for a shot taken from one of them
        self.leaving = 0.0  # since when the program is ending
        self.working = 0  # how many files are being written; the program does not end before
        self.revoked = False  # GNOME does not know the permission for silent shots any more, and the owner was not told
        self.tidying = self.keeping = 0
        self.told = -60.0  # when the last message was shown
        self.thawed = -60.0  # when the frozen screen closed; it fades away
        self.tray = self.passing = None
        self.in_tray = self.menu_open = False  # the window was minimized to the tray; its menu is on the screen
        self.page = ""  # of the window, for when it opens
        if WINDOWS:
            from .windows.clipboard import Clipboard as Windows
            self.clipboard = Windows(self)
        else:
            self.clipboard = Clipboard(self)

    # ----- starting

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.hold()
        style.load()
        self.moving = not takeover.done(options.config_dir()) and takeover.find() is not None
        if self.moving:
            takeover.copy_settings(takeover.find(), options.config_dir())
        self.settings = options.load()
        self.monitors = Monitors(self.monitors_changed)
        self.areas = Areas(options.config_dir() / "areas.json")
        self.shortcut = self.again_shortcut = None
        if WINDOWS:
            from .windows.start import begin
            begin(self)
        else:
            store = GSettingsStore()
            if store.usable:
                self.shortcut, self.again_shortcut = shortcuts.both(store, options.config_dir(), paths.command)
        self.recorder = Recorder(self)
        for name, call in (("shot", self.key_pressed), ("ruler", lambda: self.take("ruler")), ("quit", self.ask_to_leave),
                           ("mark-up", self.mark_up), ("cancel-wait", self.cancel_wait), ("main", self.activate),
                           ("pick-area", lambda: self.take("area")), ("choose-record", lambda: self.record("")),
                           ("pause", lambda: self.recorder.toggle_pause()), ("stop", lambda: self.recorder.stop()),
                           ("ask-silent", self.ask_silent), ("recording", lambda: None), ("background", lambda: None)):
            # The state of "quit" tells who asked whether it was refused, and "recording" is only there for its state:
            # whether a recording is running or being saved.
            action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant("b", False)) if name in ("quit", "recording") \
                else Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, run=call: run())
            action.connect("change-state", lambda *_: None)  # nobody else sets it
            self.add_action(action)
        # Any program of this session can call these. So they start no recording unseen, and take only real files.
        for name, call in (("take", self.take), ("record", lambda what: self.record(what, outside=True)),
                           ("show", self._with_file(self.show_file)), ("play", self._with_file(self.play)),
                           ("open", self._with_file(self.open_picture))):
            action = Gio.SimpleAction.new(name, GLib.VariantType("s"))
            action.connect("activate", lambda _a, value, run=call: run(value.get_string()))
            self.add_action(action)
        self._make_tray()
        from .updating import Updater
        self.updater = Updater(self, trace)
        self.recorder.finish_leftovers()
        GLib.timeout_add_seconds(2, self._after_a_crash)  # GNOME may still be writing it
        if self.moving:
            GLib.timeout_add_seconds(1, self._take_over)
        self.withdraw_notification("shot")  # from before; earlier versions had the picture in it, which GNOME keeps on the disk
        if hasattr(GLib, "unix_signal_add"):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.leave(), GLib.SOURCE_REMOVE)[1])
        if self.settings.silent:
            from .stream import warm_up
            threading.Thread(target=warm_up, daemon=True).start()
        trace("started")

    def _take_over(self, waited=False):
        """From Screenshotter, the old name. Waits while it records or holds a picture nobody saved."""
        old = takeover.find()
        if old is None or takeover.done(options.config_dir()):
            return GLib.SOURCE_REMOVE

        def asked(state, error):
            if error is None and state != "gone":
                trace(f"takeover waits: {state}")
                if not waited:
                    self.tell("takeover", "ScreenShutter waits for Screenshotter", "Screenshotter is ScreenShutter's old name. "
                              + ("Stop its recording" if state == "recording" else "Save or close its picture")
                              + ", then ScreenShutter takes over its settings and removes it.")
                GLib.timeout_add_seconds(30, self._take_over, True)
                return
            self.in_background(lambda: takeover.move(old, options.config_dir(), self.shortcut.store if self.shortcut else None,
                                                     paths.command, paths.autostart_file(), paths.program()), moved)

        def moved(found, error):
            if error is not None or found.get("retry"):
                trace("takeover not finished")
                GLib.timeout_add_seconds(300, self._take_over, True)
                return
            trace(f"takeover done: {len(found['settings'])} files, {len(found['keys'])} keys")
            kept = self.settings.delay
            self.settings = options.load()
            self.settings.delay = kept
            if found.get("left"):
                trace(f"takeover gave up: {len(found['left'])} files left")
            self.tell("takeover", *takeover.told(found), quiet=bool(found.get("left")))
        self.in_background(takeover.old_state, asked)
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _with_file(call):
        def run(text):
            path = Path(options.clean(text))
            if path.is_absolute():
                call(path)
        return run

    def show_busy(self):
        """For the installer and the uninstaller, which must not end a recording."""
        action = self.lookup_action("recording")
        if action is not None and self.recorder is not None:
            action.set_state(GLib.Variant("b", self.recorder.busy or bool(self.recorder.converting)))

    def _after_a_crash(self):
        found = capture.left_behind() if not Capture.waiting else None
        if found is not None:
            trace("left behind")
            self.tell("left", "A picture of the whole screen may have stayed", f"ScreenShutter was stopped while it took one. If you do "
                      f"not know {found.name} in {found.parent.name}, delete it.", [("Show in folder", "app.show", str(found))],
                      "app.show", str(found))
        return GLib.SOURCE_REMOVE

    def do_activate(self):
        first, self.first = self.first, None
        if first:
            self.activate_action(*first)
            return
        self.show_window()

    def show_window(self, token="", page=""):
        """`token`: the desktop's permission for a click somewhere else to bring a window to the front."""
        self.in_tray = False
        if self.window is None:
            from .window import MainWindow
            self.window = MainWindow(self)
            self.window.ties(self.window, "close-request", self._window_closed)
            if WINDOWS:
                from .windows.start import into_tray
                into_tray(self, self.window)
        elif self.window.is_visible():
            GLib.timeout_add(200, self._in_front)
        self.window.unminimize()  # GTK remembers it, and would minimize the window again when it opens
        if token:
            self.window.set_startup_id(token)
        if page:
            self.window.pages.set_visible_child_name(page)
        self.window.present()
        if WINDOWS:
            from .windows.windows import to_front
            to_front(self.window)
        trace("window shown")

    def _in_front(self):
        """Asked for from a terminal, GNOME leaves a window that is open behind others where it is. A window that
        opens comes to the front."""
        if self.window is not None and self.window.is_visible() and not self.window.is_active():
            self.window.set_visible(False)
            self.window.present()
        return GLib.SOURCE_REMOVE

    def _window_closed(self, *_):
        """Only when the owner closes it; for a shot it is hidden. A shot that is being counted down goes on."""
        if self.window is not None:
            GLib.idle_add(self.window.let_go)
        self.window = None
        self.in_tray = False
        self.settings.delay = 0
        trace("window closed")
        return False

    def windows(self):
        return self.get_windows()

    # ----- the tray icon

    def _make_tray(self):
        """Without one (another desktop, or its extension is off) the window minimizes like every other window."""
        try:
            if WINDOWS:
                from .windows.tray import Tray
            else:
                from .tray import Tray
            self.tray = Tray(self.from_tray, self.show_window, self._menu_changed, self._tray_changed)
        except (ImportError, ValueError, GLib.Error, TypeError) as error:
            trace(f"no tray {error}")
            return
        self.fill_tray()

    def fill_tray(self):
        for window in self.get_windows():
            if hasattr(window, "shots_allowed"):
                window.shots_allowed(not self.recorder.busy)
        if self.tray is not None:
            progress = self.recorder.progress
            can_repeat = progress.state == State.IDLE and self.areas.find(
                self.monitors.layout, self.settings.included(self.monitors.layout))[0] is not None
            found = getattr(self, "updater", None) and self.updater.found
            self.tray.show(menu.entries(progress.state, can_repeat, found.version if found else ""),
                           time_text(progress.elapsed) if progress.active else "", progress.state == State.PAUSED)

    def _tray_changed(self, available):
        trace(f"tray {'on' if available else 'off'}")
        if self.window is not None:
            self.window.tray_changed()
        if not available and self.menu_open:
            self._menu_changed(False)
        if not available and self.in_tray:
            GLib.timeout_add_seconds(3, self._without_tray)

    def _without_tray(self):
        """The window is hidden and nothing is there to bring it back, so it comes back by itself. But Ubuntu also takes
        the icons away while the screen is locked."""
        if not self.in_tray or self.tray.available:
            return GLib.SOURCE_REMOVE
        if screen_is_locked():
            return GLib.SOURCE_CONTINUE
        self.show_window()
        return GLib.SOURCE_REMOVE

    def _menu_changed(self, is_open):
        trace(f"menu {'opened' if is_open else 'closed'}")
        self.menu_open = is_open
        self.recorder.menu_open(is_open)

    def minimize(self) -> bool:
        """Into the tray. False when there is none. Nothing else changes: the timer stays, for example."""
        if self.tray is None or not self.tray.available or self.window is None:
            return False
        self.in_tray = True
        self.window.set_visible(False)
        trace("window in the tray")
        return True

    def from_tray(self, action):
        """Something in the menu was clicked. The menu has to be gone before a picture is taken."""
        trace(f"tray {action}")
        now = {"open": self._window_from_tray, "settings": lambda: self._window_from_tray("settings"),
               "quit": self.ask_to_leave, "stop": self.recorder.stop, "update": lambda: self.updater.show(),
               # Going on would record the menu while it fades away.
               "pause": self.recorder.toggle_pause if self.recorder.progress.state == State.RECORDING else None}.get(action)
        if now:
            now()
            return
        later = {"record-area": lambda: self.record("area"), "record-monitor": lambda: self.record("choose-monitor"),
                 "record-all": lambda: self.record("all"), "pause": self.recorder.toggle_pause}.get(action, lambda: self.take(action))
        GLib.timeout_add(MENU_GONE, lambda: (later(), GLib.SOURCE_REMOVE)[1])

    def update_changed(self):
        """A newer version was found, skipped, or the check switched off."""
        self.fill_tray()
        if self.window is not None:
            self.window.update_changed()

    def say_in_window(self, text):
        if self.window is not None and self.window.is_visible():
            self.window.say(text)
        else:
            self.tell("update", text)

    def show_window_for_update(self):
        self.show_window()
        return self.window

    def _window_from_tray(self, page=""):
        token, self.tray.token = self.tray.token, ""
        self.show_window(token, page)

    def in_background(self, work, done):
        """`done(what work() returned, None)`, or `done(None, the error)`. For everything that takes longer than a blink."""
        self.working += 1

        def run():
            result = error = None
            try:
                result = work()
            except Exception as problem:  # told by `done`, not lost in a thread
                error = problem
            GLib.idle_add(finished, result, error)

        def finished(result, error):
            self.working -= 1
            done(result, error)
            return GLib.SOURCE_REMOVE
        threading.Thread(target=run, daemon=True).start()

    def ask_to_leave(self):
        """Not while there is a picture that nobody has saved or copied: that one is shown instead, and says why."""
        from .editor import Editor
        if self.working:  # what is being saved right now is saved in a moment
            GLib.timeout_add(50, lambda: (self.ask_to_leave(), GLib.SOURCE_REMOVE)[1])
            return
        unsaved = [w for w in self.get_windows() if isinstance(w, Editor) and w.unsaved]
        self.lookup_action("quit").set_state(GLib.Variant("b", bool(unsaved)))
        if unsaved:
            trace("not leaving")
            window = unsaved[0]
            window.say("ScreenShutter stays open: save or copy this picture first, or close it. Then quit again.", 8)
            window.present()

            def noticed():  # GNOME does not always let a window come to the front by itself
                if window.get_visible() and not window.is_active():
                    self.tell("quit", "ScreenShutter stays open", "A picture is not saved or copied yet. Save it or close it, "
                              "then quit again.")
                return GLib.SOURCE_REMOVE
            GLib.timeout_add(700, noticed)
        else:
            self.leave()

    def leave(self):
        """First a recording is saved. And GNOME's own copy of a shot can be removed only when GNOME has answered."""
        if self.leaving:
            return
        self.leaving = time.monotonic()
        self._stop_waiting()
        taking, self.capture = self.capture, None
        if isinstance(taking, int):
            GLib.source_remove(taking)
        elif taking is not None:
            taking.abandon()
        for one in Capture.waiting:
            one.abandon()

        def go():
            self.recorder.stop()
            unanswered = Capture.waiting or getattr(getattr(taking, "share", None), "exchanging", False)
            spent = time.monotonic() - self.leaving
            if self.recorder.progress.state != State.IDLE or unanswered and spent < LEAVING or self.working and spent < WRITING:
                return GLib.SOURCE_CONTINUE
            if self.tray is not None:
                self.tray.close()
                self.tray = None
            self.quit()
            return GLib.SOURCE_REMOVE
        if go() == GLib.SOURCE_CONTINUE:
            GLib.timeout_add(50, go)

    def settings_changed(self):
        self.fill_tray()
        try:
            options.save(self.settings)
        except OSError as error:
            self.tell("settings", "The settings could not be saved", str(error))

    def monitors_changed(self):
        if self.overlay is not None:
            self.overlay.cancel()  # it shows a layout that is gone
        self.recorder.monitors_changed(self.monitors.layout)
        self.fill_tray()
        if self.window is not None:
            self.window.fill()

    # ----- folders

    def folder(self) -> Path:
        return self._folder(self.settings.folder, GLib.UserDirectory.DIRECTORY_PICTURES, "Pictures", "Screenshots")

    def record_folder(self) -> Path:
        return self._folder(self.settings.record_folder, GLib.UserDirectory.DIRECTORY_VIDEOS, "Videos", "Recordings")

    @staticmethod
    def _folder(chosen, kind, fallback, inside) -> Path:
        if chosen:
            return Path(chosen)
        return Path(GLib.get_user_special_dir(kind) or Path.home() / fallback) / inside

    # ----- asking for something

    def key_pressed(self):
        """The shortcut. During a recording it means: stop."""
        if self.recorder.busy:
            self.recorder.stop()
        else:
            self.take({options.AREA: "area", options.POINTER: "pointer", options.DEFAULT: "default",
                       options.ALL: "all"}[self.settings.key_action])

    def from_window(self, what):
        """From a button in our own window, which should not be in the picture."""
        self.reopen = True
        hide_for_shot(self.window)
        GLib.timeout_add(320, lambda: ((self.record("") if what == "record" else self.take(
            "all" if what == "all" else what)), GLib.SOURCE_REMOVE)[1])

    def from_editor(self, what):
        """From a Mark up window: none of our windows is in the picture. Once, also for two quick clicks."""
        if self.hidden or self.wait or self.overlay is not None or self.capture is not None or self.recorder.busy:
            return
        from .editor import Editor
        self.hidden = [w for w in self.get_windows() if isinstance(w, Editor) and w.get_visible()]
        for window in self.hidden:
            hide_for_shot(window)
        if self.window is not None and self.window.get_visible():
            self.reopen = True
            hide_for_shot(self.window)
        GLib.timeout_add(320, lambda: (self.take(what), GLib.SOURCE_REMOVE)[1])

    def tidy_up(self):
        if not self.tidying:
            def tidy():
                self.tidying = 0
                return give_back_memory()
            self.tidying = GLib.timeout_add_seconds(2, tidy)

    def window_back(self):
        self.tidy_up()
        if self.revoked:
            self.revoked = False
            self.tell("silent", "Shots have GNOME's flash and sound again", "GNOME does not know the permission for silent shots any more.",
                      [("Ask GNOME again", "app.ask-silent", None)], "app.ask-silent")
        if self.reopen:
            self.reopen = False
            if self.window is not None:
                self.window.set_visible(True)
                self.window.present()
        hidden, self.hidden = self.hidden, []
        for window in hidden:  # as they were, marks and all; a new Mark up window opens in front of them
            window.set_visible(True)

    def ask_silent(self):
        """Openly, with our explanation first."""
        self.withdraw_notification("silent")
        if self.recorder.busy or self.recorder.is_remembered() or self.recorder.asking:
            return

        def answered(right):
            self.tell("silent", "From now on there is no flash and no sound" if right else "Shots keep GNOME's flash and sound",
                      "" if right else "GNOME did not share every monitor.")
            if self.window is not None:
                self.window.fill()
        self.recorder.ask_permission(answered)

    def take(self, what: str):
        """`what`: area, monitor (choose one), all, pointer, default, text, again, ruler, or monitor:2."""
        trace(f"asked {what}")
        if self.leaving:
            return
        if self.overlay is not None and not self.overlay.is_active():
            self.overlay.cancel()  # it is somewhere behind, for example under the Activities overview
        if self.overlay is not None or self.capture is not None:
            return
        if what == "again" and self._same_area() is None:
            return
        if self.wait:  # pressed again while waiting: now
            what = self.waiting_for
            self._stop_waiting()
            self.waited = True
        elif self.settings.delay and what != "ruler":
            self.waiting_for = what
            seconds = self.settings.delay
            key = self.shortcut.current() if self.shortcut is not None else ""
            self.tell("shot", f"Screenshot in {seconds} seconds", f"Press {shortcuts.shown(key)} to take it now." if key else "",
                      [("Cancel", "app.cancel-wait", None)])
            # Gone before the shot, or the message would be in it.
            self.wait = GLib.timeout_add(seconds * 1000 - 900, self._almost)
            return
        else:
            self.waited = False
        self._capture(what)

    def _almost(self):
        self.withdraw_notification("shot")
        self.wait = GLib.timeout_add(900, self._waited)
        return GLib.SOURCE_REMOVE

    def _waited(self):
        self.wait = 0
        self.waited = True
        self._capture(self.waiting_for)
        return GLib.SOURCE_REMOVE

    def _stop_waiting(self):
        if self.wait:
            GLib.source_remove(self.wait)
            self.wait = 0
        self.withdraw_notification("shot")

    def cancel_wait(self):
        self._stop_waiting()
        self.window_back()

    def record(self, what: str, outside=False):
        """`what`: "" (choose on the screen), area, choose-monitor, monitor:2, all, again, or stop. `outside`: see
        `Recorder.start`. What is chosen on the screen was chosen by somebody who sits here."""
        if self.leaving:
            return
        if what == "stop" or self.recorder.busy:
            self.recorder.stop()
        elif self.overlay is None and self.capture is None:
            self.waited = False
            layout = self.monitors.layout
            if what == "all":
                self.recorder.start(layout, layout.whole(self.settings.included(layout)), self.settings.countdown(False), outside)
            elif what.startswith("monitor:"):
                monitor = self._numbered(what)
                if monitor is not None:
                    self.recorder.start(layout, layout.whole([monitor]), self.settings.countdown(False), outside)
            elif what == "again":
                area = self._same_area()
                if area is not None:
                    self.recorder.start(layout, area, self.settings.countdown(False), outside)
            else:
                self._capture("monitor" if what == "choose-monitor" else "area", recording=True)

    def _same_area(self):
        """The area from last time, or None after saying why there is none."""
        layout = self.monitors.layout
        area, why = self.areas.find(layout, self.settings.included(layout))
        if area is None:
            self.tell("shot", "Nothing was taken", why)
            self.window_back()
        return area

    def _numbered(self, what):
        layout, number = self.monitors.layout, what.partition(":")[2]
        monitor = layout.by_number(int(number)) if number.isdecimal() else None
        if monitor is None:
            count = len(layout.monitors)
            self.tell("shot", f"There is no monitor {number}",
                      "Only one monitor is connected." if count == 1 else f"The monitors are numbered 1 to {count}.")
            self.window_back()
        return monitor

    # ----- the picture of the desktop

    def _capture(self, what: str, recording=False, tries=2, silent=True):
        layout = self.monitors.layout
        if what.startswith("monitor:") and self._numbered(what) is None:
            return
        if self.menu_open:  # the menu of our own icon is never in a picture
            self.capture = GLib.timeout_add(MENU_GONE, lambda: (setattr(self, "capture", None), self._capture(
                what, recording), GLib.SOURCE_REMOVE)[2])
            return
        if time.monotonic() - self.thawed < 0.3:
            self.capture = GLib.timeout_add(300, lambda: (setattr(self, "capture", None), self._capture(
                what, recording, tries, silent), GLib.SOURCE_REMOVE)[2])
            return
        if time.monotonic() - self.told < BANNER:  # our own message about the last shot would be in this one
            self.told = -60.0
            for key in ("shot", "recording", "silent", "left"):
                self.withdraw_notification(key)
            if self.passing is not None:
                self.passing.close()
            self.capture = GLib.timeout_add(300, lambda: (setattr(self, "capture", None), self._capture(what, recording),
                                                          GLib.SOURCE_REMOVE)[2])
            return
        on_screen = what in ("area", "monitor", "text", "ruler")

        def prepare(picture):  # in the background, so the pictures for the screens are ready to be shown
            layout.picture_scale(picture.size)
            shown = {}
            if on_screen:
                for monitor in self.settings.included(layout):
                    shown[monitor] = overlay.texture(pixels.cut(picture, layout.shot(layout.whole([monitor]), picture.size)))
            return picture, shown

        def ready(value):
            trace("captured")
            again = self.overlay is not None  # the first picture turned out to belong to another program
            if again:
                self.overlay.close()
                self.overlay = None
            self.capture = None
            if layout != self.monitors.layout:
                failed("error", "The monitors changed at that moment. Please try again.")
            elif on_screen:
                self._open_overlay(layout, *value, what, recording)
            else:
                self._direct(layout, value[0], what)

        def failed(kind, text):
            self.capture = None
            if kind in ("unavailable", "revoked"):  # the silent way; GNOME's own always works
                trace(f"not silent: {text}")
                self.revoked |= kind == "revoked"
                self._capture(what, recording, tries, silent=False)
                return
            if kind == "busy" and tries:
                self._capture(what, recording, tries - 1, silent)
                return
            if kind == "refused" and screenshots_permission() == "yes":
                kind, text = "error", "GNOME could not take the picture. Is the disk full?"
            if kind == "refused" and screenshots_permission() != "no":
                self._first_time(what, recording)
                return
            if kind != "cancelled":
                self.tell("shot", "No screenshot was taken", PERMISSION_HELP if kind == "refused" else text)
            self.window_back()
        if silent and self.settings.silent and not WINDOWS and self.recorder.is_remembered():
            from .stream import StreamCapture
            self.capture = StreamCapture(layout, self.recorder.token, self.settings.shot_pointer, prepare, ready, failed)
        else:
            self.capture = Capture(prepare, ready, failed)

    def _first_time(self, what, recording):
        """GNOME has to ask before the first picture, and it does that only for a program whose window is in front.
        So here is one. The picture that is taken with the answer has these windows in it and is thrown away."""
        def done(kind, text=""):
            self.capture = None
            explain.destroy()
            if kind == "":
                self.capture = GLib.timeout_add(500, again)
            else:
                self.tell("shot", "No screenshot was taken", text or PERMISSION_HELP)
                self.window_back()

        def again():
            self.capture = None
            self._capture(what, recording)
            return GLib.SOURCE_REMOVE

        def go():
            self.capture = Capture(lambda picture: None, lambda _nothing: done(""), done)
        explain = Explain(self, "screenshutter-area-symbolic", "GNOME will ask you once",
                          "It wants to know whether ScreenShutter may take pictures of the screen.\n"
                          "Click <b>Allow</b>. After that the key works at once, without a question.", go, self.window_back)

    def _open_overlay(self, layout, picture, shown, what, recording):
        def picked(selection, purpose, by_hand):
            self.overlay, self.thawed = None, time.monotonic()
            if by_hand:
                self.areas.remember(layout, selection)
                if self.window is not None:
                    self.window.show_area(selection)
                self.fill_tray()
            if purpose == overlay.RECORD:
                self.recorder.start(layout, selection, self.settings.countdown(self.waited))
            elif purpose == overlay.READ:
                self.read_text(pixels.cut(picture, layout.shot(selection, picture.size)))
                self.window_back()
            else:
                self._deliver(pixels.cut(picture, layout.shot(selection, picture.size)))

        def cancelled():
            self.overlay, self.thawed = None, time.monotonic()
            trace("cancelled")
            self.window_back()
        self.overlay = Overlay(self, layout, self.settings, picture, shown, self.monitors,
                               mode={"monitor": overlay.MONITOR, "ruler": overlay.RULER, "text": overlay.TEXT}.get(
                                   what, overlay.AREA),
                               recording=recording, can_record=True,
                               remembered=self.areas.find(layout, self.settings.included(layout))[0], picked=picked,
                               cancelled=cancelled, painted=lambda: trace("overlay"),
                               settings_changed=self.settings_changed)

    def _direct(self, layout, picture, what):
        def deliver(monitors, note=""):
            self._deliver(pixels.cut(picture, layout.shot(layout.whole(monitors), picture.size)), note)
        if what == "all":
            deliver(self.settings.included(layout))
        elif what == "again":
            area = self._same_area()
            if area is not None:
                self._deliver(pixels.cut(picture, layout.shot(area, picture.size)))
        elif what == "pointer" and WINDOWS:
            deliver([self.monitors.under_pointer() or self.settings.default(layout)])
        elif what == "pointer":
            PointerFinder(self, layout, self.monitors,
                          {m: pixels.cut(picture, layout.shot(layout.whole([m]), picture.size)) for m in layout.monitors},
                          lambda monitor: deliver([monitor or self.settings.default(layout)]))
        elif what == "default":
            missing = self.settings.default_is_missing(layout)
            monitor = self.settings.default(layout)
            deliver([monitor], f"Your default monitor is not connected, so this is {monitor.name}." if missing else "")
        else:
            monitor = self._numbered(what)
            if monitor is not None:
                deliver([monitor])

    # ----- what happens with a shot

    def _deliver(self, image, note=""):
        trace(f"picked {image.width}x{image.height}")
        after = self.settings.after
        self._keep(None if after == options.MARK_UP else image, None)
        if after == options.MARK_UP:
            self.window_back()  # first, so that the editor opens in front of it
            # The editor copies it once it has the focus. That is no Copy: closing it still asks about the picture.
            self._editor(image, None, handled=False, copy=self.settings.copy_always)
            return
        if self.settings.copies():
            self.clipboard.put(image, lambda ok: self._copied(ok, image, after, note))
        else:
            self._copied(None, image, after, note)

    def _copied(self, copied, image, after, note):
        """`copied`: None when that was not asked for."""
        trace(f"copied {copied}")
        if after == options.COPY:
            self._tell_shot(None, copied, "", note)
            self.window_back()
            return
        folder, name = self.folder(), naming.stem(datetime.now())

        def done(path, error):
            trace(f"saved {path}")
            self._keep(image, path)
            self._tell_shot(path, copied, f"{getattr(error, 'strerror', None) or error}: {folder}" if error else "", note)
            self.window_back()
        self.in_background(lambda: naming.write_new(folder, name, pixels.png(image)), done)

    def _keep(self, image, path):
        """For "Mark up" in the message. Not for ever: a picture of all monitors is 50 MB."""
        if self.keeping:
            GLib.source_remove(self.keeping)
            self.keeping = 0
        self.last = (image, path)
        if image is not None:
            self.keeping = GLib.timeout_add_seconds(KEEP_PICTURE, self._let_go)

    def _let_go(self):
        self.keeping = 0
        path = self.last[1]
        self.last = (None, path)
        if path is None:
            self.withdraw_notification("shot")  # it was only copied, so there is nothing left to mark up
        self.tidy_up()
        return GLib.SOURCE_REMOVE

    def _tell_shot(self, path, copied, problem, note):
        """Without the picture: GNOME would keep it on the disk, also after the shot was deleted or never saved."""
        title = shot_title(copied, None if path is None and not problem else path is not None)
        text = [note, problem, path.name if path else ""]
        buttons = [("Mark up", "app.mark-up", None)]
        if path is not None:
            buttons.append(("Show in folder", "app.show", str(path)))
        self.tell("shot", title, "\n".join(line for line in text if line), buttons, "app.mark-up")

    def tell(self, key, title, text="", buttons=(), default="app.main", value=None, quiet=False):
        self.told = time.monotonic()
        self.tidy_up()
        if WINDOWS:
            try:
                self.notices.show(key, title, text, buttons, default, value)
            except OSError as error:
                trace(f"message not shown: {error}")
            return
        note = Gio.Notification.new(title)
        if text:
            note.set_body(text)
        for name, action, argument in buttons:
            note.add_button_with_target(name, action, GLib.Variant("s", argument) if argument is not None else None)
        note.set_default_action_and_target(default, GLib.Variant("s", value) if value is not None else None)
        if quiet:
            note.set_priority(Gio.NotificationPriority.LOW)
        self.send_notification(key, note)

    def withdraw_notification(self, key):
        if WINDOWS:
            try:
                self.notices.withdraw(key)
            except OSError as error:
                trace(f"message not withdrawn: {error}")
        else:
            Adw.Application.withdraw_notification(self, key)

    # ----- text and codes in a picture

    def read_text(self, image, say=None, parent=None):
        """Copies the text in a picture (or in what `image()` makes). A code is only shown. `say(text)` tells it in a
        window, and returns False when that is closed by now; without one a message does, one that is not kept anywhere.
        What was read is never written down, also not in `trace`."""
        from . import codes, reading

        def work():
            found, text, problem = [], "", ""
            try:
                picture = image() if callable(image) else image
                found = codes.find(picture)
                text = reading.read(codes.without(picture, found))
            except reading.Unavailable as error:
                problem = str(error)
            except Exception as error:  # told, not lost in a thread
                problem = f"The text could not be read: {type(error).__name__}"
            GLib.idle_add(done, found, text, problem)

        def tell(title, text=""):
            if say is None or say(f"{title}: {text}" if text else title) is False:
                if self.passing is None and WINDOWS:
                    from .windows.passing import Passing
                    self.passing = Passing(self.notices)
                elif self.passing is None:
                    from .passing import Passing
                    self.passing = Passing()
                self.passing.show(title, text)
                self.told = time.monotonic()

        def done(found, text, problem):
            trace(f"read {len(text)} letters, {len(found)} codes{', problem' if problem else ''}")
            if found:
                from .found import Found
                window = Found(self, found, self.copy_text, "The text beside it is copied." if text else "")
                if parent is not None and parent.get_visible():  # it may be closed by now
                    window.set_transient_for(parent)
                window.present()
            if text:
                def copied(ok):
                    trace(f"text copied {ok}")
                    if not found:
                        tell("Text copied" if ok else "The text could not be copied", reading.preview(text) if ok else "")
                if found:  # its window has the focus soon, and only then the clipboard can be used
                    GLib.timeout_add(400, lambda: (self.copy_text(text, copied), GLib.SOURCE_REMOVE)[1])
                else:
                    self.copy_text(text, copied)
            elif problem and not found:
                tell("No text was copied", problem)
            elif not found:
                tell("No text was found", "" if say is not None else "Nothing was copied.")
            self.tidy_up()
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def copy_text(self, text, done=lambda ok: None):
        if WINDOWS:
            self.clipboard.text(text, done)
        else:
            self.clipboard.give(handover.text_content(text), done)

    def copy_file(self, path: Path, done=lambda ok: None):
        if WINDOWS:
            self.clipboard.file(path, done)
        else:
            self.clipboard.give(handover.file_content(path), done)

    # ----- marking up, and files

    def mark_up(self):
        self.withdraw_notification("shot")
        image, path = self.last
        if image is not None:
            self._editor(image, path, handled=True)
        elif path is not None:
            self.open_picture(path)

    def edit(self, image, path: Path):
        self._editor(image, path, handled=True)

    def open_picture(self, path: Path):
        def work():
            try:
                image, problem = pixels.load_bytes(pixels.read(path)), ""
            except (OSError, ValueError, MemoryError) as error:
                image, problem = None, getattr(error, "strerror", None) or str(error) or "There is not enough memory."
            GLib.idle_add(done, image, problem)

        def done(image, problem):
            if image is not None:
                self.edit(image, path)
            else:
                self.tell("shot", "The picture could not be opened", f"{path.name}: {problem}")
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def _editor(self, image, path, handled, copy=False):
        from .editor import Editor
        Editor(self, image, path, handled, copy).present()
        trace("editor")

    def save_marked(self, image, original):
        folder = original.parent if original is not None and original.parent.is_dir() else self.folder()
        name = naming.marked_stem(original) if original is not None else naming.stem(datetime.now())
        return naming.write_new(folder, name, pixels.png(image))

    def _token(self) -> str:
        return handover.launch().get_startup_notify_id(None, []) or ""

    def show_file(self, path: Path):
        """In the file manager, with the file selected."""
        if not path.exists():
            self.tell("shot", "The file is not there any more", path.name)
            return
        if WINDOWS:
            from .windows.files import show
            if not show(path):
                self.open_folder(path.parent)
            return
        Gio.bus_get_sync(Gio.BusType.SESSION).call(
            "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1", "ShowItems",
            GLib.Variant("(ass)", ([path.as_uri()], self._token())), None, Gio.DBusCallFlags.NONE, 10000, None,
            self._shown, path)

    def _shown(self, bus, result, path):
        try:
            bus.call_finish(result)
        except GLib.Error:
            self.open_folder(path.parent)  # no file manager that can do it

    def open_folder(self, folder: Path | None = None):
        folder = folder or self.folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            self._launch(folder)
        except (OSError, GLib.Error) as error:
            self.tell("shot", "The folder could not be opened", str(getattr(error, "message", error)))

    def play(self, path: Path):
        if not recents.video_kind(path):
            self.tell("recording", "The video could not be opened", f"{path.name} is not there, or not a video.")
            return
        try:
            self._launch(path)
        except (OSError, GLib.Error) as error:
            self.tell("recording", "The video could not be opened", str(getattr(error, "message", error)))

    @staticmethod
    def _launch(path: Path):
        if WINDOWS:
            from .windows.files import launch
            launch(path)
        else:
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), handover.launch())

    def thumbnail(self, path: Path, video: bool, size):
        """(picture for the main window, length in seconds). Runs in the background."""
        try:
            if video:
                from .recorder import first_frame
                image, seconds = first_frame(path)
            else:
                image, seconds = pixels.thumbnail(pixels.read(path), size), 0
            if image is None:
                return None, seconds
            return overlay.texture(pixels.fitted(image, size).convert("RGBA")), seconds
        except (OSError, ValueError, MemoryError, GLib.Error):
            return None, 0
