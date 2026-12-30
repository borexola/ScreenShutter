"""Copy every screenshot (1.3.1): the setting, what a shot does with it, and the Windows clipboard. On Linux and Windows."""
import importlib
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from screenshutter import settings as options

try:
    from gi.repository import GLib

    from screenshutter import app, editor, marks
    from screenshutter.marks import History
except (ImportError, ValueError):
    app = None

needs_gtk = unittest.skipIf(app is None, "GTK is not here")


class Setting(unittest.TestCase):
    def test_on_by_default_also_in_an_older_settings_file(self):
        self.assertTrue(options.Settings().copy_always)
        self.assertTrue(options.Settings.from_dict({"after": "mark-up", "folder": ""}).copy_always)
        self.assertFalse(options.Settings.from_dict({"copy_always": False}).copy_always)
        self.assertTrue(options.Settings.from_dict({"copy_always": "no"}).copy_always, "only a real true or false counts")
        self.assertFalse(options.Settings.from_dict(options.Settings(copy_always=False).to_dict()).copy_always)

    def test_which_shots_are_copied(self):
        for after, switch, copied in ((options.MARK_UP, True, True), (options.MARK_UP, False, False),
                                      (options.SAVE, True, True), (options.SAVE, False, False),
                                      (options.COPY, False, True), (options.COPY_SAVE, False, True)):
            self.assertEqual(options.Settings(after=after, copy_always=switch).copies(), copied, (after, switch))


class Pictures(SimpleNamespace):
    """What `App._deliver` uses, written down instead of done."""

    def __init__(self, after, switch):
        super().__init__(settings=options.Settings(after=after, copy_always=switch), done=[])
        self.clipboard = SimpleNamespace(put=lambda image, done, **_: (self.done.append("put"), done(True)))

    def _keep(self, *_):
        pass

    def window_back(self):
        pass

    def _editor(self, image, path, handled, copy=False):
        self.done.append(("editor", handled, copy))

    def _copied(self, copied, image, after, note):
        self.done.append(("told", copied))


@needs_gtk
class Shot(unittest.TestCase):
    def deliver(self, after, switch):
        fake = Pictures(after, switch)
        app.App._deliver(fake, Image.new("RGB", (4, 3)))
        return fake.done

    def test_mark_up_opens_the_editor_which_copies_and_the_picture_stays_unsaved(self):
        self.assertEqual(self.deliver(options.MARK_UP, True), [("editor", False, True)])
        self.assertEqual(self.deliver(options.MARK_UP, False), [("editor", False, False)], "as in 1.3.0")

    def test_save_copies_too_and_copy_modes_copy_once(self):
        self.assertEqual(self.deliver(options.SAVE, True), ["put", ("told", True)])
        self.assertEqual(self.deliver(options.SAVE, False), [("told", None)], "as in 1.3.0")
        for after in (options.COPY, options.COPY_SAVE):
            for switch in (True, False):
                self.assertEqual(self.deliver(after, switch), ["put", ("told", True)], (after, switch))


class Board:
    """GDK's clipboard as far as `app.Clipboard` uses it. `other` is what another program copied."""

    def __init__(self):
        self.content, self.ours = None, False

    def set_content(self, content):
        self.content, self.ours = content, True

    def copied_elsewhere(self):
        self.content, self.ours = "another program's", False

    def is_local(self):
        return self.ours

    def get_content(self):
        return self.content if self.ours else None


class Window(SimpleNamespace):
    """What `Editor._copy_first` and `_hidden_now` use, with the real Linux clipboard in front of a stand-in."""

    def __init__(self, program, name="picture", copy=True, jobs=()):
        super().__init__(copy_first=copy, timers={}, ties=SimpleNamespace(over=False), jobs=list(jobs), said=[],
                         image=Image.new("RGB", (4, 3)), texture=name, history=History(handled=False), app=program,
                         copied_as=None, ticket=program.clipboard.reserve() if copy else None)

    def say(self, text, seconds=3):
        self.said.append(text)

    def hides(self):
        return editor.Editor.hides(self)

    def copy(self):
        editor.Editor._copy_first(self)

    def hidden_now(self):
        editor.Editor._hidden_now(self)


