"""Runs a recording from the first question to the finished file."""
from __future__ import annotations

import os
import re
import shutil
import stat
import threading
import time
from datetime import datetime
from pathlib import Path

from gi.repository import GLib

from . import naming
from . import recording as rules
from . import settings as options
from .asking import Explain
from .countdown import Countdown
from .recording import State
from .system import DESKTOP, WINDOWS, Share, Token

SETTLE = 350  # milliseconds for our own windows to disappear before the first picture is kept
STALLED = 4  # seconds without a new picture
NOTICE = 3  # seconds, at least, when something else than our own windows and menu starts a recording
FADED = 700  # milliseconds for a message at the top of the screen to disappear
HELD = 60  # seconds: a menu that stays open longer than that must not cost more of the recording


def first_frame(path):
    from .video import first_frame as read
    return read(path)


class Recorder:
    def __init__(self, app):
        self.app = app
        self.progress = rules.Progress(time.monotonic)
        self.token = Token(options.config_dir() / "share-token")
        self.note = options.state_dir() / "recording.json"
        self.what = ""
        self.share = self.video = self.countdown = self.raw = self.explaining = None
        self.ticker = self.disk_ticker = self.round = 0
        self.reason = ""
        self.fd = -1  # of the sharing; GStreamer uses copies of it
        self.held = 0.0  # since when the picture stands still because our own menu is open
        self.converting: set = set()
        self.recorded: tuple = ()
        self.asking = False  # for the permission only
        self.outside = False  # not started by our own windows or menu

    @property
    def settings(self):
        return self.app.settings

    @property
    def busy(self) -> bool:
        return self.progress.state != State.IDLE

    def is_remembered(self) -> bool:
        return bool(self.token.read())

    def forget(self):
        self.token.forget()

    def busy_files(self) -> set:
        """Not shown under Recent yet."""
        return self.converting | ({self.raw} if self.raw else set())

    def _close_fd(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def _go(self, state: State) -> bool:
        if not self.progress.go(state):
            return False
        from .app import trace
        trace(f"recorder {state.value}")
        if state != State.RECORDING:
            self.held = 0.0
        if state == State.IDLE:
            self._close_fd()
        self.app.fill_tray()
        self.app.show_busy()
        if self.app.window is not None:
            self.app.window.show_recording()
        return True

    # ----- before it starts

    def start(self, layout, selection, countdown: int, outside=False):
        """`outside`: a command or another program asked for it. Nobody should be recorded without noticing, so then
        there is always a countdown, and a message that says so and can stop it."""
        if self.busy:
            return
        self.outside = outside
        if outside:
            countdown = max(NOTICE, countdown)
        try:
            self.plan = rules.plan(layout, selection)
        except rules.TooSmall as error:
            self._refuse("Not recorded", str(error))
            return
        self.layout, self.selection, self.seconds = layout, selection, countdown
        self.recorded = tuple(item.monitor for item in self.plan.inputs)
        numbers = [str(layout.number(m)) for m in self.recorded]
        whole = layout.whole(self.recorded).box == selection.box
        self.what = ("monitor " if len(numbers) == 1 else "monitors ") + " and ".join(numbers) if whole else \
            "an area of {} × {}".format(*self.plan.size)
        folder = self.app.record_folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(folder).free
        except OSError as error:
            self._refuse("Not recorded", f"{error.strerror}: {folder}")
            return
        if not rules.room_to_start(free):
            self._refuse("Not recorded: the disk is almost full", f"{free // rules.MIB} MB are free in {folder}. "
                         f"At least {rules.SPACE_TO_START // rules.MIB} MB are needed.")
            return
        self.folder, self.reason = folder, ""
        self.round += 1  # answers from threads of an earlier try are ignored
        self._go(State.ASKING)
        round_ = self.round
        sound = self.settings.record_computer or self.settings.record_microphone

        def look():  # the first time ever this takes seconds, while GStreamer looks through its parts
            from .video import missing_packages
            GLib.idle_add(self._looked, missing_packages(sound), round_)
        threading.Thread(target=look, daemon=True).start()

    def _looked(self, gone, round_):
        if self.progress.state != State.ASKING or round_ != self.round:
            return GLib.SOURCE_REMOVE
        if gone:
            self.app.tell("recording", "Not recorded: something is not installed", "Please install ScreenShutter again. Missing: "
                          + ", ".join(gone) if WINDOWS else "sudo apt install " + " ".join(gone))
            self._give_up()
        elif self.is_remembered():
            self._ask()
        else:
            self._explain()
        return GLib.SOURCE_REMOVE

    def _refuse(self, title, text):
        self.app.tell("recording", title, text)
        self.app.window_back()

    def ask_permission(self, answered):
        """Only the question, without a recording. `answered(right)`: every monitor may be shown, and it is remembered."""
        layout, state = self.app.monitors.layout, {}
        self.asking = True

        def answer(right):
            self.asking = False
            answered(right)

        def shared(streams, fd):
            os.close(fd)
            state["share"].close()
            right = not rules.missing(layout.monitors, rules.match_streams(layout, streams)) and self.is_remembered()
            if not right:
                self.token.forget()
            answer(right)

        def go():
            explain.destroy()
            GLib.timeout_add(250, ask)

        def ask():
            state["share"] = Share(self.token, False, shared, lambda *_: answer(False), lambda: None)
            return GLib.SOURCE_REMOVE
        explain = self._explanation(layout, "After that, there are no more questions. Only what you pick in ScreenShutter is "
                                    "taken.", go, lambda: answer(False))

    def _explanation(self, layout, after, go, cancelled):
        """GNOME's window does not say which boxes to tick for not being asked every time."""
        return Explain(
            self.app, "screenshutter-record-symbolic", "GNOME will ask you once",
            ("Click <b>every monitor</b> in the next window" if len(layout.monitors) > 1 else
             "Click <b>your monitor</b> in the next window")
            + ", leave <b>Remember this selection</b> ticked, and click <b>Share</b>.\n\n" + after, go, cancelled)

    def _explain(self):
        def go():
            self.explaining.destroy()
            self.explaining = None
            GLib.timeout_add(250, lambda: (self._ask(), GLib.SOURCE_REMOVE)[1])
        self.explaining = self._explanation(
            self.layout, "After that, recording starts without a question. Only what you pick in ScreenShutter is recorded.",
            go, self._explained_away)

    def _explained_away(self):
        self.explaining = None
        if self.progress.state == State.ASKING:
            self._give_up()

    def _ask(self):
        if self.progress.state == State.ASKING:
            self.share = Share(self.token, self.settings.record_pointer, self._shared, self._not_shared,
                               lambda: self.stop("It was ended with GNOME's own sharing button."))

    def _not_shared(self, kind, text):
        self.share = None
        if kind != "cancelled":
            self.app.tell("recording", "Not recorded", text)
        self._give_up()

    def _give_up(self):
        """Back to the start, with nothing recorded."""
        if self.countdown is not None:
            self.countdown.close()
            self.countdown = None
        self._quiet()
        if self.video is not None:
            self.video.close()
            self.video = None
        if self.share is not None:
            self.share.close()
            self.share = None
        if self.raw is not None:
            self.raw.unlink(missing_ok=True)  # reserved by us, nothing in it
            self.raw = None
            self.note.unlink(missing_ok=True)
        self._go(State.IDLE)
        self.app.window_back()

    def _shared(self, streams, fd):
        if self.progress.state != State.ASKING:
            os.close(fd)
            return
        self.fd = fd
        nodes = rules.match_streams(self.layout, streams)
        gone = rules.missing(self.recorded, nodes)
        if gone:
            self.token.forget()  # remembering this answer would fail the same way every time
            names = " and ".join(f"{self.layout.number(m)} ({m.name})" for m in gone)
            self.app.tell("recording", "Not recorded", f"Monitor {names} was not ticked in GNOME's window. "
                          "Try again and tick every monitor.")
            self._give_up()
            return
        self.nodes = nodes
        seconds = self.seconds
        self.fps = self.settings.record_fps
        self.counted = not seconds
        self.encoder = None
        self.refused: list = []
        if seconds:
            self._go(State.COUNTDOWN)
            self.countdown = Countdown(self.app, seconds, self._counted)
            if self.outside:
                self.app.tell("starting", f"Recording {self.what} in {seconds} seconds", "A command or another program asked for it.",
                              [("Cancel", "app.stop", None)])
        self._find_encoder()

    def _find_encoder(self):
        from .video import pick_encoder
        size, fps, skip, round_ = self.plan.size, self.fps, tuple(self.refused), self.round

        def work():
            found = pick_encoder(size, fps, skip)
            GLib.idle_add(self._encoder_found, found, round_)
        threading.Thread(target=work, daemon=True).start()

    def _encoder_found(self, encoder, round_):
        if self.progress.state not in (State.ASKING, State.COUNTDOWN) or round_ != self.round:
            return GLib.SOURCE_REMOVE
        if encoder is None:
            self.app.tell("recording", "Not recorded", "No video encoder works for {} × {}.".format(*self.plan.size))
            self._give_up()
            return GLib.SOURCE_REMOVE
        from .video import Video
        self.encoder = encoder
        from .app import trace
        trace(f"encoder {encoder[0]}")
        if self.raw is None:
            name = naming.stem(datetime.now(), "Recording")
            try:
                self.raw = naming.reserve(self.folder, name, ".mkv", ".mp4")
                options.write_json(self.note, {"raw": str(self.raw)})
            except OSError as error:
                self.app.tell("recording", "Not recorded", f"{error.strerror}: {self.folder}")
                self._give_up()
                return GLib.SOURCE_REMOVE
        self.video = Video(self.plan, self.nodes, self.fd, self.fps, encoder, self.raw, self.settings.record_computer,
                           self.settings.record_microphone, self._problem, self.settings.record_pointer)
        self.video.start()
        self.warm = time.monotonic()
        GLib.timeout_add(30, self._begin)
        return GLib.SOURCE_REMOVE

    def _counted(self):
        self.countdown = None
        self._quiet()
        # Our own windows need a moment to be gone from the screen.
        GLib.timeout_add(FADED if self.outside else SETTLE, lambda: (setattr(self, "counted", True), GLib.SOURCE_REMOVE)[1])

    def _quiet(self):
        """The message about the start would be in the recording."""
        if self.outside:
            self.app.withdraw_notification("starting")

    def _begin(self):
        """Opens the recording when the count is over and every monitor is delivering."""
        if self.video is None or self.progress.state not in (State.ASKING, State.COUNTDOWN):
            return GLib.SOURCE_REMOVE
        if not (self.counted and self.video.ready):
            if time.monotonic() - self.warm > 20:
                self.app.tell("recording", "Not recorded", f"{DESKTOP} did not deliver a picture of the screen.")
                self._give_up()
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE
        if not self.seconds and time.monotonic() - self.warm < SETTLE / 1000:
            return GLib.SOURCE_CONTINUE
        self.video.go_on()
        self._go(State.RECORDING)
        self.seen, self.seen_at = 0, time.monotonic()
        self.ticker = GLib.timeout_add(500, self._tick)
        self.disk_ticker = GLib.timeout_add_seconds(2, self._look_at_disk)
        return GLib.SOURCE_REMOVE

    # ----- while it runs

    def menu_open(self, is_open: bool):
        """The menu of our icon would be in the recording. So while it is open nothing is recorded, when the monitor with
        the top bar is part of it."""
        if self.progress.state != State.RECORDING:
            return
        if is_open and any(monitor.primary for monitor in self.recorded):
            self.video.pause()
            self.progress.hold(True)
            self.held = time.monotonic()
        elif not is_open and self.held:
            GLib.timeout_add(250, self._let_go)  # it fades away

    def _let_go(self):
        if self.held and self.progress.state == State.RECORDING and not self.app.menu_open:
            self.held = 0.0
            self.video.go_on()
            self.progress.hold(False)
        return GLib.SOURCE_REMOVE

    def _tick(self):
        if not self.progress.active:
            self.ticker = 0
            return GLib.SOURCE_REMOVE
        if self.held and time.monotonic() - self.held > HELD:
            self.app.menu_open = False
            self._let_go()
        if self.held or self.progress.state == State.PAUSED or self.video.frames != self.seen:
            self.seen, self.seen_at = self.video.frames, time.monotonic()
        elif time.monotonic() - self.seen_at > STALLED:  # never look as if it records when it does not
            self.ticker = 0
            self.stop("No more pictures came from the screen, so it was stopped.")
            return GLib.SOURCE_REMOVE
        self.app.fill_tray()
        return GLib.SOURCE_CONTINUE

    def _look_at_disk(self):
        if not self.progress.active:
            self.disk_ticker = 0
            return GLib.SOURCE_REMOVE
        try:
            free = shutil.disk_usage(self.folder).free
        except OSError:
            free = 0
        if not rules.room_to_go_on(free):
            self.stop("The disk is almost full, so it was stopped and saved.")
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def monitors_changed(self, layout):
        """Unplugged, moved or turned: the picture would no longer be what was picked."""
        if self.busy and self.progress.state != State.FINISHING:
            here = {m.connector: m for m in layout.monitors}
            for monitor in self.recorded:
                now = here.get(monitor.connector)
                if now is None or (now.rect, now.scale) != (monitor.rect, monitor.scale):
                    self.stop(f"{monitor.name} was " + ("disconnected" if now is None else "changed")
                              + (", so it was stopped and saved." if self.progress.active else "."))
                    return

    def toggle_pause(self):
        if self.progress.state == State.RECORDING:
            self.video.pause()
            self._go(State.PAUSED)
        elif self.progress.state == State.PAUSED:
            self.video.go_on()
            self._go(State.RECORDING)

    def _problem(self, text, connector):
        """Something broke. Before the start another encoder is tried; later, what there is is saved."""
        if self.progress.state in (State.ASKING, State.COUNTDOWN):
            self.video.close()
            self.video = None
            self.refused.append(self.encoder[0])
            if connector or len(self.refused) > 3:
                self.app.tell("recording", "Not recorded", text)
                self._give_up()
            else:
                self._find_encoder()
        else:
            self.stop("The picture of a monitor stopped coming, so it was stopped and saved." if connector
                      else f"It was stopped and saved: {text}")

    # ----- the end

    def stop(self, reason=""):
        if self.progress.state in (State.ASKING, State.COUNTDOWN):
            if self.explaining is not None:
                self.explaining.close()  # gives up
            if self.busy:
                self._give_up()
        elif self.progress.active:
            self.reason = reason
            self.video.finish(self._closed)  # first of all: nothing else may get in the way of saving
            self._go(State.FINISHING)

    def _closed(self):
        """The raw file is complete. GNOME's sharing sign can go; the MP4 is made in the background."""
        self.video = None
        if self.share is not None:
            self.share.close()
            self.share = None
        raw, self.raw = self.raw, None
        self._convert(raw, self.reason)
        self._go(State.IDLE)
        self.app.window_back()

    def _convert(self, raw: Path, reason: str, finished_late=False):
        self.converting.add(raw)
        self.app.show_busy()

        def work():
            path, problem = make_mp4(raw, self.note)
            GLib.idle_add(done, path, problem)

        def done(path, problem):
            from .app import trace
            self.converting.discard(raw)
            if not self.converting and self.raw is None:
                self._forget_note()
            self.app.show_busy()
            if path is None:
                trace("recording lost")
                self.app.tell("recording", "The recording is not there any more", f"{raw.name} was moved or deleted before it was finished.")
                return GLib.SOURCE_REMOVE
            if problem:
                trace(f"stays raw: {problem}")
            trace(f"recorded {path}")
            title = "Recording saved" if not finished_late else "A recording that was cut short is saved"
            text = "\n".join(line for line in (reason, problem, path.name) if line)
            self.app.tell("recording", title, text, [("Play", "app.play", str(path)),
                                                     ("Show in folder", "app.show", str(path))], "app.play", str(path))
            if self.app.window is not None:
                self.app.window.fill_recent()
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def _forget_note(self):
        try:
            self.note.unlink(missing_ok=True)
        except OSError:
            pass

    def finish_leftovers(self):
        """The program or the PC stopped in the middle of a recording: finish that file now."""
        note = options.read_json(self.note)
        raw = left_over(note, self.app.record_folder())
        if raw is None:
            self._forget_note()
            return
        try:
            if not raw.parent.is_dir():
                return  # its disk is not there; perhaps next time
            if not raw.exists() and not raw.is_symlink():
                self._forget_note()
            elif not stat.S_ISREG(raw.lstat().st_mode):
                self._forget_note()
            elif not raw.stat().st_size:
                raw.unlink()  # reserved by us, nothing in it
                self._forget_note()
            else:
                half = raw.with_suffix(".mp4")
                if note.get("mp4") == str(half) and not half.is_symlink():
                    half.unlink(missing_ok=True)  # an MP4 that was not finished; the raw file has everything
                self._convert(raw, "", finished_late=True)
        except OSError:
            pass  # not readable now; the note stays for the next start


def left_over(note, folder: Path) -> Path | None:
    """The raw file that a note speaks of. What a damaged note says could be any file, and it would be deleted in the
    end, so only a name that we give, in the folder for recordings, counts."""
    raw = Path(options.clean(note.get("raw"))) if isinstance(note, dict) else Path()
    ours = re.fullmatch(r"Recording \d{4}-\d\d-\d\d \d\d-\d\d-\d\d( \(\d+\))?\.mkv", raw.name)
    return raw if ours and raw.is_absolute() and raw.parent == folder else None


def make_mp4(raw: Path, note: Path) -> tuple[Path | None, str]:
    """(the file to keep, what to tell), or None when there is nothing left to keep. The raw file goes only after the
    MP4 was read back."""
    target, problem = None, ""
    try:
        if not rules.room_to_convert(shutil.disk_usage(raw.parent).free, raw.stat().st_size):
            return raw, "There is too little room on the disk to make an MP4, so it stays an MKV. It can be played."
        from .video import to_mp4
        target = naming.reserve(raw.parent, raw.stem, ".mp4")
        options.write_json(note, {"raw": str(raw), "mp4": str(target)})
        problem = to_mp4(raw, target)
    except Exception as error:  # told, not lost in a thread: the note has to go in the end
        problem = str(error) or type(error).__name__
    try:
        if not problem:
            raw.unlink(missing_ok=True)
            return target, ""
        if target is not None:
            target.unlink(missing_ok=True)
    except OSError:
        if not problem:
            return target, "The raw file beside it could not be removed."
    return (raw, f"It stays an MKV, which can be played ({problem}).") if raw.exists() else (None, "")
