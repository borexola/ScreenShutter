"""Recent: one sideways row of the newest 12, and Move to Bin on each card. With stand-ins; the real Bin is never used."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from screenshutter import recents

try:
    from gi.repository import Gdk

    from screenshutter import window
    from screenshutter.system import BIN
except (ImportError, ValueError):
    window = BIN = None


@unittest.skipIf(window is None, "no GTK here")
class Row(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_only_the_newest_12_are_loaded(self):
        for n in range(30):
            file = self.folder / f"Screenshot 2026-12-29 10-00-{n:02}.png"
            file.write_bytes(b"x")
            os.utime(file, (1000 + n, 1000 + n))
        found = recents.newest([self.folder], window.RECENT_MOST)
        self.assertEqual(window.RECENT_MOST, 12)
        self.assertEqual([item.path.name[-6:-4] for item in found], [f"{n:02}" for n in range(29, 17, -1)], "newest first")

    def wheel(self, unit, dy, upper=1500.0, page=900.0, value=0.0):
        along = SimpleNamespace(value=value, get_upper=lambda: upper, get_page_size=lambda: page, get_lower=lambda: 0.0)
        along.get_value = lambda: along.value
        along.set_value = lambda v: setattr(along, "value", v)
        fake = SimpleNamespace(recent_row=SimpleNamespace(get_hadjustment=lambda: along))
        used = window.MainWindow._recent_wheel(fake, SimpleNamespace(get_unit=lambda: unit), 0, dy)
        return used, along.value

    def test_a_mouse_wheel_scrolls_sideways(self):
        used, value = self.wheel(Gdk.ScrollUnit.WHEEL, 1)
        self.assertTrue(used)
        self.assertGreater(value, 50)
        self.assertEqual(self.wheel(Gdk.ScrollUnit.WHEEL, 50)[1], 600, "not past the end")
        self.assertEqual(self.wheel(Gdk.ScrollUnit.WHEEL, -3, value=10)[1], 0, "nor before the start")

    def test_a_touchpad_and_a_short_row_leave_the_page_scrolling(self):
        self.assertEqual(self.wheel(Gdk.ScrollUnit.SURFACE, 4), (False, 0))
        self.assertEqual(self.wheel(Gdk.ScrollUnit.WHEEL, 1, upper=800), (False, 0))


class Editor:
    def __init__(self, original):
        self.original, self.files = original, {}


@unittest.skipIf(window is None, "no GTK here")
class MoveToBin(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.folder / "Screenshot 2026-12-29 10-00-00.png"
        self.file.write_bytes(b"x")
        self.said, self.thrown, self.filled = [], [], []
        self.windows = []
        self.fake = SimpleNamespace(say=lambda text, *_: self.said.append(text), fill_recent=lambda: self.filled.append(1),
                                    app=SimpleNamespace(get_windows=lambda: self.windows, in_background=lambda work, done: done(work(), None)))
        self.fake.throw_away = lambda path, done=None: self.thrown.append((path, done))
        self.away = SimpleNamespace(sensitive=True)
        self.away.set_sensitive = lambda on: setattr(self.away, "sensitive", on)
        self.enterContext(mock.patch("screenshutter.editor.Editor", Editor))

    def binned(self):
        window.MainWindow.bin_recent(self.fake, recents.Recent(self.file, 1, False), self.away)

    def test_two_quick_clicks_move_one_file(self):
        self.binned()
        self.binned()
        self.assertEqual([path for path, _ in self.thrown], [self.file])
        self.assertFalse(self.away.sensitive)
        self.thrown[0][1]()  # finished; the row now has the next one where the pointer is
        self.assertTrue(self.away.sensitive)
        other = self.folder / "the next one.png"
        other.write_bytes(b"x")
        window.MainWindow.bin_recent(self.fake, recents.Recent(other, 0, False), self.away)
        self.assertEqual(len(self.thrown), 1, "the second click of a double click does not take the next one")
        self.fake.bin_quiet = 0  # a moment later
        window.MainWindow.bin_recent(self.fake, recents.Recent(other, 0, False), self.away)
        self.assertEqual([path for path, _ in self.thrown], [self.file, other])

    def test_a_file_that_is_gone(self):
        self.file.unlink()
        self.binned()
        self.assertEqual((self.thrown, self.said), ([], ["Not moved: the file is not there any more"]))
        self.assertEqual(self.filled, [1], "the row shows what is there")

    def test_not_while_it_is_being_marked_up(self):
        self.windows.append(Editor(self.file))
        self.binned()
        self.assertEqual(self.thrown, [])
        self.assertIn("open for marking up", self.said[0])

    def test_moved_to_bin_with_undo_and_never_deleted(self):
        undo, done = [], []
        fake = SimpleNamespace(fill_recent=lambda: self.filled.append(1), app=self.fake.app,
                               say=lambda text, _s=4, button=None, call=None: (self.said.append(text), undo.append(call)))
        with mock.patch.object(window.trash, "throw", return_value="") as throw, \
                mock.patch.object(window.trash, "bring_back", return_value="") as back:
            window.MainWindow.throw_away(fake, self.file, lambda: done.append(1))
            self.assertEqual((throw.call_args.args, self.said[-1], done), ((self.file,), f"Moved to {BIN}", [1]))
            undo[-1]()
            self.assertEqual((back.call_args.args, self.said[-1]), ((self.file,), "It is back"))
        self.assertTrue(self.file.exists(), "the stand-in moved nothing, and nothing here deletes")

    def test_no_bin_there(self):
        fake = SimpleNamespace(fill_recent=lambda: None, app=self.fake.app, say=lambda text, *_: self.said.append(text))
        with mock.patch.object(window.trash, "throw", return_value="this folder has no bin, so the file stays where it is"):
            window.MainWindow.throw_away(fake, self.file)
        self.assertEqual(self.said, ["Not moved: this folder has no bin, so the file stays where it is"])
        self.assertTrue(self.file.exists())


if __name__ == "__main__":
    unittest.main()
