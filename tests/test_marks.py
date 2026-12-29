import io
import math
import unittest
import zlib

from PIL import Image, ImageDraw

from screenshutter import marks, pixels, ruler
from screenshutter.marks import History, Mark


def text_picture(text, box=(0, 0, 160, 40)):
    image = Image.new("RGBA", (200, 60), "white")
    ImageDraw.Draw(image).text((10, 10), text, fill="black", font_size=24)
    return image


class Ruler(unittest.TestCase):
    def test_measures_edges(self):
        found = ruler.measure((100, 50), (220, 50))
        self.assertEqual((found.text, found.details), ("120 px", "120 × 0   ·   0°"))
        self.assertEqual(ruler.measure((0, 0), (3439.99, 0)).width, 3440, "the whole width of a screen")

    def test_length_and_angle(self):
        found = ruler.measure((0, 0), (300, -400))
        self.assertEqual((found.length, found.text), (500, "500 px"))
        self.assertEqual(found.angle, 53.1)
        self.assertEqual(ruler.measure((0, 0), (0, 77)).angle, 90)
        self.assertEqual(ruler.measure((50, 0), (0, 0)).angle, 0, "level is level, also from right to left")
        self.assertEqual(ruler.measure((0, 0), (10, 10)).angle, 135)
        self.assertEqual(ruler.measure((0, 0), (1, 1)).text, "1.4 px")

    def test_real_pixels_on_a_scaled_monitor(self):
        self.assertEqual(ruler.measure((10, 10), (110, 10), 1.5).width, 150)

    def test_lock(self):
        self.assertEqual(ruler.lock((0, 0), (100, 9)), (100, 0))
        self.assertEqual(ruler.lock((5, 5), (8, -95)), (5, -95))
        self.assertEqual(ruler.lock((0, 0), (-100, 80)), (-90, 90))
        for x, y in ((100, 80), (-3, -50), (7, -7), (-9, 1)):
            end = ruler.lock((0, 0), (x, y))
            self.assertAlmostEqual(math.degrees(math.atan2(end[1], end[0])) % 45, 0)
        self.assertEqual(ruler.lock((4, 4), (4, 4)), (4, 4))
        self.assertEqual(ruler.square((0, 0), (-10, 4)), (-10, 10))


