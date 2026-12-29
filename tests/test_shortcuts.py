import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from screenshutter import shortcuts
from screenshutter.shortcuts import CUSTOM_LIST, CUSTOM_ROOT, OWN_PATH, Shortcut

SHELL = "org.gnome.shell.keybindings"
FLAMESHOT, RESOURCES, UP = (CUSTOM_ROOT + name + "/" for name in ("flameshot", "resources", "brightness-up"))


class Store:
    """Stands in for GNOME's settings: `user` holds only what was set, like the real thing."""

    def __init__(self):
        self.defaults = {(SHELL, "screenshot"): ["<Shift>Print"], (SHELL, "screenshot-window"): ["<Alt>Print"],
                         (SHELL, "show-screenshot-ui"): ["Print"], CUSTOM_LIST: []}
        self.user = {(SHELL, "show-screenshot-ui"): ["<Super>Print"], CUSTOM_LIST: [FLAMESHOT, RESOURCES, UP]}
        self.custom = {
            FLAMESHOT: {"name": "Flameshot", "command": "flameshot gui", "binding": "Print"},
            RESOURCES: {"name": "Resources", "command": "resources", "binding": "<Control><Shift>Escape"},
            UP: {"name": "Brightness up", "command": "step up", "binding": "XF86MonBrightnessUp"}}

    def state(self):
        return copy.deepcopy((self.user, {k: v for k, v in self.custom.items() if v}))

    def system_keys(self):
        return [key for key in self.defaults if key != CUSTOM_LIST]

    def get_list(self, schema, key):
        return list(self.user.get((schema, key), self.defaults.get((schema, key), [])))

    def set_list(self, schema, key, value):
        self.user[schema, key] = list(value)

    def is_set(self, schema, key):
        return (schema, key) in self.user

    def reset(self, schema, key):
        self.user.pop((schema, key), None)

    def get_custom(self, path, key):
        return self.custom.get(path, {}).get(key, "")

    def set_custom(self, path, key, value):
        self.custom.setdefault(path, {})[key] = value

    def clear_custom(self, path):
        self.custom.pop(path, None)

    def sync(self):
        pass


class Case(unittest.TestCase):
    def setUp(self):
        """Flameshot counts as installed here, whether it is or not."""
        self.enterContext(mock.patch.object(shortcuts, "is_gone", lambda command: False))


