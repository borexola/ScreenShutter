"""Which encoder is used. Needs GStreamer's Python part, nothing is encoded."""
import unittest

try:
    from screenshutter import video
except (ImportError, ValueError):
    video = None


@unittest.skipIf(video is None, "GStreamer is not here")
class Encoders(unittest.TestCase):
    def names(self, size, fps=30):
        return [name for name, _, _ in video.encoders(size, fps)]

    def choose(self, size, fps, **paces):
        everything = video.encoders(size, fps)
        found = video.choose([one for one in everything if one[0] in paces], fps, lambda one: paces[one[0]] > 0, lambda one: paces[one[0]])
        return found and found[0]

    def test_x264_only_at_the_end(self):
        for size in ((640, 400), (1920, 1080), (3440, 1440), (4096, 2160)):
            self.assertEqual(self.names(size)[-2:], ["openh264enc", "x264enc"], size)

    def test_openh264_can_make_large_pictures_smaller(self):
        name, text, codec = video.encoders((4880, 2560), 30)[-1]
        self.assertEqual((name, codec), ("openh264enc", "h264"))
        width, height = (int(text.split(f"{side}=")[1].split(",")[0]) for side in ("width", "height"))
        self.assertLessEqual(width * height, video.OPENH264_PIXELS)
        self.assertTrue(width % 2 == height % 2 == 0 and abs(width / height - 4880 / 2560) < 0.002)

    def test_nvidia_is_taken_when_it_works(self):
        self.assertEqual(self.choose((1920, 1080), 60, nvh264enc=1, openh264enc=999), "nvh264enc")
        self.assertEqual(self.choose((1920, 1080), 60, nvh264enc=0, openh264enc=999), "openh264enc")

    def test_a_graphics_part_that_is_too_slow_is_passed_over(self):
        self.assertEqual(self.choose((3440, 1440), 30, vah264enc=39, openh264enc=130), "vah264enc")
        self.assertEqual(self.choose((3440, 1440), 60, vah264enc=39, openh264enc=130), "openh264enc")
        self.assertEqual(self.choose((3440, 1440), 60, vah264enc=39, openh264enc=30), "vah264enc")

    def test_x264_is_not_needed(self):
        self.assertEqual(self.choose((1920, 1080), 30, openh264enc=200, x264enc=500), "openh264enc")
        self.assertEqual(self.choose((4880, 2560), 30, openh264enc=60), "openh264enc")

    def test_a_smaller_picture_only_when_nothing_else_works(self):
        self.assertEqual(self.choose((4880, 2560), 60, vah265enc=20, openh264enc=100), "vah265enc")

    def test_none_works(self):
        self.assertIsNone(self.choose((1920, 1080), 30, openh264enc=0, x264enc=0))


if __name__ == "__main__":
    unittest.main()