class Finding(unittest.TestCase):
    def test_lines(self):
        line = Mark(marks.ARROW, ((0, 0), (100, 0)), size=4)
        self.assertTrue(marks.on(line, 50, 3, 1.5))
        self.assertFalse(marks.on(line, 50, 9, 1.5))
        self.assertFalse(marks.on(line, 110, 0, 1.5))
        pen = Mark(marks.PEN, ((0, 0), (50, 50), (100, 0)), size=2)
        self.assertTrue(marks.on(pen, 75, 25, 2))
        self.assertFalse(marks.on(pen, 50, 20, 2))

    def test_frames(self):
        box = Mark(marks.BOX, ((100, 100), (0, 0)), size=2)
        self.assertTrue(marks.on(box, 0, 50, 2))
        self.assertFalse(marks.on(box, 50, 50, 2))
        round_ = Mark(marks.ELLIPSE, ((0, 0), (100, 40)), size=2)
        self.assertTrue(marks.on(round_, 50, 0, 2))
        self.assertFalse(marks.on(round_, 1, 1, 2), "the corner of the frame is not on the ellipse")

    def test_top_one_first_and_inside_last(self):
        under = Mark(marks.HIDE, ((0, 0), (50, 50)))
        frame = Mark(marks.BOX, ((0, 0), (100, 100)))
        step = Mark(marks.STEP, ((30, 30),), size=10, number=1)
        items = (under, frame, step)
        self.assertEqual(marks.stack(items, 30, 30, 2, True), [2, 0, 1])
        self.assertEqual(marks.stack(items, 10, 10, 2, True)[0], 0, "what is inside a frame can be reached")
        self.assertEqual(marks.stack(items, 80, 80, 2, True), [1], "an empty place inside means the frame")
        self.assertEqual(marks.stack(items, 80, 80, 2), [], "but with a drawing tool that place is free to draw in")
        self.assertEqual(marks.stack(items, 100, 60, 2), [1], "and the line of the frame is not")
        self.assertEqual(marks.stack(items, 300, 300, 2, True), [])

    def test_whole_marks(self):
        """Text, steps, hidden places and highlighted lines are taken anywhere on them."""
        for mark, place in ((Mark(marks.TEXT, ((0, 0),), size=20, text="hello", extent=(80, 24)), (40, 12)),
                            (Mark(marks.STEP, ((40, 12),), size=20, number=1), (45, 20)),
                            (Mark(marks.HIDE, ((0, 0), (80, 24))), (40, 12)),
                            (Mark(marks.HIGHLIGHT, ((0, 12), (80, 12)), size=4), (40, 20))):
            self.assertEqual(marks.stack((mark,), *place, 1), [0], mark.kind)

    def test_steps_side_by_side(self):
        """The next number can be placed right beside the last one, also while that is selected."""
        step = Mark(marks.STEP, ((100, 100),), size=28, number=1)
        for turn in range(0, 360, 15):
            x, y = (100 + 2 * step.radius * f(math.radians(turn)) for f in (math.cos, math.sin))
            self.assertEqual(marks.stack((step,), x, y, 4), [])
            self.assertIsNone(marks.handle_at(step, x, y, 10.4, 26), turn)

    def test_the_next_line_can_be_highlighted(self):
        line = Mark(marks.HIGHLIGHT, ((50, 100), (90, 101), (300, 99)), size=4)
        self.assertEqual(marks.stack((line,), 50, 120, 4), [])
        self.assertIsNone(marks.handle_at(line, 50, 120, 10.4, 26))

    def test_going_down_and_around(self):
        under, seen, now = [7, 4, 1], [], None
        for _ in range(4):
            now = marks.following(under, now)
            seen.append(now)
        self.assertEqual(seen, [7, 4, 1, 7])
        self.assertEqual(marks.following(under, 3), 7, "something else was selected")
        self.assertIsNone(marks.following([], 3))

    def test_tab(self):
        self.assertEqual([marks.step_through(3, n) for n in (None, 0, 1, 2)], [0, 1, 2, 0])
        self.assertEqual([marks.step_through(3, n, True) for n in (None, 0, 1, 2)], [2, 2, 0, 1])
        self.assertIsNone(marks.step_through(0, None))


