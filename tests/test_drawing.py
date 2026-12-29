"""Drawing only what changed has to give the same as drawing everything, labels must not cover what they are about, and other
programs do not inherit how this one draws."""
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image, ImageChops

from screenshutter import geometry, marks, paths
from screenshutter.geometry import Rect
from screenshutter.marks import Mark

try:
    from screenshutter import handover, render
except (ImportError, ValueError):
    render = handover = None

needs_gtk = unittest.skipIf(render is None, "GTK is not here")
KINDS = (marks.ARROW, marks.LINE, marks.BOX, marks.ELLIPSE, marks.PEN, marks.HIGHLIGHT, marks.TEXT, marks.STEP, marks.HIDE, marks.RULER)


def some_mark(chance, size):
    kind, x, y = chance.choice(KINDS), chance.uniform(-20, size[0]), chance.uniform(-20, size[1])
    if kind in marks.WRITTEN:
        points = ((x, y),)
    elif kind == marks.PEN:
        points = tuple((x + step * 9, y + chance.uniform(0, 40)) for step in range(20))
    else:
        points = (x, y), (x + chance.uniform(-250, 280), y + chance.uniform(-180, 200))
    more = {"text": chance.choice(("Hello Ägypt", "i"))} if kind == marks.TEXT else {}
    return Mark(kind, points, chance.choice(("#e6213a", "#ffd60a", "#111114")), chance.choice((3.0, 6.0, 14.0)),
                seed=chance.randrange(999), number=chance.randrange(12), **more)


