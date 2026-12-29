"""A new screenshot from the Mark up window: every window of ours away for it and back after it, once per click."""
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    from screenshutter import app as program
    from screenshutter import editor
except (ImportError, ValueError):
    program = None


class Window:
    def __init__(self, visible=True):
        self.visible = visible

    def get_visible(self):
        return self.visible

    def set_visible(self, on):
        self.visible = on

    def present(self):
        self.visible = True

    def get_surface(self):  # Windows hides it without its fade, by its handle
        return None


class Editor(Window):
    pass


@unittest.skipIf(program is None, "no GTK here")
class FromEditor(unittest.TestCase):
    def setUp(self):
        self.later = []
        self.enterContext(mock.patch.object(program.GLib, "timeout_add", lambda ms, call: self.later.append(call)))
        self.enterContext(mock.patch("screenshutter.editor.Editor", Editor))
        self.marking, self.other, self.closed = Editor(), Editor(), Editor(visible=False)
        self.main = Window()
        self.taken = []
        self.fake = SimpleNamespace(hidden=[], wait=0, overlay=None, capture=None, reopen=False, window=self.main, revoked=False,
                                    recorder=SimpleNamespace(busy=False), take=self.taken.append, tidy_up=lambda: None,
                                    get_windows=lambda: [self.marking, self.other, self.closed, self.main])

    def asked(self, what="area"):
        program.App.from_editor(self.fake, what)

    def test_every_window_goes_away_and_comes_back(self):
        self.asked("monitor")
        self.assertEqual([w.visible for w in (self.marking, self.other, self.main)], [False, False, False])
        self.assertEqual(self.taken, [], "a moment later, when they are gone from the screen")
        self.later[0]()
        self.assertEqual(self.taken, ["monitor"])
        program.App.window_back(self.fake)  # after the shot, after Esc, after anything that ends it
        self.assertEqual([w.visible for w in (self.marking, self.other, self.main)], [True, True, True])
        self.assertFalse(self.closed.visible, "a closed one stays closed")
        self.assertEqual(self.fake.hidden, [])

    def test_two_quick_clicks_take_one(self):
        self.asked()
        self.asked()
        for call in self.later:
            call()
        self.assertEqual(self.taken, ["area"])

    def test_not_while_recording_or_counting_down(self):
        self.fake.recorder.busy = True
        self.asked()
        self.fake.recorder.busy, self.fake.wait = False, 7
        self.asked()
        self.assertEqual((self.later, self.marking.visible), ([], True))


@unittest.skipIf(program is None, "no GTK here")
class Button(unittest.TestCase):
    def fake(self, busy):
        button = SimpleNamespace(sensitive=True, tip="")
        button.get_sensitive, button.set_sensitive = lambda: button.sensitive, lambda on: setattr(button, "sensitive", on)
        button.get_tooltip_text, button.set_tooltip_text = lambda: button.tip, lambda tip: setattr(button, "tip", tip)
        asked = []
        return SimpleNamespace(new_button=button, app=SimpleNamespace(from_editor=asked.append, recorder=SimpleNamespace(busy=busy))), asked

    def test_says_why_while_recording(self):
        fake, asked = self.fake(True)
        editor.Editor.shots_allowed(fake, False)
        self.assertEqual((fake.new_button.sensitive, fake.new_button.tip), (False, "No new screenshot while recording"))
        editor.Editor.new_shot(fake, "area")
        self.assertEqual(asked, [])
        editor.Editor.shots_allowed(fake, True)
        self.assertEqual(fake.new_button.tip, "New screenshot (Ctrl+N)")
        editor.Editor.new_shot(fake, "all")
        self.assertEqual(asked, ["all"])


if __name__ == "__main__":
    unittest.main()