class Changing(unittest.TestCase):
    def test_move(self):
        self.assertEqual(marks.moved(Mark(marks.PEN, ((1, 2), (3, 4))), 10, -1).points, ((11, 1), (13, 3)))

    def test_every_handle_of_an_area(self):
        box = Mark(marks.BOX, ((10, 10), (30, 20)))
        for name, wanted in (("nw", (0, 0, 30, 20)), ("n", (10, 0, 30, 20)), ("ne", (10, 0, 100, 20)), ("e", (10, 10, 100, 20)),
                             ("se", (10, 10, 100, 90)), ("s", (10, 10, 30, 90)), ("sw", (0, 10, 30, 90)), ("w", (0, 10, 30, 20))):
            x, y = 100 if "e" in name else 0, 90 if "s" in name else 0
            self.assertEqual(marks.resized(box, name, x, y).box, wanted, name)
        self.assertEqual(marks.resized(box, "e", 0, 0).box, (0, 10, 10, 20), "pulled over the other side")

    def test_ends_of_a_line(self):
        line = Mark(marks.RULER, ((0, 0), (10, 0)))
        self.assertEqual(marks.handle_at(line, 9, 1, 3), "end")
        self.assertIsNone(marks.handle_at(line, 5, 0, 3))
        self.assertEqual(marks.resized(line, "start", 5, 5).points, ((5, 5), (10, 0)))

    def test_handles_can_always_be_told_apart(self):
        """At any zoom: every handle is the nearest one to itself, and the middle is free for moving."""
        shapes = [Mark(kind, ((10, 10), (10 + w, 10 + h)), size=3) for w, h in ((1, 1), (4, 40), (40, 4), (30, 30), (300, 200))
                  for kind in (marks.BOX, marks.ELLIPSE, marks.HIDE, marks.ARROW, marks.LINE, marks.RULER, marks.PEN, marks.HIGHLIGHT)]
        shapes += [Mark(marks.TEXT, ((10, 10),), size=10, text="a", extent=(6, 12)), Mark(marks.STEP, ((10, 10),), size=10)]
        for scale in (0.1, 0.5, 1, 4, 8):
            slack, apart = 10.4 / scale, 26 / scale
            for mark in shapes:
                places = marks.handles(mark, apart)
                for name, place in places.items():
                    self.assertEqual(marks.handle_at(mark, *place, slack, apart), name)
                    self.assertGreaterEqual(min([math.dist(place, other) for n, other in places.items() if n != name] or [apart]),
                                            apart - 1e-6)
                left, top, right, bottom = mark.box
                self.assertIsNone(marks.handle_at(mark, (left + right) / 2, (top + bottom) / 2, slack, apart), (mark, scale))

    def test_a_line_drawn_by_hand_has_two_ends(self):
        line = Mark(marks.HIGHLIGHT, ((0, 0), (50, 1), (100, 0)))
        self.assertEqual(set(marks.handles(line, 26)), {"start", "end"})
        turned = marks.resized(line, "end", 0, 200)
        self.assertEqual((turned.points[0], turned.points[-1]), ((0, 0), (0, 200)))
        self.assertAlmostEqual(turned.points[1][1], 100)
        self.assertEqual(marks.resized(line, "start", -100, 0).points[-1], (100, 0))

    def test_shift_keeps_the_shape(self):
        box = Mark(marks.BOX, ((10, 10), (50, 30)))
        for name, place, wanted in (("se", (90, 31), (10, 10, 90, 50)), ("nw", (-30, 9), (-30, -10, 50, 30)),
                                    ("ne", (51, -30), (10, -30, 130, 30))):
            new = marks.resized(box, name, *marks.in_proportion(box, name, *place)).box
            self.assertEqual(tuple(round(v, 6) for v in new), wanted)
        self.assertEqual(marks.in_proportion(box, "e", 77, 5), (77, 5), "a side has no shape to keep")

    def test_where_a_handle_belongs(self):
        box = Mark(marks.BOX, ((10, 10), (14, 12)))
        self.assertEqual([marks.corner(box, n) for n in ("nw", "e", "s")], [(10, 10), (14, 11), (12, 12)])
        for name in ("nw", "ne", "se", "sw"):
            self.assertEqual(marks.resized(box, name, *marks.corner(box, name)).box, box.box, "grabbing alone changes nothing")

    def test_duplicate(self):
        limits = (0, 0, 200, 200)
        box = Mark(marks.BOX, ((10, 10), (50, 50)), colour="#123456", size=6)
        self.assertEqual(marks.duplicate(box, (box,), limits, 1), marks.moved(box, 16, 16))
        self.assertEqual(marks.duplicate(marks.moved(box, 145, 0), (), limits, 1).box, (139, 26, 179, 66), "stays in the picture")
        steps = tuple(Mark(marks.STEP, ((50, 50),), number=n) for n in (1, 2))
        self.assertEqual(marks.duplicate(steps[0], steps, limits, 1).number, 3)
        self.assertEqual(marks.duplicate(Mark(marks.HIDE, ((0, 0), (9, 9)), seed=5), (), limits, 8).seed, 8)

    def test_pen_is_stretched(self):
        pen = Mark(marks.PEN, ((0, 0), (5, 10), (10, 0)))
        self.assertEqual(marks.resized(pen, "se", 20, 20).points, ((0, 0), (10, 20), (20, 0)))

    def test_text_and_step_get_larger(self):
        text = Mark(marks.TEXT, ((0, 0),), size=20, text="hi", extent=(30, 24))
        larger = marks.resized(text, "se", 60, 48)
        self.assertEqual((larger.size, larger.extent), (40, (60, 48)))
        step = Mark(marks.STEP, ((50, 50),), size=20, number=1)
        self.assertAlmostEqual(marks.resized(step, "se", 50 + 38, 50 + 10).radius, 38)

    def test_numbers(self):
        steps = tuple(Mark(marks.STEP, ((0, 0),), number=n) for n in (1, 2, 5))
        self.assertEqual((marks.next_number(()), marks.next_number(steps)), (1, 6))

    def test_crop(self):
        self.assertEqual(marks.crop_box((-5, 10.4, 50.6, 500), (100, 100)), (0, 10, 51, 100))
        self.assertEqual(marks.crop_box((0, 0, 100, 100), (100, 100), (20, 20, 40, 40)), (20, 20, 40, 40))
        self.assertIsNone(marks.crop_box((50, 50, 60, 60), (100, 100), (0, 0, 40, 40)))


