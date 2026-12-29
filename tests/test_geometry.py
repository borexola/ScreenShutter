import unittest

from screenshutter import geometry, pixels
from screenshutter.geometry import Layout, LayoutMismatch, Monitor, Rect

WIDE = Monitor("DP-1", Rect(0, 577, 3440, 1440), 1, "AAA", "Wide 34", True)
TALL = Monitor("HDMI-2", Rect(3440, 0, 1440, 2560), 1, "AAA", "Tall 27")
DESK = Layout([TALL, WIDE])
PICTURE = (4880, 2560)


def place(x, y):
    return x % 256, y % 256, x // 256 * 13 + y // 256 * 5 & 255


class TwoMonitorsOneTurned(unittest.TestCase):
    def test_numbers_go_from_left_to_right(self):
        self.assertEqual([m.connector for m in DESK.monitors], ["DP-1", "HDMI-2"])
        self.assertEqual((DESK.number(WIDE), DESK.number(TALL)), (1, 2))
        self.assertIs(DESK.by_number(2), TALL)
        self.assertIsNone(DESK.by_number(0))
        self.assertIsNone(DESK.by_number(3))

    def test_bounds_and_corners(self):
        self.assertEqual(DESK.bounds, Rect(0, 0, 4880, 2560))
        self.assertIsNone(DESK.at(100, 100))  # nothing is up there
        self.assertIs(DESK.at(3439.9, 600), WIDE)
        self.assertIs(DESK.at(3440, 600), TALL)

    def test_area_includes_both_ends(self):
        selection = DESK.select((110.7, 700.2), (100.1, 690.9))
        self.assertEqual(selection.box, (100, 113, 111, 124))
        self.assertEqual(selection.size, (11, 11))
        self.assertEqual(selection.rect, Rect(100, 690, 11, 11))

    def test_last_row_and_column_can_be_reached(self):
        self.assertEqual(DESK.select((3400, 2000), (3439.99, 2016.99)).size, (40, 17))
        whole = DESK.select((3440, 0), (4879.99, 2559.99))
        self.assertEqual((whole.size, whole.monitors), ((1440, 2560), (TALL,)))

    def test_area_over_both(self):
        selection = DESK.select((3400, 600), (3500, 500))
        self.assertEqual(selection.monitors, (WIDE, TALL))
        self.assertEqual(selection.size, (101, 101))
        shot = DESK.shot(selection, PICTURE)
        self.assertEqual(shot.size, (101, 101))
        wide, tall = shot.pieces
        self.assertEqual(wide.at, (0, 77))  # the corner above the wide monitor stays empty
        self.assertEqual(wide.crop, (3400, 0, 3440, 24))
        self.assertEqual(tall.at, (40, 0))
        self.assertEqual(tall.crop, (0, 500, 61, 601))

    def test_a_drag_may_leave_the_monitors(self):
        self.assertEqual(DESK.select((3300, 700), (3300, -50)).size, (1, 124))
        self.assertIsNone(DESK.select((10, 10), (300, 300)))

    def test_left_out_monitor_is_not_in_it(self):
        selection = DESK.select((3400, 600), (3500, 700), (WIDE,))
        self.assertEqual((selection.monitors, selection.size), ((WIDE,), (40, 101)))
        self.assertIsNone(DESK.select((3500, 600), (3600, 700), (WIDE,)))

    def test_all(self):
        shot = DESK.shot(DESK.whole(DESK.monitors), PICTURE)
        self.assertEqual(shot.size, (4880, 2560))
        self.assertEqual([p.at for p in shot.pieces], [(0, 577), (3440, 0)])
        self.assertEqual([p.source for p in shot.pieces], [(0, 577, 3440, 2017), (3440, 0, 4880, 2560)])

    def test_wrong_picture_is_refused(self):
        with self.assertRaises(LayoutMismatch):
            DESK.picture_scale((3440, 1440))

    def test_nothing_connected(self):
        with self.assertRaises(LayoutMismatch):
            Layout([])


