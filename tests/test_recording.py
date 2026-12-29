import unittest

from screenshutter import recording as r
from screenshutter.geometry import Layout, Monitor, Rect
from screenshutter.recording import SECOND, Pauses, Progress, State

WIDE = Monitor("DP-1", Rect(0, 577, 3440, 1440), 1, "AAA", "Wide", True)
TALL = Monitor("HDMI-2", Rect(3440, 0, 1440, 2560), 1, "AAA", "Tall")
DESK = Layout([WIDE, TALL])


class States(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.progress = Progress(lambda: self.now)

    def go(self, *states):
        return [self.progress.go(s) for s in states]

    def test_the_clock_waits_while_the_menu_is_open(self):
        self.go(State.ASKING, State.COUNTDOWN, State.RECORDING)
        self.now += 5
        self.progress.hold(True)
        self.progress.hold(True)
        self.now += 30
        self.assertEqual((self.progress.elapsed, self.progress.state), (5, State.RECORDING))
        self.progress.hold(False)
        self.progress.hold(False)
        self.now += 2
        self.assertEqual(self.progress.elapsed, 7)

    def test_paused_or_stopped_out_of_the_menu(self):
        self.go(State.ASKING, State.COUNTDOWN, State.RECORDING)
        self.now += 5
        self.progress.hold(True)
        self.now += 3
        self.go(State.PAUSED)
        self.progress.hold(False)  # the menu closes after the click; the pause stays a pause
        self.now += 10
        self.assertEqual(self.progress.elapsed, 5)
        self.go(State.RECORDING)
        self.now += 1
        self.assertEqual(self.progress.elapsed, 6)

    def test_time_without_the_pauses(self):
        self.go(State.ASKING, State.COUNTDOWN, State.RECORDING)
        self.now += 10
        self.go(State.PAUSED)
        self.now += 100
        self.assertEqual(self.progress.elapsed, 10)
        self.go(State.RECORDING)
        self.now += 5
        self.assertEqual(self.progress.elapsed, 15)
        self.go(State.FINISHING)
        self.now += 60
        self.assertEqual(self.progress.elapsed, 15)
        self.go(State.IDLE, State.ASKING, State.RECORDING)
        self.now += 1
        self.assertEqual(self.progress.elapsed, 1, "the next one starts at zero")

    def test_what_cannot_follow_is_ignored(self):
        self.assertEqual(self.go(State.PAUSED, State.FINISHING, State.RECORDING), [False] * 3)
        self.go(State.ASKING, State.RECORDING, State.FINISHING)
        self.assertEqual(self.go(State.FINISHING, State.PAUSED, State.RECORDING), [False] * 3, "stop pressed twice")
        self.assertEqual(self.progress.state, State.FINISHING)

    def test_cancel_and_stop_while_paused(self):
        self.assertEqual(self.go(State.ASKING, State.IDLE), [True, True])
        self.assertEqual(self.go(State.ASKING, State.COUNTDOWN, State.RECORDING, State.PAUSED, State.FINISHING), [True] * 5)

    def test_text(self):
        self.assertEqual([r.time_text(s) for s in (0, 59.9, 61, 3600 * 11 + 62)], ["00:00", "00:59", "01:01", "11:01:02"])


class PausesAreCutOut(unittest.TestCase):
    def test_even_frames(self):
        pauses, frame = Pauses(30), SECOND // 30
        pauses.pause(0)
        pauses.resume(10 * frame - 5)
        times = [pauses.place(n * frame) for n in range(40)]
        self.assertEqual(times[:10], [None] * 10)
        self.assertEqual(times[10:12], [0, frame])
        pauses.pause(40 * frame - 100)
        pauses.resume(70 * frame - 100)
        self.assertEqual(pauses.place(39 * frame), 29 * frame)
        self.assertIsNone(pauses.place(40 * frame))
        self.assertIsNone(pauses.place(69 * frame))
        self.assertEqual(pauses.place(70 * frame), 30 * frame, "goes on where it stopped")

    def test_twice(self):
        pauses = Pauses(60)
        pauses.pause(SECOND), pauses.pause(2 * SECOND)
        pauses.resume(3 * SECOND), pauses.resume(9 * SECOND)
        self.assertEqual(len(pauses.cuts), 1)
        self.assertAlmostEqual(pauses.place(4 * SECOND), 2 * SECOND, delta=2 * pauses.frame)


class Places(unittest.TestCase):
    def test_all_monitors(self):
        plan = r.plan(DESK, DESK.whole(DESK.monitors))
        self.assertEqual(plan.size, (4880, 2560))
        self.assertEqual([(i.monitor.connector, i.size, i.crop, i.at) for i in plan.inputs], [
            ("DP-1", (3440, 1440), (0, 0, 3440, 1440), (0, 577)), ("HDMI-2", (1440, 2560), (0, 0, 1440, 2560), (3440, 0))])

    def test_area_with_odd_size(self):
        plan = r.plan(DESK, DESK.select((100, 700), (300, 850)))  # 201 x 151
        self.assertEqual(plan.size, (200, 150))
        self.assertEqual(plan.inputs[0].crop, (100, 123, 300, 273))

    def test_area_over_both(self):
        plan = r.plan(DESK, DESK.select((3340, 600), (3540, 800)))
        self.assertEqual(plan.size, (200, 200))
        self.assertEqual([(i.crop, i.at) for i in plan.inputs], [((3340, 23, 3440, 223), (0, 0)), ((0, 600, 100, 800), (100, 0))])

    def test_area_in_an_empty_corner_too(self):
        plan = r.plan(DESK, DESK.select((3340, 500), (3539, 699)))
        self.assertEqual([(i.crop, i.at) for i in plan.inputs], [((3340, 0, 3440, 123), (0, 77)), ((0, 500, 100, 700), (100, 0))])

    def test_mixed_scale(self):
        fine, plain = Monitor("A", Rect(0, 0, 1280, 720), 2), Monitor("B", Rect(1280, 0, 1920, 1080), 1)
        desk = Layout([fine, plain])
        self.assertEqual(r.plan(desk, desk.whole([plain])).inputs[0].size, (1920, 1080))
        both = r.plan(desk, desk.whole(desk.monitors))
        self.assertEqual((both.size, both.inputs[1].size, both.inputs[1].at), ((6400, 2160), (3840, 2160), (2560, 0)))

    def test_too_small(self):
        with self.assertRaises(r.TooSmall):
            r.plan(DESK, DESK.select((100, 700), (110, 900)))

    def test_streams_in_any_order(self):
        streams = [(71, {"position": (3440, 0), "size": (1440, 2560)}), (70, {"position": (0, 577), "size": (3440, 1440)})]
        found = r.match_streams(DESK, streams)
        self.assertEqual(found, {"DP-1": 70, "HDMI-2": 71})
        self.assertEqual(r.missing([WIDE, TALL], r.match_streams(DESK, streams[:1])), [WIDE])
        self.assertEqual(r.match_streams(DESK, [(5, {})]), {}, "a window, not a monitor")
        self.assertEqual(r.match_streams(Layout([WIDE]), [(5, {})]), {"DP-1": 5})

    def test_disk(self):
        self.assertFalse(r.room_to_start(1024 * r.MIB))
        self.assertTrue(r.room_to_start(3000 * r.MIB))
        self.assertFalse(r.room_to_go_on(100 * r.MIB))
        self.assertFalse(r.room_to_convert(1000 * r.MIB, 990 * r.MIB))
        self.assertTrue(r.room_to_convert(2000 * r.MIB, 990 * r.MIB))


class Commands(unittest.TestCase):
    def test_words(self):
        from screenshutter.__main__ import understand
        for words, wanted in (("", ("main", None)), ("shot", ("shot", None)), ("monitor 2", ("take", "monitor:2")),
                              ("monitor", ("take", "monitor")), ("all", ("take", "all")), ("record", ("record", "")),
                              ("record monitor 1", ("record", "monitor:1")), ("record stop", ("record", "stop")),
                              ("record all", ("record", "all")), ("ruler", ("ruler", None)), ("monitor x", None),
                              ("record monitor", None), ("nonsense", None)):
            self.assertEqual(understand(words.split()), wanted, words)


if __name__ == "__main__":
    unittest.main()