class UndoRedo(unittest.TestCase):
    A, B = Mark(marks.LINE, ((0, 0), (10, 10))), Mark(marks.BOX, ((0, 0), (10, 10)))

    def test_walk(self):
        history = History()
        self.assertFalse(history.unsaved)
        history.add(self.A), history.add(self.B)
        history.change(0, marks.moved(self.A, 5, 5))
        history.crop((0, 0, 5, 5))
        history.remove(1)
        self.assertEqual(len(history.now.marks), 1)
        for _ in range(5):
            self.assertTrue(history.undo())
        self.assertFalse(history.undo())
        self.assertEqual(history.now, marks.State())
        for _ in range(5):
            self.assertTrue(history.redo())
        self.assertFalse(history.redo())
        self.assertEqual((len(history.now.marks), history.now.crop), (1, (0, 0, 5, 5)))

    def test_order(self):
        history, third = History(), Mark(marks.STEP, ((0, 0),), number=1)
        for mark in (self.A, self.B, third):
            history.add(mark)
        self.assertEqual((history.order(0, True), history.now.marks), (2, (self.B, third, self.A)))
        self.assertEqual((history.order(1, False), history.now.marks), (0, (third, self.B, self.A)))
        steps = history.index
        self.assertEqual(history.order(0, False), 0)
        self.assertEqual(history.index, steps, "it is at the back already: nothing to undo")
        history.undo(), history.undo()
        self.assertEqual(history.now.marks, (self.A, self.B, third))

    def test_delete_in_the_middle(self):
        history, third = History(), Mark(marks.STEP, ((0, 0),), number=7)
        for mark in (self.A, self.B, third):
            history.add(mark)
        history.remove(1)
        self.assertEqual(history.now.marks, (self.A, third))
        history.undo()
        self.assertEqual(history.now.marks, (self.A, self.B, third), "back in its old place, not on top")

    def test_one_pull_is_one_step(self):
        from dataclasses import replace
        history = History()
        history.add(self.A), history.add(self.B)
        for size in range(5, 15):
            history.change(0, replace(self.A, size=size), "size")
        self.assertEqual(history.index, 3)
        history.change(1, replace(self.B, size=9), "size")
        self.assertEqual(history.index, 4, "another mark is another step")
        history.settle()
        history.change(1, replace(self.B, size=10), "size")
        history.change(1, marks.moved(history.now.marks[1], 1, 0), "nudge")
        history.change(1, marks.moved(history.now.marks[1], 1, 0), "nudge")
        self.assertEqual(history.index, 6)
        history.undo()
        self.assertEqual(history.now.marks[1], replace(self.B, size=10))
        history.keep()
        history.change(1, replace(self.B, size=11), "size")
        self.assertTrue(history.unsaved)
        history.undo()
        self.assertFalse(history.unsaved, "what was saved can always be reached again")

    def test_new_mark_ends_redo(self):
        history = History()
        history.add(self.A), history.undo(), history.add(self.B)
        self.assertFalse(history.can_redo)
        self.assertEqual(history.now.marks, (self.B,))

    def test_clicks_that_draw_nothing(self):
        history = History()
        for mark in (Mark(marks.ARROW, ((5, 5), (6, 6))), Mark(marks.BOX, ((0, 0), (50, 1))), Mark(marks.TEXT, ((0, 0),), text="  ")):
            self.assertFalse(history.add(mark))
        self.assertFalse(history.can_undo)

    def test_unsaved(self):
        history = History()
        history.add(self.A)
        self.assertTrue(history.unsaved)
        history.keep()
        self.assertFalse(history.unsaved)
        history.undo()
        self.assertTrue(history.unsaved)
        history.redo()
        self.assertFalse(history.unsaved)
        self.assertTrue(History(handled=False).unsaved, "never copied or saved at all")

    def test_keys_are_unique(self):
        self.assertEqual(sorted(marks.KEYS.values()), sorted(marks.TOOLS))


