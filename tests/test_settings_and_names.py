import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from screenshutter import naming, recents, settings
from screenshutter.geometry import Layout, Monitor, Rect
from screenshutter.settings import Settings

WIDE = Monitor("DP-1", Rect(0, 577, 3440, 1440), 1, "AAA", "Wide 34", True)
TALL = Monitor("HDMI-2", Rect(3440, 0, 1440, 2560), 1, "AAA", "Tall 27")
DESK = Layout([WIDE, TALL])


class SettingsFile(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_round_trip(self):
        new = Settings(key_action="all", after="copy", folder="C:/x/ä" if sys.platform == "win32" else "/x/ä", record_microphone=True, record_fps=60)
        new.set_included(TALL, DESK, False)
        settings.save(new, self.folder)
        self.assertEqual(settings.load(self.folder), new)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["settings.json"])

    def test_missing_or_damaged(self):
        self.assertEqual(settings.load(self.folder), Settings())
        for text in ("", "{", "[]", "null", '{"delay": "soon", "after": 7, "monitors": [1], "record_fps": 1000}'):
            (self.folder / "settings.json").write_text(text)
            self.assertEqual(settings.load(self.folder), Settings(), text)

    def test_one_bad_value_does_not_lose_the_others(self):
        (self.folder / "settings.json").write_text(json.dumps({"record_countdown": True, "after": "save", "record_microphone": 1}))
        loaded = settings.load(self.folder)
        self.assertEqual((loaded.record_countdown, loaded.after, loaded.record_microphone), (3, "save", False))

    def test_the_timer_is_never_saved(self):
        file = self.folder / "settings.json"
        file.write_text(json.dumps({"delay": 10, "after": "save"}))  # from version 1.0
        old = settings.load(self.folder)
        self.assertEqual((old.delay, old.after), (0, "save"))
        old.delay = 5
        settings.save(old, self.folder)
        self.assertNotIn("delay", json.loads(file.read_text()))
        self.assertEqual((old.delay, settings.load(self.folder).delay), (5, 0), "still set in the running program")

    def test_the_timer_replaces_the_countdown_of_a_recording(self):
        for timer, own, waited, wanted in ((0, 3, False, 3), (0, 0, False, 0), (10, 3, False, 10), (5, 0, False, 5),
                                           (5, 3, True, 0)):
            self.assertEqual(Settings(delay=timer, record_countdown=own).countdown(waited), wanted, (timer, own, waited))

    def test_a_shot_opens_for_marking_up_unless_chosen_otherwise(self):
        self.assertEqual(settings.load(self.folder).after, "mark-up")

    def test_silent_shots_are_off_unless_chosen(self):
        for data in ({}, {"silent": 1, "shot_pointer": "yes"}, {"silent": None}):
            new = Settings.from_dict(data)
            self.assertEqual((new.silent, new.shot_pointer), (False, False), data)
        chosen = Settings.from_dict(Settings(silent=True, shot_pointer=True).to_dict())
        self.assertEqual((chosen.silent, chosen.shot_pointer), (True, True))

    def test_microphone_is_off_unless_chosen(self):
        self.assertFalse(Settings().record_microphone or Settings().record_computer)


class MonitorsAreRemembered(unittest.TestCase):
    def test_left_out_and_default(self):
        new = Settings()
        self.assertEqual(new.default(DESK), WIDE)
        self.assertTrue(new.set_included(WIDE, DESK, False))
        self.assertEqual((new.included(DESK), new.default(DESK)), ((TALL,), TALL))
        self.assertFalse(new.set_included(TALL, DESK, False), "one has to stay")
        new.set_default(WIDE, DESK)
        self.assertEqual((new.default(DESK), len(new.included(DESK))), (WIDE, 2))

    def test_unplugged_and_back(self):
        new = Settings()
        new.set_default(TALL, DESK)
        new.set_included(WIDE, DESK, False)
        alone = Layout([WIDE])
        self.assertEqual(new.included(alone), (WIDE,), "the only one there is used")
        self.assertEqual(new.default(alone), WIDE)
        self.assertTrue(new.default_is_missing(alone))
        self.assertEqual(new.not_connected(alone), ["Tall 27"])
        self.assertEqual((new.default(DESK), new.included(DESK)), (TALL, (TALL,)))
        self.assertFalse(new.default_is_missing(DESK))

    def test_other_socket_and_turned(self):
        new = Settings()
        new.set_included(TALL, DESK, False)
        moved = Monitor("DP-3", Rect(3440, 0, 2560, 1440), 1.25, "AAA", "Tall 27")
        desk = Layout([WIDE, moved])
        self.assertFalse(new.is_included(moved, desk))
        new.set_default(moved, desk)
        self.assertEqual(list(new.monitors), [moved.key], "one entry, not two")

    def test_two_of_a_kind_stay_apart(self):
        # Both report the same serial number too, which is why that is not used at all.
        a, b = Monitor("DP-1", Rect(0, 0, 10, 10), 1, "X", "Same"), Monitor("DP-2", Rect(10, 0, 10, 10), 1, "X", "Same")
        desk, new = Layout([a, b]), Settings()
        new.set_included(b, desk, False)
        self.assertEqual((new.is_included(a, desk), new.is_included(b, desk)), (True, False))
        new.set_default(a, desk)
        self.assertEqual(new.default(desk), a)

    def test_no_name(self):
        a, b = Monitor("X-1", Rect(0, 0, 10, 10)), Monitor("X-2", Rect(10, 0, 10, 10))
        new = Settings()
        new.set_included(a, Layout([a, b]), False)
        self.assertTrue(new.is_included(b, Layout([b])), "monitors without a model are only known by their socket")


