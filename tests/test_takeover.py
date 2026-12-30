"""Moving over from Screenshotter, the old name: settings, keys, start at sign-in; the old program removed, pictures kept."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from screenshutter import takeover
from screenshutter.shortcuts import AGAIN_PATH, CUSTOM_LIST, OWN_PATH, Shortcut
from tests.test_shortcuts import FLAMESHOT, Store

OLD_KEY, OLD_AGAIN = (path for path, *_ in takeover.OLD_KEYS)


@unittest.skipUnless(sys.platform.startswith("linux"), "Screenshotter was only ever installed on Linux")
class Moving(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / "config"), "HOME": str(self.home),
                                                       "XDG_DATA_HOME": str(self.home / "data"),
                                                       "XDG_STATE_HOME": str(self.home / "state")}))
        self.old = self.home / "config/screenshotter"
        self.old.mkdir(parents=True)
        self.new = self.home / "config/screenshutter"
        (self.old / "settings.json").write_text(json.dumps({"after": "copy", "folder": "/x/Shots"}))
        (self.old / "areas.json").write_text("{}")
        (self.old / "share-token").write_text("old")
        # Print was on Screenshotter, taken from Flameshot.
        (self.old / "key-before.json").write_text(json.dumps({"key": "Print", "taken": [
            {"kind": "custom", "path": FLAMESHOT, "before": "Print", "name": "Flameshot"}]}))
        self.store = Store()
        self.store.custom[FLAMESHOT].update(binding="", command="sh")  # a program that is there
        self.store.set_list(*CUSTOM_LIST, self.store.get_list(*CUSTOM_LIST) + [OLD_KEY, OLD_AGAIN])
        self.store.custom[OLD_KEY] = {"name": "Screenshotter", "command": "/home/me/.local/bin/screenshotter shot", "binding": "Print"}
        self.store.custom[OLD_AGAIN] = {"name": "Screenshotter: same area again", "command": "x again", "binding": "<Super>Print"}
        self.autostart = self.home / "config/autostart"
        self.autostart.mkdir()
        (self.autostart / f"{takeover.OLD_ID}.desktop").write_text("[Desktop Entry]\nExec=x background\n")
        self.pictures = self.home / "Pictures/Screenshots"
        self.pictures.mkdir(parents=True)
        (self.pictures / "Screenshot 1.png").write_bytes(b"picture")

    def uninstaller(self, code=0):
        script = self.home / "data/screenshotter/uninstall.sh"
        script.parent.mkdir(parents=True, exist_ok=True)
        # Like the real one: gives the key back when it still finds the record, removes the settings with --settings.
        script.write_text(f'#!/bin/bash\nC={self.old}\n[ -f "$C/key-before.json" ] && echo KEY-OFF > {self.home}/gave-back\n'
                          f'[ "$1" = --settings ] && rm -f "$C/settings.json" "$C/share-token" "$C/areas.json"\nexit {code}\n')
        return script

    def moving(self, old=None):
        return takeover.move(old or takeover.find(self.home / "no-package"), self.new, self.store,
                             lambda word: f"/new/screenshutter {word}", self.autostart / "new.desktop", Path("/new/screenshutter"))

    def test_everything_moves_and_the_old_one_goes(self):
        self.uninstaller()
        found = self.moving()
        self.assertTrue(found["removed"])
        self.assertEqual(json.loads((self.new / "settings.json").read_text())["after"], "copy")
        self.assertTrue((self.new / "key-before.json").exists())
        self.assertFalse((self.home / "gave-back").exists(), "the old uninstaller did not give Print back")
        paths = self.store.get_list(*CUSTOM_LIST)
        self.assertNotIn(OLD_KEY, paths)
        self.assertNotIn(OLD_AGAIN, paths)
        self.assertEqual((self.store.get_custom(OWN_PATH, "binding"), self.store.get_custom(OWN_PATH, "command")),
                         ("Print", "/new/screenshutter shot"))
        self.assertEqual(self.store.get_custom(AGAIN_PATH, "binding"), "<Super>Print")
        self.assertFalse((self.autostart / f"{takeover.OLD_ID}.desktop").exists())
        self.assertIn("/new/screenshutter", (self.autostart / "new.desktop").read_text())
        self.assertFalse((self.new / "share-token").exists(), "GNOME files it under the old name")
        self.assertEqual((self.pictures / "Screenshot 1.png").read_bytes(), b"picture")
        self.assertTrue(takeover.done(self.new) and takeover.moved_here(self.new))

    def test_print_is_bound_again_from_the_record_after_a_cut_off_move(self):
        """What 1.3.0 could leave when killed: the record already moved, the old binding cleared, no new one yet."""
        self.new.mkdir(parents=True)
        (self.old / "key-before.json").rename(self.new / "key-before.json")
        self.store.custom[OLD_KEY] = {}
        self.uninstaller()
        self.moving()
        self.assertEqual(self.store.get_custom(OWN_PATH, "binding"), "Print")
        self.assertNotIn(OLD_KEY, self.store.get_list(*CUSTOM_LIST))

    def test_no_second_print_when_another_program_has_it(self):
        self.new.mkdir(parents=True)
        (self.old / "key-before.json").rename(self.new / "key-before.json")
        self.store.custom[OLD_KEY] = {}
        self.store.custom[FLAMESHOT]["binding"] = "Print"
        self.uninstaller()
        self.moving()
        self.assertEqual(self.store.get_custom(OWN_PATH, "binding"), "")

    def test_giving_print_back_still_works_afterwards(self):
        self.uninstaller()
        self.moving()
        key = Shortcut(self.store, self.new / "key-before.json", "/new/screenshutter shot")
        self.assertEqual(key.current(), "Print")
        key.turn_off()
        self.assertEqual(self.store.get_custom(FLAMESHOT, "binding"), "Print")
        self.assertEqual(self.store.get_custom(OWN_PATH, "binding"), "")

    def test_no_start_at_sign_in_when_the_old_one_had_it_off(self):
        (self.autostart / f"{takeover.OLD_ID}.desktop").write_text("[Desktop Entry]\nExec=x\nHidden=true\n")
        self.uninstaller()
        self.assertFalse(self.moving()["autostart"])
        self.assertFalse((self.autostart / "new.desktop").exists())

    def half_installed(self):
        """Its command is there, its program files are not: the old uninstall.sh stops at `quit` every time."""
        data = self.home / "data"
        command = self.home / ".local/bin/screenshotter"
        command.parent.mkdir(parents=True)
        command.write_text("#!/bin/sh\nexec python3 /gone/screenshotter/lib/start.py\n")
        command.chmod(0o755)
        for name in ("dbus-1/services/local.screenshotter.Screenshotter.service", "applications/local.screenshotter.Screenshotter.desktop",
                     "screenshotter/LICENSE.md", "screenshotter/lib/screenshotter/app.py"):
            (data / name).parent.mkdir(parents=True, exist_ok=True)
            (data / name).write_text("x")
        return command

    def test_a_half_installed_old_one_is_removed_directly(self):
        command = self.half_installed()
        self.uninstaller(code=1)
        found = self.moving()
        self.assertTrue(found["removed"] and takeover.done(self.new), found)
        self.assertFalse(command.exists() or (self.home / "data/screenshotter").exists() or self.old.exists())
        self.assertFalse((self.home / "data/applications/local.screenshotter.Screenshotter.desktop").exists())
        self.assertEqual((self.pictures / "Screenshot 1.png").read_bytes(), b"picture")
        self.assertEqual(self.store.get_custom(OWN_PATH, "binding"), "Print")

    def test_another_program_named_like_it_is_left_alone(self):
        other = self.home / ".local/bin/screenshotter"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"\x7fELF something else")
        self.uninstaller(code=1)
        self.moving()
        self.assertTrue(other.exists())

    def test_it_gives_up_after_a_few_tries_with_one_note(self):
        self.uninstaller(code=1)
        stuck = self.home / "data/screenshotter/LICENSE.md"
        (stuck / "inside").mkdir(parents=True)  # a folder where a file should be: it cannot be removed as one
        for attempt in range(1, takeover.MOST_TRIES):
            self.assertFalse(self.moving()["removed"])
            self.assertFalse(takeover.done(self.new), attempt)
        found = self.moving()
        self.assertTrue(takeover.done(self.new), "no more tries")
        self.assertIn(str(stuck), takeover.told(found)[1])
        self.assertFalse((self.new / takeover.TRIES).exists())

    def test_settings_of_screenshutter_are_not_overwritten(self):
        self.new.mkdir(parents=True)
        (self.new / "settings.json").write_text(json.dumps({"after": "save"}))
        self.uninstaller()
        self.moving()
        self.assertEqual(json.loads((self.new / "settings.json").read_text())["after"], "save")

    def test_only_the_package(self):
        package = self.home / "usr-share-screenshotter"
        (package / "screenshotter").mkdir(parents=True)
        old = takeover.find(package)
        self.assertTrue(old.package and old.uninstaller is None)
        found = self.moving(old)
        self.assertIn("sudo apt remove screenshotter", takeover.told(found)[1])
        self.assertFalse(self.old.exists(), "its settings are taken, so nothing of them is left")
        self.assertTrue(takeover.done(self.new))

    def test_nothing_there(self):
        for name in self.old.iterdir():
            name.unlink()
        self.old.rmdir()
        (self.autostart / f"{takeover.OLD_ID}.desktop").unlink()
        self.assertIsNone(takeover.find(self.home / "no-package"))

    def test_the_real_uninstaller_keeps_the_key_with_its_record_gone(self):
        """The old uninstall.sh of 1.2.0 asks for `key off` only when it finds the record."""
        real = Path(__file__).resolve().parents[1] / "uninstall.sh"
        self.assertIn('-f "$CONFIG/key-before.json"', real.read_text())


class Breaking(Store):
    """Stops like a killed program after `left` changes."""

    def __init__(self, left):
        super().__init__()
        self.left = left

    def _count(self):
        if self.left == 0:
            raise KeyboardInterrupt("killed")
        self.left -= 1

    def set_list(self, *a):
        self._count()
        super().set_list(*a)

    def set_custom(self, *a):
        self._count()
        super().set_custom(*a)

    def clear_custom(self, *a):
        self._count()
        super().clear_custom(*a)


@unittest.skipUnless(sys.platform.startswith("linux"), "Screenshotter was only ever installed on Linux")
class KilledMidMove(Moving):
    def test_print_is_never_dead(self):
        """Killed at each change of the keys in turn, then started again: Print always does something, and ends up ours."""
        steps, finished = 0, False
        while not finished:
            self.setUp()  # a fresh home each time
            self.uninstaller()
            store = Breaking(steps)
            store.user, store.custom = self.store.user, self.store.custom
            try:
                takeover.move(takeover.find(self.home / "no-package"), self.new, store, lambda w: f"/new/screenshutter {w}",
                              self.autostart / "new.desktop", Path("/new/screenshutter"))
                finished = True
            except KeyboardInterrupt:
                pass
            bound = [p for p in store.get_list(*CUSTOM_LIST) if store.get_custom(p, "binding") == "Print"]
            self.assertTrue(bound, f"Print dead after {steps} changes")
            store.left = -1  # started again: nothing stops it now
            if not takeover.done(self.new):
                takeover.move(takeover.find(self.home / "no-package"), self.new, store, lambda w: f"/new/screenshutter {w}",
                              self.autostart / "new.desktop", Path("/new/screenshutter"))
            paths = store.get_list(*CUSTOM_LIST)
            self.assertEqual((store.get_custom(OWN_PATH, "binding"), OLD_KEY in paths, OWN_PATH in paths), ("Print", False, True), steps)
            self.assertFalse(store.get_custom(OLD_KEY, "binding") or (self.home / "gave-back").exists(), steps)
            self.assertTrue(takeover.done(self.new), steps)
            steps += 1
        self.assertGreater(steps, 5, "it was stopped at every change")


@unittest.skipUnless(sys.platform.startswith("linux"), "Screenshotter was only ever installed on Linux")
class OldProgram(unittest.TestCase):
    def test_asked_in_this_order(self):
        """Recording: wait. Otherwise it is asked to quit; a refused quit means a picture is not saved."""
        try:
            from gi.repository import GLib
        except (ImportError, ValueError):
            self.skipTest("GLib is not here")

        class Bus:
            def __init__(self, running, recording, refuses):
                self.running, self.recording, self.refuses, self.asked = running, recording, refuses, []

            def call_sync(self, name, path, interface, method, parameters, *_):
                self.asked.append(method)
                if method == "NameHasOwner":
                    return GLib.Variant("(b)", (self.running,))
                if method == "Describe":
                    action = parameters.unpack()[0]
                    state = self.recording if action == "recording" else self.refuses
                    return GLib.Variant("((bgav))", ((True, "", [GLib.Variant("b", state)]),))
                if not self.refuses:
                    self.running = False
                return GLib.Variant("()", ())
        self.assertEqual(takeover.old_state(Bus(False, False, False)), "gone")
        bus = Bus(True, True, False)
        self.assertEqual(takeover.old_state(bus), "recording")
        self.assertNotIn("ActivateAction", bus.asked)
        self.assertEqual(takeover.old_state(Bus(True, False, False)), "gone")
        self.assertEqual(takeover.old_state(Bus(True, False, True)), "unsaved")


if __name__ == "__main__":
    unittest.main()