class SmallBar(unittest.TestCase):
    def test_never_on_the_mark_and_always_inside(self):
        area, size = (1000, 700), (190, 42)
        for left in range(-50, 1000, 70):
            for top in range(-50, 700, 60):
                for w, h in ((0, 0), (40, 40), (300, 20), (20, 400), (700, 300)):
                    box = left, top, left + w, top + h
                    x, y = marks.beside(box, size, area)
                    self.assertTrue(0 <= x <= area[0] - size[0] and 0 <= y <= area[1] - size[1])
                    self.assertTrue(x >= box[2] or x + size[0] <= box[0] or y >= box[3] or y + size[1] <= box[1], (box, x, y))
        self.assertEqual(marks.beside((400, 300, 500, 400), size, area), (355, 244), "above it, in the middle")

    def test_a_frame_around_everything(self):
        x, y = marks.beside((5, 5, 995, 695), (190, 42), (1000, 700))
        self.assertTrue(5 < y < 60 and 300 < x < 500)

    def test_room(self):
        """The bar does not cover what is painted beside the points themselves."""
        try:
            from screenshutter import render
        except (ImportError, ValueError):
            self.skipTest("only where the marks can be drawn")
        for mark in (Mark(marks.ARROW, ((150, 150), (250, 150)), size=8), Mark(marks.ARROW, ((150, 150), (220, 230)), size=5),
                     Mark(marks.RULER, ((100, 200), (300, 200)), size=6), Mark(marks.RULER, ((200, 60), (200, 340)), size=6),
                     Mark(marks.RULER, ((100, 100), (300, 250)), size=4), Mark(marks.BOX, ((100, 100), (300, 200)), size=12),
                     Mark(marks.HIGHLIGHT, ((100, 100), (300, 100)), size=6), Mark(marks.STEP, ((200, 200),), size=40, number=12),
                     Mark(marks.TEXT, ((100, 100),), size=40, text="Hy", extent=render.text_extent("Hy", 40))):
            surface = render.surface_from(Image.new("RGBA", (400, 400), (0, 0, 0, 0)))
            render.draw(surface, mark)
            painted, room = render.image_from(surface).getbbox(), marks.room(mark)
            self.assertTrue(room[0] <= painted[0] + 1 and room[1] <= painted[1] + 1 and room[2] >= painted[2] - 1
                            and room[3] >= painted[3] - 1, (mark, painted, room))


class Exported(unittest.TestCase):
    """What a hide mark covers in the finished picture, whatever happened to it before."""

    def setUp(self):
        try:
            from screenshutter import render
        except (ImportError, ValueError):
            self.skipTest("only where the marks can be drawn")
        self.render = render
        self.image = Image.effect_noise((240, 160), 90).convert("RGBA")
        self.base = render.surface_from(self.image)

    def exported(self, *items):
        return self.render.image_from(self.render.flatten(self.base, items))

    def check(self, items, box):
        """Inside nothing of the picture is left, outside nothing is changed."""
        image = self.exported(*items)
        left, top, right, bottom = box
        same = [(x, y) for y in range(160) for x in range(240) if image.getpixel((x, y)) == self.image.getpixel((x, y))]
        within = [1 for x, y in same if left <= x < right and top <= y < bottom]
        self.assertLess(len(within), (right - left) * (bottom - top) * 0.03, "no more than noise hits by chance")
        self.assertEqual(len(same) - len(within), 240 * 160 - (right - left) * (bottom - top))
        return image

    def test_moved_and_resized(self):
        history = History()
        history.add(Mark(marks.HIDE, ((20, 20), (80, 60)), seed=3))
        self.check(history.now.marks, (20, 20, 80, 60))
        history.change(0, marks.moved(history.now.marks[0], 100.4, 30.6))
        self.check(history.now.marks, (120, 50, 181, 91))  # rounded outwards
        history.change(0, marks.resized(history.now.marks[0], "nw", 200.2, 120.7))
        self.check(history.now.marks, (180, 90, 201, 121))  # pulled over the other corner
        history.undo(), history.undo()
        self.check(history.now.marks, (20, 20, 80, 60))

    def test_order(self):
        """Another mark over or under it changes nothing about the picture: that is gone in both cases."""
        history = History()
        history.add(Mark(marks.HIDE, ((20, 20), (120, 100)), seed=3))
        history.add(Mark(marks.BOX, ((40, 40), (100, 80)), size=4))
        for front in (True, False, True):
            where = next(i for i, m in enumerate(history.now.marks) if m.kind == marks.HIDE)
            history.order(where, front)
            image = self.check(history.now.marks, (20, 20, 120, 100))
            hidden = front or image.getpixel((40, 60))[:3] == (229, 36, 59)
            self.assertTrue(hidden)
            if front:
                self.assertNotEqual(image.getpixel((40, 60))[:3], (229, 36, 59), "in front it covers the box too")

    def test_a_mark_that_was_under_it_is_gone_too(self):
        secret = Mark(marks.TEXT, ((30, 30),), size=30, text="4711", extent=self.render.text_extent("4711", 30))
        cover = Mark(marks.HIDE, ((20, 20), (120, 80)), seed=9)
        other = Mark(marks.TEXT, ((30, 30),), size=30, text="1147", extent=secret.extent)
        colours = [set(self.exported(mark, cover).crop((20, 20, 120, 80)).get_flattened_data()) for mark in (secret, other)]
        self.assertLess(max(len(c) for c in colours), 60)