class TakingTheKey(Case):
    def setUp(self):
        super().setUp()
        self.store = Store()
        self.record = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sub/key-before.json"
        self.shortcut = Shortcut(self.store, self.record, "/home/me/.local/bin/screenshutter shot")
        self.before = self.store.state()

    def test_on_and_off_leaves_everything_as_it_was(self):
        taken = self.shortcut.turn_on("Print")
        self.assertEqual([t["name"] for t in taken], ["Flameshot"])
        self.assertEqual(self.store.custom[FLAMESHOT]["binding"], "")
        self.assertEqual(self.store.get_list(*CUSTOM_LIST), [FLAMESHOT, RESOURCES, UP, OWN_PATH])
        self.assertEqual(self.store.custom[OWN_PATH]["command"], "/home/me/.local/bin/screenshutter shot")
        for path in (RESOURCES, UP):
            self.assertEqual(self.store.custom[path], self.before[1][path])
        self.assertEqual([t["name"] for t in self.shortcut.turn_off()], ["Flameshot"])
        self.assertEqual(self.store.state(), self.before)
        self.assertFalse(self.record.exists())

    def test_twice_on(self):
        self.shortcut.turn_on("Print")
        self.shortcut.turn_on("Print")
        self.shortcut.turn_off()
        self.assertEqual(self.store.state(), self.before)

    def test_off_without_on_changes_nothing(self):
        self.shortcut.turn_off()
        self.assertEqual(self.store.state(), self.before)

    def test_from_gnomes_own_key_that_was_never_set(self):
        self.store.reset(SHELL, "show-screenshot-ui")
        before = self.store.state()
        taken = self.shortcut.turn_on("Print")
        self.assertEqual(len(taken), 2)
        self.assertEqual(self.store.get_list(SHELL, "show-screenshot-ui"), [])
        self.shortcut.turn_off()
        self.assertEqual(self.store.state(), before, "back to GNOME's default, not a copy of it")

    def test_only_the_same_key_is_taken(self):
        self.shortcut.turn_on("<Shift>Print")
        self.assertEqual(self.store.custom[FLAMESHOT]["binding"], "Print")
        self.assertEqual(self.store.get_list(SHELL, "screenshot"), [])
        self.shortcut.turn_off()
        self.assertEqual(self.store.state(), self.before)

    def test_another_key_gives_the_first_back(self):
        self.shortcut.turn_on("Print")
        self.shortcut.turn_on("<Control><Alt>s")
        self.assertEqual(self.store.custom[FLAMESHOT]["binding"], "Print")
        self.assertEqual(self.shortcut.current(), "<Control><Alt>s")
        self.shortcut.turn_off()
        self.assertEqual(self.store.state(), self.before)

    def test_changed_by_hand_in_the_meantime(self):
        self.shortcut.turn_on("Print")
        self.store.set_custom(FLAMESHOT, "binding", "<Super>f")
        self.shortcut.turn_off()
        self.assertEqual(self.store.custom[FLAMESHOT]["binding"], "<Super>f")

    def test_the_other_program_was_removed(self):
        self.shortcut.turn_on("Print")
        self.store.set_list(*CUSTOM_LIST, [RESOURCES, UP, OWN_PATH])
        self.assertEqual(self.shortcut.turn_off(), [])
        self.assertEqual(self.store.get_list(*CUSTOM_LIST), [RESOURCES, UP])

    def test_crash_halfway_can_be_undone(self):
        real, calls = self.store.set_custom, []

        def breaks(path, key, value):
            real(path, key, value)
            calls.append(path)
            raise RuntimeError("power cut")
        self.store.set_custom = breaks
        with self.assertRaises(RuntimeError):
            self.shortcut.turn_on("Print")
        self.store.set_custom = real
        self.assertEqual(calls, [FLAMESHOT])
        self.shortcut.turn_off()
        self.assertEqual(self.store.state(), self.before)

    def test_words(self):
        self.assertTrue(shortcuts.same("<Primary><Shift>s", "<shift><Control>S"))
        self.assertFalse(shortcuts.same("Print", "<Alt>Print"))
        self.assertFalse(shortcuts.same("", ""))
        self.assertEqual(shortcuts.shown("<Shift><Control>s"), "Ctrl + Shift + S")
        self.assertEqual(shortcuts.shown("Print"), "Print Screen")


class TwoKeys(Case):
    """One key for a shot and one for the same area again."""

    def setUp(self):
        super().setUp()
        self.store = Store()
        self.before = self.store.state()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.shot, self.again = shortcuts.both(self.store, folder, lambda word: f"/x/screenshutter {word}")

    def test_each_has_its_own(self):
        self.shot.turn_on("Print")
        self.again.turn_on("<Shift>Print")
        self.assertEqual((self.shot.current(), self.again.current()), ("Print", "<Shift>Print"))
        commands = {entry["command"] for entry in self.store.custom.values()}
        self.assertLessEqual({"/x/screenshutter shot", "/x/screenshutter again"}, commands)

    def test_turning_one_off_leaves_the_other(self):
        self.shot.turn_on("Print")
        self.again.turn_on("<Shift>Print")
        self.shot.turn_off()
        self.assertEqual((self.shot.current(), self.again.current()), ("", "<Shift>Print"))
        self.assertEqual(self.store.get_custom(FLAMESHOT, "binding"), "Print")
        self.again.turn_off()
        self.assertEqual(self.store.state(), self.before)

    def test_in_the_other_order(self):
        self.again.turn_on("Print")
        self.shot.turn_on("<Shift>Print")
        self.shot.turn_off()
        self.again.turn_off()
        self.assertEqual(self.store.state(), self.before)

    def test_one_key_cannot_do_both(self):
        self.shot.turn_on("Print")
        self.assertTrue(self.again.is_ours("Print"))
        self.assertFalse(self.shot.is_ours("Print"))
        self.assertFalse(self.again.is_ours("<Shift>Print"))