class Names(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_name(self):
        name = naming.stem(datetime(2026, 12, 28, 9, 5, 7))
        self.assertEqual(name, "Screenshot 2026-12-28 09-05-07")
        self.assertFalse(set(name) & set('<>:"/\\|?*'), "Windows would refuse it")

    def test_never_overwrites(self):
        paths = [naming.write_new(self.folder / "new", "A", bytes([i])) for i in range(4)]
        self.assertEqual([p.name for p in paths], ["A.png", "A (2).png", "A (3).png", "A (4).png"])
        self.assertEqual([p.read_bytes() for p in paths], [b"\0", b"\1", b"\2", b"\3"])

    def test_at_the_same_moment(self):
        found = []
        threads = [threading.Thread(target=lambda n=n: found.append(naming.write_new(self.folder, "A", bytes([n]) * 9)))
                   for n in range(12)]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual(len(set(found)), 12)
        self.assertEqual({p.read_bytes()[0] for p in found}, set(range(12)))

    def test_full_disk_leaves_nothing(self):
        real = Path.open

        class Full:
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.handle.close()

            def write(self, data):
                self.handle.write(data[:1])
                raise OSError(28, "No space left on device")

        def full(path, *args, **kwargs):
            return Full(real(path, *args, **kwargs))
        with mock.patch.object(Path, "open", full), self.assertRaises(OSError):
            naming.write_new(self.folder, "A", b"x")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_marked(self):
        for name, wanted in (("A", "A marked"), ("A (2)", "A marked"), ("A marked", "A marked"), ("A marked (3)", "A marked")):
            self.assertEqual(naming.marked_stem(Path(f"/x/{name}.png")), wanted)

    def test_reserve_looks_at_both_endings(self):
        (self.folder / "R.mp4").write_bytes(b"old")
        first = naming.reserve(self.folder, "R", ".mkv", ".mp4")
        self.assertEqual(first.name, "R (2).mkv")
        self.assertEqual(naming.reserve(self.folder, "R", ".mkv", ".mp4").name, "R (3).mkv")
        self.assertEqual((self.folder / "R.mp4").read_bytes(), b"old")

    def test_replace_after_asking(self):
        target = self.folder / "a.jpg"
        target.write_bytes(b"old")
        naming.replace_file(target, b"new")
        self.assertEqual((target.read_bytes(), len(list(self.folder.iterdir()))), (b"new", 1))
        with mock.patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
            naming.replace_file(target, b"newer")
        self.assertEqual((target.read_bytes(), len(list(self.folder.iterdir()))), (b"new", 1))

    def test_recent(self):
        for name in ("Screenshot 2026-12-28 09-05-07.png", "Screenshot 2026-12-28 09-05-07 marked.png",
                     "Recording 2026-12-28 10-00-00.mp4", "Holiday.png", "Screenshot 2026-12-28 09-05-08.txt"):
            (self.folder / name).write_bytes(b"x")
        (self.folder / "Recording 2026-12-28 11-00-00.mkv").touch()  # reserved, nothing in it yet
        found = recents.newest([self.folder, self.folder, self.folder / "not there"])
        self.assertEqual(sorted(i.when for i in found), ["Dec 28, 09:05", "Dec 28, 09:05 marked", "Dec 28, 10:00"])
        self.assertEqual([i.video for i in found].count(True), 1)
        busy = self.folder / "Recording 2026-12-28 10-00-00.mp4"
        self.assertEqual(len(recents.newest([self.folder], busy={busy})), 2)

    def test_the_date_in_words(self):
        named = recents.Recent(Path("Screenshot 2026-12-28 09-05-08 marked.png"), 0.0, False)
        self.assertEqual(named.date, "Dec 28, 2026, 09:05")
        changed = datetime(2026, 3, 4, 5, 6).timestamp()  # no such month in the name, so the time of the file counts
        self.assertEqual(recents.Recent(Path("Screenshot 2026-99-28 09-05-08.png"), changed, False).date, "Mar 04, 2026, 05:06")


class Browsing(unittest.TestCase):
    def setUp(self):
        self.items = [recents.Recent(Path(name), 0.0, False) for name in "abcd"]

    def names(self, browse):
        return "".join(i.path.name for i in browse.items), browse.item.path.name if browse.items else ""

    def test_steps_stop_at_both_ends(self):
        browse = recents.Browse(self.items, self.items[2])
        self.assertTrue(browse.step(1))
        self.assertEqual((browse.can(1), browse.step(1), browse.item), (False, False, self.items[3]))
        for _ in range(3):
            self.assertTrue(browse.step(-1))
        self.assertEqual((browse.can(-1), browse.step(-1), browse.item), (False, False, self.items[0]))

    def test_taking_one_out_shows_the_next_or_the_last(self):
        for at, wanted in ((0, ("bcd", "b")), (1, ("acd", "c")), (3, ("abc", "c"))):
            browse = recents.Browse(self.items, self.items[at])
            self.assertEqual(browse.remove(self.items[at]), at)
            self.assertEqual(self.names(browse), wanted)
            browse.put_back(self.items[at], at)
            self.assertEqual(self.names(browse), ("abcd", "abcd"[at]))
        browse = recents.Browse(self.items, self.items[2])
        browse.remove(self.items[0])  # not the one that is shown
        self.assertEqual(self.names(browse), ("bcd", "c"))

    def test_the_only_one(self):
        browse = recents.Browse(self.items[:1], self.items[0])
        self.assertEqual((browse.can(1), browse.can(-1), browse.remove(self.items[0]), browse.items), (False, False, 0, []))
        browse.put_back(self.items[0], 0)
        self.assertEqual(self.names(browse), ("a", "a"))


if __name__ == "__main__":
    unittest.main()