class HidingIsForGood(unittest.TestCase):
    """What comes out may depend on nothing but the size and one rough colour."""

    @staticmethod
    def hide(image, seed=7):
        return pixels.made_up_blocks(image.size, pixels.average(image), seed)

    def test_different_text_gives_the_same_blocks(self):
        self.assertNotEqual(text_picture("4929 1").tobytes(), text_picture("1 9294").tobytes())
        self.assertEqual(self.hide(text_picture("4929 1")).tobytes(), self.hide(text_picture("1 9294")).tobytes())

    def test_shuffled_pixels_give_the_same_blocks(self):
        import random
        image = text_picture("secret 123")
        data = list(image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata())
        random.Random(1).shuffle(data)
        mixed = Image.new("RGBA", image.size)
        mixed.putdata(data)
        self.assertEqual(self.hide(image).tobytes(), self.hide(mixed).tobytes())

    def test_no_shape_is_left(self):
        """The blocks say nothing about where the letters were: dark columns are as bright as empty ones."""
        image = text_picture("|      |")
        import statistics
        hidden = [self.hide(image, seed).convert("L").resize((image.width, 1), Image.Resampling.BOX) for seed in range(60)]
        columns = [statistics.mean(h.getpixel((x, 0)) for h in hidden) for x in range(image.width)]
        self.assertLess(max(columns) - min(columns), 25)

    def test_seed_and_opaque(self):
        image = text_picture("x")
        self.assertNotEqual(self.hide(image, 1).tobytes(), self.hide(image, 2).tobytes())
        self.assertEqual(self.hide(image).getextrema()[3], (255, 255))
        for size in ((1, 1), (3, 200), (200, 3)):
            self.assertEqual(pixels.made_up_blocks(size, (0, 0, 0), 1).size, size)


class Files(unittest.TestCase):
    def test_png_is_exact(self):
        image = Image.effect_noise((40, 30), 90).convert("RGBA")
        self.assertEqual(Image.open(io.BytesIO(pixels.png(image))).convert("RGBA").tobytes(), image.tobytes())
        image.putpixel((0, 0), (0, 0, 0, 0))
        self.assertEqual(Image.open(io.BytesIO(pixels.png(image))).getpixel((0, 0)), (0, 0, 0, 0))

    def test_png_tells_nothing_else(self):
        data, names, place = pixels.png(text_picture("x")), [], 8
        while place < len(data):
            length = int.from_bytes(data[place:place + 4], "big")
            names.append(data[place + 4:place + 8].decode())
            place += length + 12
        self.assertEqual(set(names), {"IHDR", "IDAT", "IEND"})
        self.assertTrue(zlib)

    def test_save_as(self):
        image = text_picture("x")
        image.paste((0, 0, 0, 0), (0, 0, 20, 20))
        for ending, kind in ((".jpg", "JPEG"), (".JPEG", "JPEG"), (".png", "PNG")):
            opened = Image.open(io.BytesIO(pixels.encode(image, ending)))
            self.assertEqual((opened.format, opened.size), (kind, image.size))
        self.assertGreater(min(Image.open(io.BytesIO(pixels.encode(image, ".jpg"))).getpixel((5, 5))), 245, "white, not black")
        from PIL import features
        if features.check("webp"):
            self.assertEqual(Image.open(io.BytesIO(pixels.encode(image, ".webp"))).format, "WEBP")


if __name__ == "__main__":
    unittest.main()