@needs_gtk
class Patches(unittest.TestCase):
    def test_the_changed_parts_give_the_same_as_the_whole(self):
        size, chance = (900, 600), random.Random(5)
        for dark in (False, True):
            noise = Image.merge("RGB", [Image.effect_noise(size, 60) for _ in range(3)])
            base = render.surface_from((noise.point(lambda value: value // 4) if dark else noise).convert("RGBA"))
            for _ in range(20):
                items = [some_mark(chance, size) for _ in range(chance.randrange(1, 9))]
                parts = render.image_from(base)
                found = render.patches(base, items)
                for box, inside in found:
                    parts.paste(render.image_from(render.patch(base, box, inside)), box[:2])
                change = ImageChops.difference(render.image_from(render.flatten(base, items)).convert("RGB"), parts.convert("RGB"))
                self.assertIsNone(change.getbbox(), [mark.kind for mark in items])
                self.assertEqual(sum(len(inside) for _box, inside in found) <= len(items), True)

    def test_a_small_mark_is_a_small_part(self):
        base = render.surface_from(Image.new("RGBA", (2000, 1000), "white"))
        (box, _inside), = render.patches(base, [Mark(marks.ARROW, ((100, 100), (200, 150)))])
        self.assertLess((box[2] - box[0]) * (box[3] - box[1]), 40000)

    def test_a_highlight_is_bright_on_dark_pictures_and_white_letters_stay_white(self):
        def marked(colour, letters):
            image = Image.new("RGBA", (300, 100), colour)
            image.paste(letters, (140, 45, 160, 55))
            done = render.image_from(render.flatten(render.surface_from(image), [
                Mark(marks.HIGHLIGHT, ((40, 50), (260, 50)), "#ffd60a", 10.0)])).convert("RGB")
            return done.getpixel((100, 50)), done.getpixel((150, 50))
        back, letters = marked("#1e1e24", "#ffffff")
        self.assertGreater(min(back[:2]), 140, "yellow, not brown")
        self.assertEqual(letters, (255, 255, 255))
        back, letters = marked("#ffffff", "#000000")
        self.assertGreater(back[0], 240)
        self.assertLess(max(letters), 120, "black letters can still be read")


@needs_gtk
class Editor(unittest.TestCase):
    def test_a_full_picture_is_ready_quickly(self):
        from screenshutter import editor
        import time
        surface = render.surface_from(Image.new("RGBA", (4880, 2560), (10, 200, 30, 255)))
        begin = time.perf_counter()
        texture = editor.Editor._texture(surface)
        self.assertLess(time.perf_counter() - begin, 0.25)
        self.assertEqual((texture.get_width(), texture.get_height()), (4880, 2560))

    def test_a_menu_comes_off_before_its_widget_goes(self):
        from gi.repository import Gtk
        from screenshutter import ties
        button, menu = Gtk.Button(), Gtk.Popover()
        ties.hang(menu, button)
        self.assertIs(menu.get_parent(), button)
        ties.take_all_off(button)
        self.assertIsNone(menu.get_parent())
        self.assertEqual(button.menus, [])
        ties.take_off(menu)  # once more, as put_away does later: nothing happens


class Labels(unittest.TestCase):
    def test_the_size_of_an_area_is_outside_it_while_there_is_room(self):
        size, room = (120, 30), (1000, 700)
        for box in ((300, 200, 500, 400), (300, 200, 500, 698), (10, 10, 90, 60), (0, 0, 400, 700), (600, 0, 1000, 700), (400, 650, 990, 700)):
            x, y = geometry.beside(box, size, room)
            self.assertTrue(x >= box[2] or x + size[0] <= box[0] or y >= box[3] or y + size[1] <= box[1], (box, x, y))
            self.assertTrue(0 <= x <= room[0] - size[0] and 0 <= y <= room[1] - size[1], (box, x, y))
        x, y = geometry.beside((0, 0, 1000, 700), size, room)
        self.assertTrue(0 <= x <= 880 and 0 <= y <= 670, "everything taken: in it, but on the monitor")

    def test_the_length_of_a_line_is_never_on_the_line(self):
        size, room = (120, 30), (1000, 700)
        for end in ((700, 350), (700, 500), (500, 600), (300, 600), (300, 350), (300, 100), (500, 100), (700, 200)):
            start = 500, 350
            x, y = geometry.aside(start, end, size, room)
            for step in range(101):
                at = start[0] + (end[0] - start[0]) * step / 100, start[1] + (end[1] - start[1]) * step / 100
                self.assertFalse(x <= at[0] <= x + size[0] and y <= at[1] <= y + size[1], (end, x, y))
        bar = Rect(400, 360, 300, 60)
        x, y = geometry.aside((400, 350), (700, 350), size, room, avoid=bar)
        self.assertLess(y + size[1], 350, "the bar is below, so it goes above")


class Renderer(unittest.TestCase):
    def test_opengl_unless_somebody_chose_something(self):
        for platform, before, after in (("linux", {}, "gl"), ("linux", {"GSK_RENDERER": "cairo"}, "cairo"), ("win32", {}, None)):
            with mock.patch.dict(os.environ, before, clear=True), mock.patch.object(sys, "platform", platform):
                paths.choose_renderer()
                self.assertEqual(os.environ.get("GSK_RENDERER"), after)
                self.assertEqual(paths.CHOSEN in os.environ, after == "gl")

    @needs_gtk
    def test_other_programs_do_not_get_it(self):
        for chosen_here in (True, False):
            context = mock.Mock()
            display = SimpleNamespace(get_default=lambda: SimpleNamespace(get_app_launch_context=lambda: context))
            with mock.patch.dict(os.environ, {"GSK_RENDERER": "gl", **({paths.CHOSEN: "1"} if chosen_here else {})}, clear=True), \
                    mock.patch.object(handover.Gdk, "Display", display):
                handover.launch()
            self.assertEqual([call.args[0] for call in context.unsetenv.call_args_list],
                             ["GSK_RENDERER", paths.CHOSEN] if chosen_here else [])


class SmallFiles(unittest.TestCase):
    def test_not_more_than_a_small_file(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "settings.json"
            file.write_text("ü" * 10, encoding="utf-8")
            self.assertEqual(paths.small_text(file), "ü" * 10)
            file.write_bytes(b"x" * (paths.SMALL + 1))
            self.assertRaises(ValueError, paths.small_text, file)
        if os.path.exists("/dev/zero"):
            self.assertRaises(ValueError, paths.small_text, Path("/dev/zero"))


if __name__ == "__main__":
    unittest.main()