@needs_gtk
class FirstCopy(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        display = SimpleNamespace(get_clipboard=lambda: self.board)
        self.enterContext(mock.patch.object(app.Gdk.Display, "get_default", lambda: display))
        self.enterContext(mock.patch.object(app.Gdk.ContentProvider, "new_for_value", lambda value: value.get_value()))
        self.enterContext(mock.patch.object(app.GObject, "Value", lambda _kind, texture: SimpleNamespace(get_value=lambda: texture)))
        self.enterContext(mock.patch.object(app.Gdk.ContentProvider, "new_union", lambda parts: ("empty", tuple(parts))))
        self.program = SimpleNamespace(hidden=[], windows=lambda: [SimpleNamespace(is_active=lambda: True)])
        self.program.clipboard = app.Clipboard(self.program)

    def test_once_from_the_shown_texture_and_still_unsaved(self):
        window = Window(self.program)
        window.copy()
        window.copy()  # the focus again, or the timeout: nothing more
        self.assertEqual(self.board.content, "picture", "the shown texture, no second copy of the picture")
        self.assertEqual(window.said, ["Copied to the clipboard"])
        self.assertTrue(window.history.unsaved, "the auto copy is not a Copy: closing still asks")

    def test_two_quick_shots_the_newer_one_wins_in_either_order(self):
        for first in ("older", "newer"):
            older, newer = Window(self.program, "older"), Window(self.program, "newer")
            (older if first == "older" else newer).copy()
            (newer if first == "older" else older).copy()
            self.assertEqual(self.board.content, "newer", f"{first} copied first")

    def test_away_for_a_new_shot_it_waits(self):
        window = Window(self.program)
        self.program.hidden.append(window)
        window.copy()  # the 1.5 s timeout, while hidden
        self.assertIsNone(self.board.content)
        self.program.hidden.clear()
        window.copy()  # back, with the focus
        self.assertEqual(self.board.content, "picture")
        dropped = Window(self.program, "first")
        self.program.hidden.append(dropped)
        dropped.copy()
        Window(self.program, "the new shot").copy()
        self.program.hidden.clear()
        dropped.copy()
        self.assertEqual(self.board.content, "the new shot", "the New shot is newer")

    def hide(self, window):
        self.assertTrue(window.history.add(marks.Mark(marks.HIDE, ((0, 0), (30, 20)), seed=1)))
        window.hidden_now()

    def test_a_hide_takes_the_plain_picture_off_and_undo_does_not_put_it_back(self):
        window = Window(self.program)
        window.copy()
        self.hide(window)
        self.assertEqual(self.board.content, ("empty", ()), "emptied, so GNOME has nothing to give out again")
        self.assertEqual(window.said[-1], "Taken off the clipboard: it showed what you hid")
        window.history.undo()
        window.hidden_now()
        window.copy()
        self.assertEqual(self.board.content, ("empty", ()))

    def test_another_programs_copy_or_a_newer_one_is_left_alone(self):
        window = Window(self.program)
        window.copy()
        self.board.copied_elsewhere()
        self.hide(window)
        self.assertEqual((self.board.content, window.said), ("another program's", ["Copied to the clipboard"]))
        window = Window(self.program, "mine")
        window.copy()
        self.program.clipboard.give("Copy text, later")
        self.hide(window)
        self.assertEqual(self.board.content, "Copy text, later")

    def test_a_hide_before_the_focus_stops_the_copy(self):
        window = Window(self.program)
        self.hide(window)
        window.copy()
        self.assertIsNone(self.board.content)

    def test_not_after_its_own_copy_and_quiet_while_one_runs(self):
        window = Window(self.program, copy=False)
        window.copy()
        self.assertIsNone(self.board.content)
        window = Window(self.program, jobs=["a save"])
        window.copy()
        self.assertEqual((self.board.content, window.said), ("picture", []))


class FakeUser32:
    def __init__(self):
        self.board, self.formats, self.changes = {}, {}, 0

    def GetClipboardSequenceNumber(self):
        return self.changes

    def RegisterClipboardFormatW(self, name):
        return self.formats.setdefault(name, 49000 + len(self.formats))

    def OpenClipboard(self, _window):
        return True

    def EmptyClipboard(self):
        self.board.clear()
        self.changes += 1

    def SetClipboardData(self, kind, memory):
        self.board[kind] = memory
        return True

    def CloseClipboard(self):
        return True


class WindowsClipboard(unittest.TestCase):
    """The real module with a stand-in for the Windows calls, so it runs on both systems."""

    def setUp(self):
        if app is None:
            self.skipTest("GLib is not here")  # the module imports it
        user32 = FakeUser32()
        kernel32 = SimpleNamespace(GlobalAlloc=lambda _flags, size: bytearray(size), GlobalLock=lambda memory: memory,
                                   GlobalUnlock=lambda _m: True, GlobalFree=lambda _m: None)
        fake = types.ModuleType("screenshutter.windows.api")
        fake.user32, fake.kernel32, fake.listener = user32, kernel32, lambda: SimpleNamespace(window=1)
        self.enterContext(mock.patch.dict(sys.modules, {"screenshutter.windows.api": fake}))
        sys.modules.pop("screenshutter.windows.clipboard", None)
        self.module = importlib.import_module("screenshutter.windows.clipboard")
        self.enterContext(mock.patch.object(self.module.ctypes, "memmove", lambda target, data, size: target.__setitem__(
            slice(0, size), data)))
        self.addCleanup(sys.modules.pop, "screenshutter.windows.clipboard", None)
        self.user32 = user32

    def run_loop(self, answers, count=1):
        """The picture is packed in a thread and handed over in GLib's main loop."""
        if app is None:
            self.skipTest("GLib is not here")
        import time
        end = time.monotonic() + 5
        while len(answers) < count and time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.005)

    def test_a_picture_goes_on_as_png_and_bitmap(self):
        board, answers = self.module.Clipboard(None), []
        board.put(Image.new("RGB", (5, 4), "red"), answers.append, texture="ignored here")
        self.run_loop(answers)
        self.assertEqual(answers, [True])
        png = bytes(self.user32.board[self.user32.formats["PNG"]])
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertIn(self.module.BITMAP, self.user32.board)

    def test_a_newer_copy_wins(self):
        board, answers = self.module.Clipboard(None), []
        board.put(Image.new("RGB", (5, 4), "red"), answers.append)
        board.text("newer", answers.append)
        self.run_loop(answers, 2)
        self.assertEqual(list(self.user32.board), [self.module.TEXT], "the older picture did not land over the text")

    def test_a_waiting_copy_never_lands_over_a_newer_one(self):
        board, answers = self.module.Clipboard(None), []
        ticket = board.reserve()
        board.text("newer", answers.append)
        board.put(Image.new("RGB", (5, 4)), answers.append, ticket=ticket)
        self.assertEqual((answers, list(self.user32.board)), ([True, False], [self.module.TEXT]))

    def test_take_back_only_while_it_is_still_ours(self):
        board, answers = self.module.Clipboard(None), []
        ticket = board.reserve()
        board.put(Image.new("RGB", (5, 4)), answers.append, ticket=ticket)
        self.run_loop(answers)
        self.assertTrue(board.take_back(ticket))
        self.assertEqual(self.user32.board, {})
        ticket = board.reserve()
        board.put(Image.new("RGB", (5, 4)), answers.append, ticket=ticket)
        self.run_loop(answers, 2)
        self.user32.changes += 1  # another program copied something
        self.assertFalse(board.take_back(ticket))
        self.assertIn(self.module.BITMAP, self.user32.board)
        board.text("newer")
        self.assertFalse(board.take_back(ticket), "a newer copy of ours")

    @needs_gtk
    def test_a_texture_from_mark_up_is_copied_too(self):
        from screenshutter import overlay
        texture = overlay.texture(Image.new("RGBA", (6, 2), (0, 0, 255, 255)))
        self.assertEqual(self.module.from_texture(texture).getpixel((5, 1)), (0, 0, 255, 255))
        answers = []
        self.module.Clipboard(None).put_texture(texture, answers.append)
        self.run_loop(answers)
        self.assertEqual(answers, [True])


if __name__ == "__main__":
    unittest.main()
