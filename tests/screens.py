"""Made-up screens with text that is known, drawn the way GTK draws it, for measuring how well text is read.
Everything in them is invented."""
from __future__ import annotations

import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
import cairo
from gi.repository import Pango, PangoCairo
from PIL import Image

SETTINGS = ("Display settings", "Night light keeps the screen warm after sunset", "Scale: 100 %", "Refresh rate: 164.90 Hz",
            "Resolution: 3440 × 1440", "Adjust for TV", "Mirror the picture on every monitor", "Last changed: 14 March 2025",
            "Apply", "Cancel", "Restart to finish updating", "Free space: 212.4 GB of 931.5 GB")
TERMINAL = ("sam@harbour:~/ferry$ git status", "On branch main", "Your branch is up to date with 'origin/main'.",
            "Changes not staged for commit:", "  modified:   src/tides/harbour.py", "  modified:   tests/test_tides.py",
            "sam@harbour:~/ferry$ python3 -m unittest", "ERROR: test_low_tide (tests.test_tides.LowTide)",
            "Traceback (most recent call last):", '  File "/srv/ferry/src/tides/harbour.py", line 118, in depth',
            "ValueError: could not convert string to float: '3,2 m'", "Ran 42 tests in 0.318s", "FAILED (errors=1)",
            "sam@harbour:~/ferry$ ping -c 1 192.0.2.17", "64 bytes from 192.0.2.17: icmp_seq=1 ttl=57 time=12.4 ms")
TABLE = (("Invoice", "Customer", "Date", "Amount"), ("2025-0143", "Gull Island Ferries", "03/02/2025", "1,284.50"),
         ("2025-0144", "Northpoint Bakery", "03/04/2025", "96.20"), ("2025-0145", "Old Lighthouse Museum", "03/04/2025", "412.00"),
         ("2025-0146", "Seal Bay Rentals", "03/07/2025", "2,075.35"), ("2025-0147", "Marram Sands Hotel", "03/09/2025", "738.90"),
         ("2025-0148", "Tidewater School", "03/11/2025", "55.75"))
CHAT = ((0, "Did the 14:20 boat leave on time?"), (1, "Yes, but the next one is 18 minutes late"),
        (0, "Ok. My number is 555-0134, call me when you are at pier 3"), (1, "Will do! Bring the blue tickets please"),
        (0, "They are in my bag, next to the sandwiches"), (1, "Perfect, see you there"))
PROSE = ("The gangway comes up at five past six. There are nine of us, two bicycles and a crate of apples, and nobody says "
         "much until the harbour wall is behind us. From the top deck you can see how the water changes colour where the "
         "channel begins.", "The captain, who has done this crossing for nineteen years, still looks at it every time. Gull "
         "Island is eleven kilometres out. In winter there is one boat in the morning and one in the evening, and what "
         "happens in between is up to the weather.")
LIGHT, DARK = ("#fafafb", "#2e2e33", "#8a8a90", "#ffffff"), ("#222226", "#ffffff", "#9a9aa2", "#36363a")


def rgb(value):
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


class Sheet:
    def __init__(self, width, height, ground):
        self.surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
        self.context = cairo.Context(self.surface)
        self.box(0, 0, width, height, ground)

    def box(self, x, y, width, height, colour, radius=0):
        context = self.context
        context.set_source_rgb(*rgb(colour))
        if radius:
            context.new_sub_path()
            for cx, cy, start in ((x + width - radius, y + radius, -1), (x + width - radius, y + height - radius, 0),
                                  (x + radius, y + height - radius, 1), (x + radius, y + radius, 2)):
                context.arc(cx, cy, radius, start * 1.5707963, (start + 1) * 1.5707963)
            context.close_path()
        else:
            context.rectangle(x, y, width, height)
        context.fill()

    def text(self, text, x, y, colour, points=11.0, font="Ubuntu Sans", bold=False, width=0, right=False):
        """Returns (width, height) of what was written."""
        layout = PangoCairo.create_layout(self.context)
        PangoCairo.context_set_resolution(layout.get_context(), 96)
        options = cairo.FontOptions()
        options.set_antialias(cairo.ANTIALIAS_GRAY)
        options.set_hint_style(cairo.HINT_STYLE_SLIGHT)
        PangoCairo.context_set_font_options(layout.get_context(), options)
        layout.context_changed()
        description = Pango.FontDescription.from_string(font)
        description.set_size(int(points * Pango.SCALE))
        description.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
        layout.set_font_description(description)
        if width:
            layout.set_width(width * Pango.SCALE)
        layout.set_text(text, -1)
        size = layout.get_pixel_size()
        self.context.set_source_rgb(*rgb(colour))
        self.context.move_to(x - size[0] if right else x, y)
        PangoCairo.show_layout(self.context, layout)
        return size

    def image(self) -> Image.Image:
        self.surface.flush()
        size = self.surface.get_width(), self.surface.get_height()
        return Image.frombuffer("RGB", size, bytes(self.surface.get_data()), "raw", "BGRX", self.surface.get_stride(), 1)


