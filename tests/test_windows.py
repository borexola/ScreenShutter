"""Layouts as Windows gives them: one desktop unit is one pixel, whatever the scale of each monitor. No real monitors."""
import itertools
import sys
import unittest
from types import SimpleNamespace

from PIL import Image

from screenshutter import geometry, pixels, recording
from screenshutter.geometry import Layout, Monitor, Rect

# As with the owner of three monitors: 4K at 150 % left of and above the main one, a turned one on the right at 125 %.
LEFT = Monitor("DP-1", Rect(-3840, -700, 3840, 2160), view=1.0, zoom=1.5)
MAIN = Monitor("DP-2", Rect(0, 0, 2560, 1440), primary=True, view=1.0, zoom=1.0)
TALL = Monitor("HDMI-1", Rect(2560, -300, 1080, 1920), view=1.0, zoom=1.25)
DOUBLE = Monitor("DP-3", Rect(100, 1440, 3840, 2160), view=2.0, zoom=2.0)
LAYOUTS = [Layout(chosen) for count in (1, 2, 3, 4) for chosen in itertools.combinations((LEFT, MAIN, TALL, DOUBLE), count)]


def desktop(layout):
    """A picture in which every pixel says where it is on the desktop."""
    width, height = int(layout.bounds.width), int(layout.bounds.height)
    across = Image.linear_gradient("L").rotate(90)  # 256 values
    picture = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    for monitor in layout.monitors:
        x, y = int(monitor.rect.x - layout.bounds.x), int(monitor.rect.y - layout.bounds.y)
        tile = Image.merge("RGBA", [across, Image.linear_gradient("L"), Image.new("L", (256, 256), 40 * layout.number(monitor)),
                                    Image.new("L", (256, 256), 255)])
        w, h = (int(v) for v in (monitor.rect.width, monitor.rect.height))
        for i in range(0, w, 256):
            for j in range(0, h, 256):
                picture.paste(tile.crop((0, 0, min(256, w - i), min(256, h - j))), (x + i, y + j))
    return picture


class RealPixels(unittest.TestCase):
    def test_everything_is_the_desktop_itself(self):
        for layout in LAYOUTS:
            size = int(layout.bounds.width), int(layout.bounds.height)
            shot = layout.shot(layout.whole(layout.monitors), size)
            self.assertEqual(shot.size, size)
            for piece, monitor in zip(shot.pieces, layout.monitors):
                self.assertEqual(piece.size, monitor.pixels)  # nothing is enlarged or made smaller
                self.assertEqual(piece.at, (monitor.rect.x - layout.bounds.x, monitor.rect.y - layout.bounds.y))

    def test_each_monitor_alone_has_its_own_size(self):
        for layout in LAYOUTS:
            size = int(layout.bounds.width), int(layout.bounds.height)
            for monitor in layout.monitors:
                shot = layout.shot(layout.whole([monitor]), size)
                self.assertEqual((shot.size, len(shot.pieces), shot.pieces[0].at), (monitor.pixels, 1, (0, 0)))

    def test_pixels_over_the_edge_between_scales(self):
        layout = Layout((LEFT, MAIN, TALL))
        picture = desktop(layout)
        selection = layout.select((-100, 200), (99, 299))
        self.assertEqual((selection.size, selection.monitors), ((200, 100), (LEFT, MAIN)))
        got = pixels.cut(picture, layout.shot(selection, picture.size))
        x, y = -100 - int(layout.bounds.x), 200 - int(layout.bounds.y)
        self.assertEqual(got.convert("RGB").tobytes(), picture.crop((x, y, x + 200, y + 100)).convert("RGB").tobytes())

    def test_last_pixel_on_every_side(self):
        for layout in LAYOUTS:
            for monitor in layout.monitors:
                area = monitor.rect
                chosen = layout.select((area.x, area.y), (area.right - 1, area.bottom - 1), [monitor])
                self.assertEqual(chosen.size, monitor.pixels)

    def test_a_window_unit_on_a_monitor(self):
        self.assertEqual([m.dense for m in (LEFT, MAIN, DOUBLE)], [1, 1, 2])

    def test_recording_keeps_the_layout(self):
        layout = Layout((LEFT, MAIN, TALL))
        plan = recording.plan(layout, layout.whole(layout.monitors))
        self.assertEqual(plan.size, (7480, 2320))
        self.assertEqual({i.monitor.connector: i.at for i in plan.inputs}, {"DP-1": (0, 0), "DP-2": (3840, 700), "HDMI-1": (6400, 400)})


class Memory(unittest.TestCase):
    def test_the_memory_helpers_work_on_this_system(self):  # 1.3.0's mallopt stopped the start on Windows
        try:
            from screenshutter import app
        except (ImportError, ValueError):
            self.skipTest("no GTK here")
        app.tame_memory()
        app.give_back_memory()


@unittest.skipUnless(sys.platform == "win32", "the bundle's GStreamer")
class Bundle(unittest.TestCase):
    def test_everything_for_recording_is_there(self):  # 1.3.0 added imagefreeze, which the bundle left out
        from screenshutter import video
        self.assertEqual(video.missing_packages(True), [])

    def test_a_window_hidden_for_a_shot_is_hidden(self):  # without Windows' fade, also before it has a surface
        from screenshutter import app
        window = SimpleNamespace(visible=True, get_surface=lambda: None)
        window.set_visible = lambda on: setattr(window, "visible", on)
        app.hide_for_shot(window)
        self.assertFalse(window.visible)


if __name__ == "__main__":
    unittest.main()
