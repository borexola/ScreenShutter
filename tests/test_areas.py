"""The same area again, and changing an area with the mouse and the arrow keys."""
import json
import tempfile
import unittest
from pathlib import Path

from screenshutter.areas import KEEP, Areas
from screenshutter.geometry import Layout, Monitor, Rect, grip

WIDE = Monitor("DP-1", Rect(0, 500, 3000, 1400), 1, "AAA", "Wide", True)
TALL = Monitor("HDMI-1", Rect(3000, 0, 1400, 2500), 1, "BBB", "Tall")
SHARP = Monitor("DP-2", Rect(0, 0, 1536, 864), 1.25, "CCC", "Sharp", True)
DESK = Layout([WIDE, TALL])


class Again(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "areas.json"
        self.areas = Areas(self.path)
        self.area = DESK.select((2900, 700), (3200, 900))

    def test_nothing_yet(self):
        selection, why = self.areas.find(DESK)
        self.assertIsNone(selection)
        self.assertIn("Pick one first", why)

    def test_it_is_still_there_after_a_new_start(self):
        self.areas.remember(DESK, self.area)
        self.assertEqual(Areas(self.path).find(DESK), (self.area, ""))

    def test_exact_with_a_scale(self):
        for scale in (1.25, 1.5, 1.7518, 2):
            sharp = Layout([Monitor("DP-2", Rect(0, 0, round(1920 / scale), round(1080 / scale)), scale, "CCC", "Sharp", True)])
            area = sharp.select((33.3, 41.7), (500.2, 333.9))
            self.areas.remember(sharp, area)
            self.assertEqual(Areas(self.path).find(sharp), (area, ""), scale)

    def test_a_monitor_that_is_gone_is_named_and_nothing_else_is_taken(self):
        self.areas.remember(DESK, self.area)
        selection, why = self.areas.find(Layout([WIDE]))
        self.assertIsNone(selection)
        self.assertIn(TALL.name, why)
        self.assertNotIn(WIDE.name, why)

    def test_the_same_monitors_in_other_places(self):
        self.areas.remember(DESK, self.area)
        other = Layout([WIDE, Monitor("HDMI-1", Rect(3000, 300, 1400, 2500), 1, "BBB", "Tall")])
        selection, why = self.areas.find(other)
        self.assertIsNone(selection)
        self.assertIn("arranged differently", why)

    def test_each_arrangement_keeps_its_own(self):
        alone, small = Layout([WIDE]), Layout([WIDE]).select((10, 600), (20, 610))
        self.areas.remember(DESK, self.area)
        self.areas.remember(alone, small)
        self.assertEqual(self.areas.find(DESK)[0], self.area)
        self.assertEqual(self.areas.find(alone)[0], small)

    def test_a_monitor_that_is_left_out(self):
        self.areas.remember(DESK, self.area)
        selection, why = self.areas.find(DESK, (WIDE,))
        self.assertIsNone(selection)
        self.assertIn("left out", why)

    def test_only_the_last_arrangements_are_kept(self):
        for x in range(KEEP + 5):
            layout = Layout([WIDE, Monitor("HDMI-1", Rect(3000, x, 1400, 2500), 1, "BBB", "Tall")])
            self.areas.remember(layout, layout.select((10, 600), (20, 610)))
        self.assertEqual(len(json.loads(self.path.read_text())), KEEP)

    def test_a_damaged_file_never_gives_an_area(self):
        self.areas.remember(DESK, self.area)
        good = json.loads(self.path.read_text())[0]
        for key, value in (("box", [5, 5, 5, 9]), ("box", [0, 0, 99999, 99999]), ("box", ["a"]), ("box", None), ("scale", 2),
                           ("scale", "x"), ("origin", [7, 7]), ("monitors", []), ("monitors", [{"key": "nobody"}]), ("monitors", 3)):
            self.path.write_text(json.dumps([{**good, key: value}]))
            selection, why = Areas(self.path).find(DESK)
            self.assertIsNone(selection, (key, value))
            self.assertTrue(why)
        for text in ("", "{", "{}", "[1, 2]", "null"):
            self.path.write_text(text)
            self.assertIsNone(Areas(self.path).find(DESK)[0], text)


class Adjusting(unittest.TestCase):
    def setUp(self):
        self.area = DESK.select((100, 600), (299, 699))  # 200 x 100

    def test_moving_by_one_pixel(self):
        self.assertEqual(DESK.moved(self.area, 1, 0).rect, Rect(101, 600, 200, 100))
        self.assertEqual(DESK.moved(self.area, 0, -1).rect, Rect(100, 599, 200, 100))

    def test_one_pixel_of_a_scaled_monitor(self):
        sharp = Layout([SHARP])
        area = sharp.select((100, 100), (200, 200))
        moved = sharp.moved(area, 1, 0)
        self.assertEqual((moved.box[0], moved.size), (area.box[0] + 1, area.size))
        self.assertEqual(sharp.pulled(area, "e", 1, 0).size, (area.size[0] + 1, area.size[1]))

    def test_moving_stops_at_the_edge_and_keeps_the_size(self):
        self.assertEqual(DESK.moved(self.area, -500, 0).rect, Rect(0, 600, 200, 100))
        far = DESK.moved(self.area, 99999, 0)
        self.assertEqual((far.rect.right, far.size), (4400, (200, 100)))

    def test_moving_over_the_border_takes_the_other_monitor_along(self):
        self.assertEqual(set(DESK.moved(self.area, 2800, 0).monitors), {WIDE, TALL})

    def test_pulling_each_edge(self):
        for edges, box in (("e", Rect(100, 600, 205, 100)), ("w", Rect(105, 600, 195, 100)), ("s", Rect(100, 600, 200, 107)),
                           ("n", Rect(100, 607, 200, 93)), ("se", Rect(100, 600, 205, 107)), ("nw", Rect(105, 607, 195, 93))):
            self.assertEqual(DESK.pulled(self.area, edges, 5, 7).rect, box, edges)

    def test_pulling_past_the_other_edge(self):
        self.assertEqual(DESK.pulled(self.area, "e", -250, 0).rect, Rect(50, 600, 50, 100))
        self.assertEqual(DESK.pulled(self.area, "e", -200, 0).size[0], 1)

    def test_pulling_never_leaves_the_monitors(self):
        for edges, across, down in (("nw", -9999, -9999), ("se", 9999, 9999), ("ne", 9999, -9999)):
            rect = DESK.pulled(self.area, edges, across, down).rect
            self.assertTrue(rect.x >= 0 and rect.y >= 0 and rect.right <= 4400 and rect.bottom <= 2500, rect)

    def test_what_the_pointer_takes_hold_of(self):
        box = Rect(100, 100, 200, 100)
        for at, what in (((100, 150), "w"), ((95, 150), "w"), ((300, 200), "se"), ((200, 100), "n"), ((200, 150), "move"),
                         ((50, 150), ""), ((302, 97), "ne")):
            self.assertEqual(grip(box, *at), what, at)

    def test_a_small_box_can_still_be_moved(self):
        self.assertEqual(grip(Rect(100, 100, 12, 12), 106, 106), "move")


if __name__ == "__main__":
    unittest.main()
