"""The menu of the tray icon, starting when signing in, and where the program is."""
import os
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

from screenshutter import paths
from screenshutter.autostart import Autostart
from screenshutter.menu import LINE, entries
from screenshutter.recording import State


def usable(state, can_repeat=True):
    return {e.action or e.text for e in entries(state, can_repeat) if e.enabled and not e.is_line}


class Menu(unittest.TestCase):
    def test_the_order_when_nothing_runs(self):
        self.assertEqual([e.text for e in entries(State.IDLE, True) if not e.is_line],
                         ["Take a screenshot", "Record", "Copy text", "Ruler", "Same area again", "Open ScreenShutter", "Settings", "Quit"])
        record = next(e for e in entries() if e.text == "Record")
        self.assertEqual([e.action for e in record.inside], ["record-area", "record-monitor", "record-all"])

    def test_same_area_only_when_there_is_one(self):
        self.assertIn("again", usable(State.IDLE, True))
        self.assertNotIn("again", usable(State.IDLE, False))

    def test_while_recording(self):
        for state, first in ((State.RECORDING, "Pause"), (State.PAUSED, "Go on")):
            self.assertEqual([e.text for e in entries(state)][:2], [first, "Stop and save"])
            self.assertEqual(usable(state), {"pause", "stop", "open", "settings", "quit"})

    def test_before_and_after_a_recording(self):
        for state in (State.ASKING, State.COUNTDOWN):
            self.assertEqual(entries(state)[0].action, "stop")
            self.assertEqual(usable(state), {"stop", "open", "settings", "quit"})
        self.assertEqual(usable(State.FINISHING), {"open", "settings", "quit"})

    def test_no_line_at_an_end_and_never_two_together(self):
        for state in State:
            menu = entries(state)
            self.assertFalse(menu[0].is_line or menu[-1].is_line)
            self.assertFalse(any(a == b == LINE for a, b in zip(menu, menu[1:])))


class SigningIn(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "autostart/one.desktop"

    def test_on_and_off(self):
        start = Autostart(self.path, PurePosixPath("/usr/bin/screenshutter"))
        self.assertFalse(start.on)
        start.turn(True)
        self.assertTrue(start.on)
        text = self.path.read_text()
        self.assertIn('\nExec="/usr/bin/screenshutter" background\n', text)
        self.assertIn("\nTryExec=/usr/bin/screenshutter\n", text)
        start.turn(False)
        self.assertFalse(self.path.exists())
        start.turn(False)  # twice is no error
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_switched_off_by_another_program(self):
        start = Autostart(self.path, PurePosixPath("/usr/bin/screenshutter"))
        for line in ("Hidden=true", "Hidden = True", "X-GNOME-Autostart-enabled=false"):
            start.turn(True)
            self.path.write_text(self.path.read_text() + line + "\n")
            self.assertFalse(start.on, line)

    def test_strange_signs_in_the_folder(self):
        Autostart(self.path, PurePosixPath("/home/a b$c/100%/x")).turn(True)
        self.assertIn('\nExec="/home/a b\\\\$c/100%%/x" background\n', self.path.read_text())


@unittest.skipUnless(sys.platform.startswith("linux"), "the Linux places; Windows: tests/test_windows.py")
class Places(unittest.TestCase):
    def test_a_copy_for_one_person_and_one_for_everybody(self):
        self.assertEqual(paths.program(), Path.home() / ".local/bin/screenshutter")
        with mock.patch.object(paths, "__file__", "/usr/lib/screenshutter/screenshutter/paths.py"):
            if os.name == "posix":
                self.assertEqual(paths.program(), Path("/usr/bin/screenshutter"))

    def test_the_line_for_a_shortcut_key(self):
        with mock.patch.object(paths, "program", lambda: "/home/a b/screenshutter"):
            self.assertEqual(paths.command("shot"), "'/home/a b/screenshutter' shot")


if __name__ == "__main__":
    unittest.main()