def settings(dark, points=11.0):
    ground, ink, _soft, card = DARK if dark else LIGHT
    sheet = Sheet(620, 40 + 44 * len(SETTINGS), ground)
    for number, line in enumerate(SETTINGS):
        sheet.box(20, 20 + 44 * number, 580, 40, card, 8)
        sheet.text(line, 34, 30 + 44 * number, ink, points)
    return sheet.image(), "\n".join(SETTINGS)


def terminal(dark, points=11.0):
    ground, ink = ("#300a24", "#ffffff") if dark else ("#ffffff", "#171421")
    sheet = Sheet(780, 20 + 21 * len(TERMINAL), ground)
    for number, line in enumerate(TERMINAL):
        colour = ("#26a269" if "$" in line else "#f66151" if "rror" in line or "FAILED" in line else ink) if dark else ink
        sheet.text(line, 10, 10 + 21 * number, colour, points, "Ubuntu Sans Mono")
    return sheet.image(), "\n".join(TERMINAL)


def table(dark, points=11.0):
    ground, ink, soft, _card = DARK if dark else LIGHT
    sheet = Sheet(760, 20 + 36 * len(TABLE), ground)
    for number, row in enumerate(TABLE):
        y = 14 + 36 * number
        for column, (x, cell) in enumerate(zip((20, 170, 440, 730), row)):
            sheet.text(cell, x, y, ink, points, bold=not number, right=column == 3)
        sheet.box(10, y + 27, 740, 1, soft)
    return sheet.image(), "\n".join("\t".join(row) for row in TABLE)


def chat(dark, points=11.0):
    ground, ink, _soft, card = DARK if dark else ("#ececf0", "#1c1c1e", "#8a8a90", "#ffffff")
    sheet = Sheet(560, 20 + 62 * len(CHAT), ground)
    for number, (mine, line) in enumerate(CHAT):
        width = sheet.text(line, -2000, 0, ink, points)[0] + 28
        x = 560 - width - 14 if mine else 14
        sheet.box(x, 12 + 62 * number, width, 42, "#5b3fd6" if mine else card, 16)
        sheet.text(line, x + 14, 23 + 62 * number, "#ffffff" if mine else ink, points)
    return sheet.image(), "\n".join(line for _mine, line in CHAT)


def prose(dark, points=11.0):
    ground, ink, _soft, _card = DARK if dark else LIGHT
    sheet, y = Sheet(560, 330, ground), 16
    for paragraph in PROSE:
        y += sheet.text(paragraph, 18, y, ink, points, width=520)[1] + 16
    return sheet.image(), "\n".join(PROSE)


BUTTONS = (("Save as", 4), ("Move to Bin", 6), ("Show in folder", 8), ("Take a screenshot", 10), ("Copy", 3), ("Continue", 12))


def buttons(dark, points=11.0):
    """White words close to the edge of purple buttons."""
    sheet = Sheet(600, 290, DARK[0] if dark else "#ffffff")
    for number, (text, room) in enumerate(BUTTONS):
        width, height = sheet.text(text, -900, 0, "#ffffff", points)
        x, y = 20 + 300 * (number % 2), 20 + 90 * (number // 2)
        sheet.box(x, y, width + 2 * room + 8, height + 2 * room, "#7c5cff", 6 if room < 9 else 18)
        sheet.text(text, x + room + 4, y + room, "#ffffff", points)
    return sheet.image(), "\n".join(text for text, _room in BUTTONS)


KINDS = {"settings": settings, "terminal": terminal, "table": table, "chat": chat, "prose": prose, "buttons": buttons}


def monitor(size, dark):
    """A whole monitor with all of them as windows, and the text of each."""
    whole, x, y, row, texts = Image.new("RGB", size, "#1d4a4a" if dark else "#7fb0a8"), 60, 70, 0, []
    for number, (_name, make) in enumerate(KINDS.items()):
        image, text = make(dark if number % 3 else not dark)
        if x + image.width + 40 > size[0]:
            x, y, row = 60, y + row + 60, 0
        whole.paste(image, (x, y))
        texts.append(text)
        x, row = x + image.width + 60, max(row, image.height)
    return whole, texts