class OtherLayouts(unittest.TestCase):
    def test_places_left_of_and_above_zero(self):
        left, main = Monitor("A", Rect(-1920, -200, 1920, 1080)), Monitor("B", Rect(0, 0, 1920, 1080))
        desk = Layout([main, left])
        self.assertEqual(desk.number(left), 1)
        selection = desk.select((-10, 5), (9, 14))
        self.assertEqual(selection.size, (20, 10))
        pieces = desk.shot(selection, (3840, 1280)).pieces
        self.assertEqual([(p.crop, p.at) for p in pieces], [((1910, 205, 1920, 215), (0, 0)), ((0, 5, 10, 15), (10, 0))])
        self.assertEqual(desk.source(left, (3840, 1280)), (0, 0, 1920, 1080))

    def test_mixed_scale_keeps_the_own_pixels_of_one_monitor(self):
        fine = Monitor("A", Rect(0, 0, 1280, 720), 2)
        plain = Monitor("B", Rect(1280, 0, 1920, 1080), 1)
        desk = Layout([fine, plain])
        size = (6400, 2160)  # GNOME enlarges everything to 200 %
        self.assertEqual(desk.picture_scale(size), 2)
        one = desk.whole([plain])
        self.assertEqual((one.size, one.scale), ((1920, 1080), 1))
        piece = desk.shot(one, size).pieces[0]
        self.assertEqual((piece.source, piece.size), ((2560, 0, 6400, 2160), (1920, 1080)))
        self.assertEqual(desk.whole([fine]).size, (2560, 1440))
        both = desk.select((1270, 10), (1289.9, 19.9))
        self.assertEqual((both.size, both.scale), ((40, 20), 2))

    def test_mixed_scale_pixels(self):
        from PIL import Image
        fine = Monitor("A", Rect(0, 0, 10, 10), 2)
        plain = Monitor("B", Rect(10, 0, 20, 10), 1)
        desk = Layout([fine, plain])
        picture = Image.new("RGBA", (60, 20))
        own = Image.new("RGBA", (20, 10))
        own.putdata([(x * 9, y * 20, 7, 255) for y in range(10) for x in range(20)])
        picture.paste(own.resize((40, 20), Image.Resampling.NEAREST), (20, 0))
        shot = pixels.cut(picture, desk.shot(desk.whole([plain]), picture.size))
        self.assertEqual(shot.tobytes(), own.tobytes())

    def test_fractional_scale(self):
        a = Monitor("A", Rect(0, 0, 2048, 1152), 1.25)  # 2560 x 1440
        b = Monitor("B", Rect(2048, 0, 1920, 1080), 1)
        desk = Layout([a, b])
        size = (round(3968 * 1.25), 1440)
        self.assertEqual(desk.picture_scale(size), 1.25)
        self.assertEqual(desk.whole([a]).size, (2560, 1440))
        self.assertEqual(desk.whole([b]).size, (1920, 1080))
        self.assertEqual(desk.select((0, 0), (2047.99, 1151.99)).size, (2560, 1440))

    def test_gtk_scale_of_a_turned_monitor(self):
        try:
            from screenshutter.monitors import scale_from_gtk
        except (ImportError, ValueError):
            self.skipTest("GTK is not here")
        for reported, width, height, wanted in ((2560 / 1440, 1440, 2560, 1), (2560 / 1152, 1152, 2048, 1.25),
                                                (1.25, 2752, 1152, 1.25), (1, 3440, 1440, 1)):
            self.assertAlmostEqual(scale_from_gtk(reported, width, height), wanted)

    def test_three_monitors(self):
        desk = Layout([Monitor(n, Rect(x, y, 1000, 500)) for n, x, y in (("C", 1000, 500), ("A", 0, 0), ("B", 1000, 0))])
        self.assertEqual([m.connector for m in desk.monitors], ["A", "B", "C"])
        selection = desk.select((900, 400), (1100, 600))
        self.assertEqual(len(selection.monitors), 3)
        self.assertEqual([p.at for p in desk.shot(selection, (2000, 1000)).pieces], [(0, 0), (100, 0), (100, 100)])

    def test_primary_without_a_mark(self):
        self.assertEqual(Layout([TALL]).primary, TALL)
        self.assertEqual(DESK.primary, WIDE)

    def test_map(self):
        scale, left, top = geometry.fit(DESK.bounds, 488, 300)
        self.assertAlmostEqual(scale, 0.1)
        self.assertAlmostEqual(left, 0)
        self.assertAlmostEqual(top, 22)


class ShownLarge(unittest.TestCase):
    def test_a_small_picture_keeps_its_size(self):
        self.assertEqual(geometry.shown((100, 50), (900, 600)), (400, 275, 100, 50))
        self.assertEqual(geometry.shown((100, 50), (900, 600), 2.0), (425, 287.5, 50, 25), "on a dense screen too")

    def test_a_large_one_fits_and_starts_on_a_whole_pixel(self):
        for size in ((4880, 2560), (3440, 30), (31, 9000), (901, 601), (1, 1), (20000, 1)):
            for dense in (1.0, 1.25, 2.0):
                left, top, width, height = geometry.shown(size, (900, 600), dense)
                self.assertEqual((width <= 900.01, height <= 600.01), (True, True), size)
                self.assertLessEqual(width, max(1, size[0]) / dense + 1e-9)
                self.assertGreaterEqual(min(width, height) * dense, 1 - 1e-9, "never thinner than a pixel")
                for place in (left, top):
                    self.assertAlmostEqual(place * dense, round(place * dense))


class Pixels(unittest.TestCase):
    def test_every_kind_of_damage_is_one_error(self):
        import random

        from PIL import Image
        good = pixels.png(Image.effect_noise((60, 40), 90).convert("RGBA"))
        self.assertEqual(pixels.load_bytes(good).size, (60, 40))
        bad = [b"", b"hello", good[:50], good[:len(good) // 2], good[:16] + b"\xff" * 8 + good[24:]]
        chance = random.Random(1)
        for _ in range(300):
            data = bytearray(good)
            for _ in range(4):
                data[chance.randrange(8, len(data))] = chance.randrange(256)
            bad.append(bytes(data))
        failed = 0
        for data in bad:
            try:
                pixels.load_bytes(data)
            except ValueError:
                failed += 1
        self.assertGreater(failed, 200)

    def test_every_pixel_of_an_area_over_both(self):
        from PIL import Image
        wide, tall = Monitor("A", Rect(0, 7, 40, 20)), Monitor("B", Rect(40, 0, 20, 40))
        desk = Layout([wide, tall])
        picture = Image.new("RGBA", (60, 40))
        picture.putdata([(*place(x, y), 255) if desk.at(x, y) else (9, 9, 9, 255) for y in range(40) for x in range(60)])
        selection = desk.select((30, 2), (49, 30))
        shot = pixels.cut(picture, desk.shot(selection, picture.size))
        for y in range(shot.height):
            for x in range(shot.width):
                at = 30 + x, 2 + y
                self.assertEqual(shot.getpixel((x, y)), (*place(*at), 255) if desk.at(*at) else (0, 0, 0, 0), at)


if __name__ == "__main__":
    unittest.main()
