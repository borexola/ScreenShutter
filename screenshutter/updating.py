"""The update check while the program runs: once shortly after the start, then about once a day. Nothing at all when
"Check for updates" is off. A newer version gets one message and a quiet mark in the window and the tray menu."""
from __future__ import annotations

import sys
import time

from gi.repository import Adw, Gio, GLib, Gtk

from . import APP_NAME, updates
from .settings import state_dir

if sys.platform == "win32":
    from . import update_windows as system
else:
    from . import update_gnome as system


class Updater:
    def __init__(self, app, trace):
        self.app, self.trace = app, trace
        self.file = state_dir() / "updates.json"
        self.memory = updates.Remembered.load(self.file)
        self.found = self.memory.found() if app.settings.check_updates else None
        self.busy = False
        self.timers = []
        # Update and Skip are not actions: other programs on the session bus can start any action. They come only
        # from the dialog, which a click on the message, the banner or the tray entry opens.
        for name, call in (("update-show", self.show), ("update-check", lambda: self.check(by_hand=True)),
                           ("update-later", lambda: app.withdraw_notification("update"))):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, run=call: run())
            app.add_action(action)
        self.switched()

    @property
    def on(self) -> bool:
        return self.app.settings.check_updates

    def switched(self):
        """After a start, and whenever the setting changes."""
        for timer in self.timers:
            GLib.source_remove(timer)
        self.timers = []
        if not self.on:
            self.found = None
            self.app.update_changed()
            return
        first = 3 if updates._test_base() else updates.FIRST
        self.timers = [GLib.timeout_add_seconds(first, self._first), GLib.timeout_add_seconds(3600, self._hourly)]

    def _first(self):
        self.timers = self.timers[1:]
        if self.memory.due(time.time()):
            self.check()
        return GLib.SOURCE_REMOVE

    def _hourly(self):
        if self.memory.due(time.time()):
            self.check()
        return GLib.SOURCE_CONTINUE

    def check(self, by_hand=False):
        if not self.on or self.busy:
            return
        if not by_hand and not Gio.NetworkMonitor.get_default().get_network_available():
            return
        self.busy = True

        def done(result, error):
            self.busy = False
            try:
                self.memory.save(self.file)
            except OSError:
                pass
            if error is not None:
                self.trace(f"update check: {type(error).__name__}")  # never the address or the answer
                if by_hand:
                    self.app.say_in_window(f"Could not check: {getattr(error, 'reason', None) or error}")
                return
            self.trace(f"update check: {result}")
            if not self.on:
                return
            self.found = self.memory.found()
            self.app.update_changed()
            if self.found is not None and self.memory.told != self.found.version:
                self.memory.told = self.found.version
                self.memory.save(self.file)
                self.app.tell("update", f"{APP_NAME} {self.found.version} is out", "See what is new, and update when you like.",
                              [("What's new", "app.update-show", None), ("Not now", "app.update-later", None)], "app.update-show")
            elif by_hand:
                self.app.say_in_window("Asked GitHub again later: it limits how often" if result == "wait" else
                                       f"You have the newest version, {updates.VERSION}" if self.found is None else
                                       f"{APP_NAME} {self.found.version} is out")
        self.app.in_background(lambda: updates.check(self.memory, by_hand=by_hand), done)

    def show(self):
        """What's new, with Update, Not now and Skip this version."""
        if self.found is None:
            return
        parent = self.app.show_window_for_update()
        dialog = Adw.AlertDialog(heading=f"{APP_NAME} {self.found.version} is out")
        notes = Gtk.Label(label=self.found.notes or "No notes came with it.", use_markup=False, wrap=True, xalign=0, selectable=False,
                          valign=Gtk.Align.START)
        dialog.set_extra_child(Gtk.ScrolledWindow(child=notes, min_content_height=160, max_content_height=360,
                                                  propagate_natural_height=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        for name, text in (("skip", "Skip this version"), ("later", "Not now"), ("update", "Update")):
            dialog.add_response(name, text)
        dialog.set_response_appearance("update", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("update")
        dialog.set_close_response("later")
        dialog.connect("response", lambda _d, answer: {"skip": self.skip, "update": self.go}.get(answer, lambda: None)())
        dialog.present(parent)

    def skip(self):
        if self.found is not None:
            self.memory.skipped = self.found.version
            self.memory.save(self.file)
            self.found = None
            self.app.update_changed()

    def go(self):
        """Only after a click. The package or installer is checked against its checksum first."""
        release = self.found
        if release is None or self.busy:
            return
        kind = system.kind()
        if kind == "own":
            system.open_page(release.page)
            return
        self.busy = True
        self.app.say_in_window(f"Downloading {APP_NAME} {release.version} …")

        def done(path, error):
            self.busy = False
            if error is not None:
                self.trace(f"update download: {type(error).__name__}")
                self.app.tell("update", "Not updated", str(error) if isinstance(error, (updates.Refused, OSError))
                              else "The download did not work. Nothing was changed.")
                return
            try:
                system.install(path)
            except OSError as problem:
                self.app.tell("update", "Not updated", str(problem))
                return
            if getattr(system, "QUIT_AFTER", False):  # Windows: the installer replaces the running files
                self.app.ask_to_leave()
        folder = Gio.File.new_for_path(GLib.get_user_cache_dir()).get_path()
        from pathlib import Path
        self.app.in_background(lambda: updates.download(release, kind, Path(folder) / "screenshutter" / "updates"), done)
