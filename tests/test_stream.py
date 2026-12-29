"""Joining the frames of the monitors for a silent shot. Needs GLib's Python part."""
import unittest

from PIL import Image

from screenshutter.geometry import Layout, Monitor, Rect

try:
    from screenshutter.stream import compose
except (ImportError, ValueError):
    compose = None

RED, BLUE = (255, 0, 0, 255), (0, 0, 255, 255)


@unittest.skipIf(compose is None, "GLib is not here")
class Joining(unittest.TestCase):
    def test_each_monitor_in_its_place_and_nothing_where_there_is_none(self):
        layout = Layout([Monitor("A", Rect(0, 50, 300, 100), 1, "x", "a", True), Monitor("B", Rect(300, 0, 100, 200), 1, "x", "b")])
        whole = compose(layout, {"A": Image.new("RGBA", (300, 100), RED), "B": Image.new("RGBA", (100, 200), BLUE)})
        self.assertEqual(whole.size, (400, 200))
        for at, colour in (((0, 50), RED), ((299, 149), RED), ((300, 0), BLUE), ((399, 199), BLUE), ((0, 49), (0, 0, 0, 0)), ((299, 150), (0, 0, 0, 0))):
            self.assertEqual(whole.getpixel(at), colour, at)

    def test_monitors_with_different_scales(self):
        layout = Layout([Monitor("A", Rect(0, 0, 200, 100), 2, "x", "a", True), Monitor("B", Rect(200, 0, 100, 100), 1, "x", "b")])
        whole = compose(layout, {"A": Image.new("RGBA", (400, 200), RED), "B": Image.new("RGBA", (100, 100), BLUE)})
        self.assertEqual((whole.size, whole.getpixel((399, 199)), whole.getpixel((400, 0)), whole.getpixel((599, 199))),
                         ((600, 200), RED, BLUE, BLUE))


if __name__ == "__main__":
    unittest.main()
