"""Copying text and QR codes. What needs the libraries is left out where they are missing."""
import hashlib
import unittest

from PIL import Image

from screenshutter import codes, reading
from screenshutter.reading import Word, arrange, preview
from tests import qr


def row(top, *cells, block=1, height=20):
    """Words on one line: (left, text), 10 wide per letter."""
    return [Word(block, (block, 1, top), left, top, left + 10 * len(text), top + height, text) for left, text in cells]


class Lines(unittest.TestCase):
    def test_lines_and_paragraphs(self):
        words = row(0, (0, "One"), (40, "two")) + row(30, (0, "three")) + row(100, (0, "New"))
        self.assertEqual(arrange(words), "One two\nthree\n\nNew")

    def test_nothing(self):
        self.assertEqual(arrange([]), "")

    def test_a_wide_gap_becomes_a_tab(self):
        self.assertEqual(arrange(row(0, (0, "Name"), (200, "12"))), "Name\t12")

    def test_columns_that_were_read_one_after_the_other(self):
        words = (row(0, (0, "Oslo"), block=1) + row(30, (0, "Rome"), block=1)
                 + row(0, (300, "4"), block=2) + row(30, (300, "19"), block=2))
        self.assertEqual(arrange(words), "Oslo\t4\nRome\t19")

    def test_a_list_with_much_room_between_its_rows(self):
        words = []
        for number, (name, value) in enumerate((("Oslo", "4"), ("Rome", "19"), ("Cork", "11"))):
            words += row(100 * number, (0, name), block=1 + number)
        for number, value in enumerate(("4", "19", "11")):
            words += row(100 * number, (400, value), block=4 + number)
        self.assertEqual([line for line in arrange(words).split("\n") if line], ["Oslo\t4", "Rome\t19", "Cork\t11"])

    def test_long_columns_stay_apart(self):
        long = [(60 * i, "words") for i in range(6)]
        words = (row(0, *long, block=1) + row(30, *long, block=1)
                 + row(0, *((600 + x, "other") for x, _ in long), block=2) + row(30, *((600 + x, "other") for x, _ in long), block=2))
        self.assertNotIn("words other", arrange(words))
        self.assertNotIn("words\tother", arrange(words))

    def test_the_preview(self):
        self.assertEqual(preview("  a\n\n b\tc "), "a b c")
        self.assertEqual(preview("x" * 200, 10), "x" * 9 + "…")


class Data(unittest.TestCase):
    def test_the_language_data_is_the_one_that_was_checked(self):
        data = (reading.DATA / "eng.traineddata").read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2")


@unittest.skipIf(reading.problem(), "Tesseract is not here")
class Reading(unittest.TestCase):
    def test_a_real_picture(self):
        try:
            from tests import screens
        except (ImportError, ValueError):
            self.skipTest("drawing the picture needs Pango")
        for dark in (False, True):
            picture, wanted = screens.prose(dark)
            found = reading.read(picture).split()
            self.assertGreater(sum(word in found for word in wanted.split()) / len(wanted.split()), 0.95)

    def test_a_picture_without_text(self):
        for size in ((1, 1), (3, 500), (300, 200)):
            self.assertEqual(reading.read(Image.new("RGB", size, "white")), "", size)


class Addresses(unittest.TestCase):
    def test_only_proper_web_addresses_can_be_opened(self):
        def address(text):
            return codes.Code(text, (0, 0, 1, 1)).address
        self.assertEqual(address(qr.ADDRESS), qr.ADDRESS)
        for text in (qr.WIFI, "javascript:alert(1)", "file:///etc/passwd", "https://", "http:///x", "ftp://a.example", "hello",
                     "https://a.example/ b", "https://a.example/\u202egpj", "https://a.example:0/", "https://a.example:99999/", "https://[x"):
            self.assertEqual(address(text), "", text)

    def test_where_it_really_leads(self):
        self.assertEqual(codes.Code(qr.TRICK, (0, 0, 1, 1)).address, "", "only there to deceive")
        self.assertEqual(codes.Code("hello", (0, 0, 1, 1)).site, "")

    def test_hidden_signs_are_shown(self):
        self.assertEqual(codes.Code("a\u202eb\x00", (0, 0, 1, 1)).shown, "a\ufffdb\ufffd")


@unittest.skipUnless(codes.available(), "ZBar is not here")
class Finding(unittest.TestCase):
    def test_each_kind(self):
        for text in qr.ROWS:
            for look in ({}, {"ink": "white", "ground": "black"}, {"edge": 0}, {"dot": 2}, {"dot": 9}):
                found = codes.find(qr.picture(text, **look))
                self.assertEqual([code.text for code in found], [text], look)

    def test_two_in_one_picture_from_top_to_bottom_and_where_they_are(self):
        one, two = qr.picture(qr.ADDRESS), qr.picture(qr.WIFI)
        whole = Image.new("RGB", (600, 500), "white")
        whole.paste(one, (400, 300))
        whole.paste(two, (20, 10))
        found = codes.find(whole)
        self.assertEqual([code.text for code in found], [qr.WIFI, qr.ADDRESS])
        self.assertTrue(400 <= found[1].box[0] < 440 and 300 <= found[1].box[1] < 340, found[1].box)
        self.assertEqual(codes.find(codes.without(whole, found)), [])

    def test_none(self):
        self.assertEqual(codes.find(Image.new("RGB", (50, 50), "white")), [])


if __name__ == "__main__":
    unittest.main()
