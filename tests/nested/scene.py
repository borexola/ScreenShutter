"""Two made-up desktops for the pictures in docs/: a dashboard on the wide monitor and an article on the tall one."""
import math
import random
import sys
from pathlib import Path

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo


def colour(context, value, alpha=1.0):
    context.set_source_rgba(*(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)), alpha)


def card(context, x, y, w, h, paint, radius=22):
    context.new_path()
    for cx, cy, start in ((x + w - radius, y + radius, -90), (x + w - radius, y + h - radius, 0),
                          (x + radius, y + h - radius, 90), (x + radius, y + radius, 180)):
        context.arc(cx, cy, radius, math.radians(start), math.radians(start + 90))
    context.close_path()
    colour(context, paint)
    context.fill()


def text(context, x, y, words, size, paint, bold=False, width=None, spacing=1.0):
    layout = PangoCairo.create_layout(context)
    font = Pango.FontDescription()
    font.set_family("Ubuntu Sans")
    font.set_absolute_size(size * Pango.SCALE)
    font.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
    layout.set_font_description(font)
    layout.set_text(words, -1)
    if width:
        layout.set_width(width * Pango.SCALE)
        layout.set_line_spacing(spacing)
    context.move_to(x, y)
    colour(context, paint)
    PangoCairo.show_layout(context, layout)
    context.new_path()
    return layout.get_pixel_size()[1]


def backdrop(context, w, h, top, bottom):
    shade = cairo.LinearGradient(0, 0, w, h)
    for place, value in ((0, top), (1, bottom)):
        shade.add_color_stop_rgb(place, *(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    context.set_source(shade)
    context.paint()


def wide(path):
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 3440, 1440)
    context = cairo.Context(surface)
    backdrop(context, 3440, 1440, "#0f3b4c", "#1d6b67")
    card(context, 120, 110, 3200, 1220, "#f5f7f9", 30)
    card(context, 120, 110, 330, 1220, "#e3ebee", 30)
    text(context, 170, 160, "Tidewater", 40, "#0f3b4c", True)
    for i, name in enumerate(("Overview", "Ferries", "Crew", "Weather", "Tickets", "Reports")):
        if i == 0:
            card(context, 145, 250, 280, 64, "#1d6b67", 16)
        text(context, 180, 264 + i * 80, name, 27, "#ffffff" if i == 0 else "#40606c", i == 0)
    text(context, 510, 160, "Harbour overview", 46, "#16303b", True)
    text(context, 510, 222, "Tuesday, all lines running", 26, "#63808c")
    numbers = (("Passengers today", "4,812", "+6 %"), ("On time", "97.4 %", "+1.2 %"), ("Boats at sea", "11", "of 14"),
               ("Wind", "14 kn", "south-west"))
    for i, (name, value, note) in enumerate(numbers):
        x = 510 + i * 700
        card(context, x, 290, 660, 210, "#ffffff")
        text(context, x + 36, 316, name, 26, "#63808c")
        text(context, x + 36, 358, value, 66, "#16303b", True)
        text(context, x + 36, 444, note, 25, "#1d8a72", True)
    card(context, 510, 540, 1760, 740, "#ffffff")
    text(context, 546, 566, "Passengers by hour", 30, "#16303b", True)
    pick = random.Random(4)
    for i in range(18):
        height = 120 + 380 * math.exp(-((i - 5) / 3.0) ** 2) + 340 * math.exp(-((i - 12.5) / 2.6) ** 2) + pick.randrange(40)
        card(context, 566 + i * 93, 1200 - height, 62, height, "#1d8a72" if i in (5, 12) else "#9fd3c7", 12)
        text(context, 578 + i * 93, 1214, f"{i + 5:02}", 24, "#63808c")
    card(context, 2310, 540, 970, 740, "#ffffff")
    text(context, 2346, 566, "Next departures", 30, "#16303b", True)
    for i, (when, where, pier, state) in enumerate((("14:05", "Gull Island", "Pier 2", "Boarding"), ("14:20", "Northpoint", "Pier 5", "On time"),
                                                    ("14:35", "Old Lighthouse", "Pier 1", "On time"), ("14:50", "Seal Bay", "Pier 3", "10 min late"),
                                                    ("15:05", "Gull Island", "Pier 2", "On time"), ("15:20", "Marram Sands", "Pier 4", "On time"))):
        y = 634 + i * 104
        context.rectangle(2346, y - 8, 898, 2)
        colour(context, "#e3ebee")
        context.fill()
        text(context, 2346, y + 18, when, 34, "#16303b", True)
        text(context, 2490, y + 20, where, 31, "#16303b")
        text(context, 2830, y + 24, pier, 26, "#63808c")
        text(context, 3010, y + 24, state, 26, "#c2453a" if "late" in state else "#1d8a72", True)
    surface.write_to_png(path)


def tall(path):
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 1440, 2560)
    context = cairo.Context(surface)
    backdrop(context, 1440, 2560, "#1d6b67", "#0f3b4c")
    card(context, 80, 80, 1280, 2400, "#fffdf8", 30)
    text(context, 170, 160, "THE HARBOUR GAZETTE", 28, "#1d8a72", True)
    y = 230 + text(context, 170, 220, "A quiet morning on the first boat to Gull Island", 82, "#1b2b33", True, 1100, 1.0)
    text(context, 170, y + 10, "By the travel desk   ·   6 minutes", 28, "#7b8b92")
    y += 90
    context.save()
    context.rectangle(170, y, 1100, 560)
    context.clip()
    sky = cairo.LinearGradient(0, y, 0, y + 560)
    for place, value in ((0, (0.98, 0.80, 0.62)), (0.55, (0.93, 0.60, 0.55)), (0.56, (0.16, 0.42, 0.50)), (1, (0.06, 0.22, 0.30))):
        sky.add_color_stop_rgb(place, *value)
    context.set_source(sky)
    context.paint()
    colour(context, "#fff2d6")
    context.arc(860, y + 250, 74, 0, 7)
    context.fill()
    colour(context, "#123844")
    context.move_to(170, y + 314)
    for x, up in ((330, 60), (470, 140), (560, 118), (700, 30), (760, 0)):
        context.line_to(x, y + 314 - up)
    context.fill()
    colour(context, "#fffdf8")
    context.move_to(900, y + 420)
    context.line_to(1160, y + 420), context.line_to(1120, y + 470), context.line_to(940, y + 470)
    context.fill()
    context.rectangle(980, y + 372, 110, 48)
    context.fill()
    context.restore()
    y += 610
    for part in ("The gangway comes up at five past six. There are nine of us, two bicycles and a crate of apples, and nobody says much "
                 "until the harbour wall is behind us.",
                 "From the top deck you can see how the water changes colour where the channel begins. The captain, who has done this "
                 "crossing for nineteen years, still looks at it every time.",
                 "Gull Island is eleven kilometres out. In winter there is one boat in the morning and one in the evening, and what "
                 "happens in between is up to the weather.",
                 "Bring something warm, a sandwich, and time. The path around the island takes three hours if you stop where you should."):
        y += text(context, 170, y, part, 37, "#33454d", False, 1100, 1.25) + 34
    surface.write_to_png(path)


def make(folder):
    Path(folder).mkdir(parents=True, exist_ok=True)
    wide(f"{folder}/1.png")
    tall(f"{folder}/2.png")


if __name__ == "__main__":
    make(sys.argv[1])