@unittest.skipUnless(sys.platform.startswith("linux"), "GNOME's keys, and programs found the Linux way")
class NeverDead(unittest.TestCase):
    """After it was given back, Print Screen always does something."""

    def setUp(self):
        self.store = Store()
        self.record = Path(self.enterContext(tempfile.TemporaryDirectory())) / "key-before.json"
        self.shortcut = Shortcut(self.store, self.record, "screenshutter shot")
        self.store.set_list(SHELL, "show-screenshot-ui", [])  # as Flameshot's own instructions say
        self.store.custom[FLAMESHOT]["command"] = "sh -c true"
        self.shortcut.turn_on("Print")

    def off(self):
        back = self.shortcut.turn_off()
        self.assertFalse(self.record.exists())
        self.assertNotIn(OWN_PATH, self.store.get_list(*CUSTOM_LIST))
        return back

    def gnome_has_it(self):
        return "Print" in self.store.get_list(SHELL, "show-screenshot-ui")

    def test_what_had_it_is_not_installed_any_more(self):
        self.store.custom[FLAMESHOT]["command"] = "flameshot-that-is-gone gui"
        self.assertEqual(self.shortcut.before(), ["GNOME's own screenshots"])
        self.assertEqual(shortcuts.told(self.off()), "Flameshot is not installed any more, so the key opens GNOME's own screenshots")
        self.assertTrue(self.gnome_has_it())
        self.assertEqual(self.store.custom[FLAMESHOT]["binding"], "")

    def test_it_is_still_there(self):
        self.assertEqual(self.shortcut.before(), ["Flameshot"])
        self.assertEqual(shortcuts.told(self.off()), "The key opens Flameshot again")
        self.assertFalse(self.gnome_has_it())

    def test_another_key_that_gnome_has_stays(self):
        self.store.set_list(SHELL, "show-screenshot-ui", ["<Super>Print"])
        self.record.write_text("half of a file")
        self.off()
        self.assertEqual(self.store.get_list(SHELL, "show-screenshot-ui"), ["<Super>Print", "Print"])

    def test_a_damaged_record(self):
        good = {"kind": "custom", "path": FLAMESHOT, "before": "Print", "name": "Flameshot"}
        for text in ("", "[]", '{"taken": 5}', "[" * 100000):
            self.setUp()
            self.record.write_text(text)
            self.off()
            self.assertTrue(self.gnome_has_it(), text[:20])
        for bad in ({"kind": "custom", "name": "x"}, {"kind": "custom", "path": 5, "before": "Print"}, 7, {"kind": "custom", "path": "/org/gnome/desktop/", "before": "x"},
                    {"kind": "system", "schema": "org.nowhere", "key": "x", "before": [], "after": []}, {"kind": "system", "schema": [], "key": {}, "before": [], "after": []},
                    {"kind": "system", "schema": SHELL, "key": "no-such-key", "before": [], "after": []}, {}):
            self.setUp()
            self.record.write_text(json.dumps({"key": "Print", "taken": [bad, good]}))
            self.assertEqual([item["name"] for item in self.off()], ["Flameshot"], bad)
            self.setUp()
            self.record.write_text(json.dumps({"key": "Print", "taken": [bad]}))
            self.off()
            self.assertTrue(self.gnome_has_it(), bad)

    def test_another_key_than_print_is_nobodys_business(self):
        self.shortcut.turn_off()
        self.shortcut.turn_on("<Control><Shift>s")
        self.record.write_text("")
        self.store.custom[FLAMESHOT]["binding"] = ""
        self.assertEqual(self.off(), [])
        self.assertFalse(self.gnome_has_it())

    def test_whether_a_program_is_there(self):
        for command, gone in (("sh", False), ("/bin/sh -c x", False), ("env A=1 sh", False), ("A=1 nothing-like-this", True), ("/opt/nothing/run", True),
                              ("nothing-like-this gui", True), ("", False), ("'half", False)):
            self.assertEqual(shortcuts.is_gone(command), gone, command)
        with mock.patch.object(shortcuts.shutil, "which", lambda *_a, **_k: "/usr/bin/flatpak"):
            self.assertTrue(shortcuts.is_gone("flatpak run --branch=stable org.nowhere.Nothing gui"))


if __name__ == "__main__":
    unittest.main()
