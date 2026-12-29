"""Draws the marks. The same code makes the preview and the saved picture, so what is seen is what is saved."""
from __future__ import annotations

import math
import random

import cairo
import gi

gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo
from PIL import Image

from . import marks, pixels, ruler
from .marks import Mark


EDGE = 16  # pixels of the picture around the marks in a patch, so that nothing shines through where it is scaled down
STRIP = 1_000_000  # pixels that are turned into another form at a time


def surface_from(image: Image.Image) -> cairo.ImageSurface:
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, image.width, image.height)
    data = image.convert("RGBA").tobytes("raw", "BGRa")
    view, stride, row = surface.get_data(), surface.get_stride(), image.width * 4
    if stride == row:
        view[:] = data
    else:
        for y in range(image.height):
            view[y * stride:y * stride + row] = data[y * row:(y + 1) * row]
    surface.mark_dirty()
    return surface


def image_from(surface: cairo.ImageSurface) -> Image.Image:
    """In strips: a large picture in one piece would keep all of Python busy, and the windows with it."""
    surface.flush()
    width, height, stride, data = surface.get_width(), surface.get_height(), surface.get_stride(), surface.get_data()
    image, tall = Image.new("RGBA", (width, height)), max(1, STRIP // width)
    for top in range(0, height, tall):
        rows = min(tall, height - top)
        image.paste(Image.frombytes("RGBA", (width, rows), bytes(data[top * stride:(top + rows) * stride]), "raw", "BGRa", stride), (0, top))
    return image


def copy(surface: cairo.ImageSurface) -> cairo.ImageSurface:
    new = cairo.ImageSurface(cairo.FORMAT_ARGB32, surface.get_width(), surface.get_height())
    surface.flush()
    new.get_data()[:] = surface.get_data()
    new.mark_dirty()
    return new


def rgb(colour: str) -> tuple[float, float, float]:
    return tuple(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))


def contrast(colour: str) -> tuple[float, float, float]:
    red, green, blue = rgb(colour)
    return (0, 0, 0) if 0.3 * red + 0.59 * green + 0.11 * blue > 0.62 else (1, 1, 1)


def text_layout(context, text: str, size: float):
    layout = PangoCairo.create_layout(context)
    font = Pango.FontDescription()
    font.set_family("Ubuntu Sans, Adwaita Sans, Sans")
    font.set_weight(Pango.Weight.BOLD)
    font.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(text, -1)
    return layout


def text_extent(text: str, size: float) -> tuple[int, int]:
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
    return text_layout(cairo.Context(surface), text, size).get_pixel_size()


def hide_box(mark: Mark, width: int, height: int) -> tuple[int, int, int, int] | None:
    """Whole pixels, rounded outwards, so nothing at the edge shines through."""
    left, top, right, bottom = mark.box
    box = max(0, math.floor(left)), max(0, math.floor(top)), min(width, math.ceil(right)), min(height, math.ceil(bottom))
    return box if box[2] > box[0] and box[3] > box[1] else None


def _stroke(context, mark: Mark, path):
    """The line with a thin edge in black or white, so it stays visible on any background."""
    context.set_line_cap(cairo.LINE_CAP_ROUND)
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    for extra, colour, alpha in ((max(2.0, mark.size * 0.55), contrast(mark.colour), 0.75), (0, rgb(mark.colour), 1)):
        path()
        context.set_source_rgba(*colour, alpha)
        context.set_line_width(mark.size + extra)
        context.stroke()


def draw(surface: cairo.ImageSurface, mark: Mark) -> None:
    """Draws one mark into the picture itself."""
    if mark.kind == marks.HIDE:
        _hide(surface, mark)
    else:
        paint(cairo.Context(surface), mark, mark.kind == marks.HIGHLIGHT and is_dark(surface, mark))
        surface.flush()


def is_dark(surface: cairo.ImageSurface, mark: Mark) -> bool:
    """Whether the picture under a mark is dark, looked up in a few hundred places."""
    surface.flush()
    left, top, right, bottom = painted(mark, surface)
    data, stride, total, count = surface.get_data(), surface.get_stride(), 0.0, 0
    for row in range(16):
        y = math.floor(top + (row + 0.5) * (bottom - top) / 16)
        for column in range(32):
            x = math.floor(left + (column + 0.5) * (right - left) / 32)
            if 0 <= x < surface.get_width() and 0 <= y < surface.get_height():
                blue, green, red, alpha = data[y * stride + 4 * x:y * stride + 4 * x + 4]
                total += 0.3 * red + 0.59 * green + 0.11 * blue + 255 - alpha
                count += 1
    return count > 0 and total / count < 95


def paint(context, mark: Mark, dark=False) -> None:
    """Every mark but hide, which needs the pixels themselves. `dark`: what is under a highlight. Yellow over black is
    brown, so there the light of the colour is added instead, and white letters stay white."""
    left, top, right, bottom = mark.box
    if mark.kind == marks.HIGHLIGHT:
        if dark:
            context.set_source_rgb(*(part * 0.66 for part in rgb(mark.colour)))
            context.set_operator(cairo.OPERATOR_SCREEN)
        else:
            context.set_source_rgba(*rgb(mark.colour), 0.42)
        context.set_line_cap(cairo.LINE_CAP_BUTT)
        context.set_line_join(cairo.LINE_JOIN_ROUND)
        context.set_line_width(mark.size * marks.HIGHLIGHT_WIDTH)
        _curve(context, mark.points)
        context.stroke()
    elif mark.kind == marks.BOX:
        _stroke(context, mark, lambda: context.rectangle(left, top, right - left, bottom - top))
    elif mark.kind == marks.ELLIPSE:
        _stroke(context, mark, lambda: _ellipse(context, mark.box))
    elif mark.kind == marks.LINE:
        _stroke(context, mark, lambda: (context.move_to(*mark.points[0]), context.line_to(*mark.points[-1])))
    elif mark.kind == marks.PEN:
        _stroke(context, mark, lambda: _curve(context, mark.points))
    elif mark.kind == marks.ARROW:
        _arrow(context, mark)
    elif mark.kind == marks.TEXT:
        _letters(context, mark.text, mark.size, *mark.points[0], mark.colour)
    elif mark.kind == marks.STEP:
        _step(context, mark)
    elif mark.kind == marks.RULER:
        _ruler(context, mark)


def glow(context, mark: Mark, unit: float) -> None:
    """A light edge around a mark, along its line where it has one. `unit`: a pixel of the screen in this drawing."""
    left, top, right, bottom = mark.box
    size = mark.size * (marks.HIGHLIGHT_WIDTH if mark.kind == marks.HIGHLIGHT else 1.55)
    solid = mark.kind in (marks.ARROW, marks.TEXT, marks.STEP, marks.HIDE)

    def path():
        context.new_path()
        if mark.kind in (marks.LINE, marks.RULER):
            context.move_to(*mark.points[0])
            context.line_to(*mark.points[-1])
        elif mark.kind in marks.FREE:
            _curve(context, mark.points)
        elif mark.kind == marks.ELLIPSE:
            _ellipse(context, mark.box)
        elif mark.kind == marks.STEP:
            context.arc(*mark.points[0], mark.radius, 0, 2 * math.pi)
        elif mark.kind == marks.ARROW:
            _arrow_path(context, mark)
        else:
            context.rectangle(left, top, right - left, bottom - top)
    context.push_group()
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    context.set_line_cap(cairo.LINE_CAP_BUTT if mark.kind == marks.HIGHLIGHT else cairo.LINE_CAP_ROUND)
    inner = 2 * unit if solid else size
    for wide, colour in ((6, (1, 1, 1, 0.8)), (3.5, (*rgb("#7c5cff"), 1)), (0, None)):
        path()
        context.set_line_width(inner + 2 * wide * unit)
        if colour is None:
            context.set_operator(cairo.OPERATOR_CLEAR)
            if solid:
                context.fill_preserve()
        else:
            context.set_source_rgba(*colour)
        context.stroke()
    context.pop_group_to_source()
    context.paint()


def _letters(context, text, size, x, y, colour):
    layout = text_layout(context, text, size)
    context.move_to(x, y)
    PangoCairo.layout_path(context, layout)
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    context.set_source_rgba(*contrast(colour), 0.8)
    context.set_line_width(max(2.5, size / 9))
    context.stroke_preserve()
    context.set_source_rgb(*rgb(colour))
    context.fill()


def _step(context, mark: Mark):
    (x, y), radius = mark.points[0], mark.radius
    edge = max(1.5, radius * 0.12)
    context.new_sub_path()
    context.arc(x, y, radius - edge / 2, 0, 2 * math.pi)
    context.set_source_rgb(*rgb(mark.colour))
    context.fill_preserve()
    context.set_source_rgb(*contrast(mark.colour))
    context.set_line_width(edge)
    context.stroke()
    text = str(mark.number)
    layout = text_layout(context, text, mark.size * (1.05 if len(text) < 2 else 0.85))
    ink, _ = layout.get_pixel_extents()
    context.move_to(x - ink.x - ink.width / 2, y - ink.y - ink.height / 2)
    PangoCairo.show_layout(context, layout)


def _ellipse(context, box):
    left, top, right, bottom = box
    context.save()
    context.translate((left + right) / 2, (top + bottom) / 2)
    context.scale(max(0.5, (right - left) / 2), max(0.5, (bottom - top) / 2))
    context.new_sub_path()
    context.arc(0, 0, 1, 0, 2 * math.pi)
    context.close_path()
    context.restore()


def _ruler(context, mark: Mark):
    """The line, a bar at both ends, and how long it is in pixels of the picture."""
    (x0, y0), (x1, y1) = mark.points[0], mark.points[-1]
    length = math.dist((x0, y0), (x1, y1))
    if not length:
        return
    along = (x1 - x0) / length, (y1 - y0) / length
    bar = 5 + mark.size * 2

    def path():
        context.move_to(x0, y0)
        context.line_to(x1, y1)
        for x, y in ((x0, y0), (x1, y1)):
            context.move_to(x - along[1] * bar, y + along[0] * bar)
            context.line_to(x + along[1] * bar, y - along[0] * bar)
    _stroke(context, mark, path)
    size = max(15, mark.size * 5)
    layout = text_layout(context, ruler.measure((x0, y0), (x1, y1)).text, size)
    width, height = layout.get_pixel_size()
    # The label stands beside the middle of the line, on the side that is up (or right, for an upright line).
    aside = (along[1], -along[0]) if along[0] > 0 or (along[0] == 0 and along[1] > 0) else (-along[1], along[0])
    away = abs(aside[0]) * width / 2 + abs(aside[1]) * height / 2 + bar + 4
    x, y = (x0 + x1) / 2 + aside[0] * away - width / 2, (y0 + y1) / 2 + aside[1] * away - height / 2
    pad, radius = size * 0.35, height / 2 + 1
    left, top, right, bottom = x - pad - 2, y - 1, x + width + pad + 2, y + height + 1
    context.new_sub_path()
    context.arc(right - radius, top + radius, radius, -math.pi / 2, math.pi / 2)
    context.arc(left + radius, bottom - radius, radius, math.pi / 2, 3 * math.pi / 2)
    context.close_path()
    context.set_source_rgb(*rgb(mark.colour))
    context.fill()
    context.set_source_rgb(*contrast(mark.colour))
    context.move_to(x, y)
    PangoCairo.show_layout(context, layout)


def _curve(context, points):
    context.move_to(*points[0])
    if len(points) == 1:
        points = points * 2
    for here, following in zip(points[1:], points[2:]):
        middle = (here[0] + following[0]) / 2, (here[1] + following[1]) / 2
        x, y = context.get_current_point()
        context.curve_to(x + 2 / 3 * (here[0] - x), y + 2 / 3 * (here[1] - y),
                         middle[0] + 2 / 3 * (here[0] - middle[0]), middle[1] + 2 / 3 * (here[1] - middle[1]), *middle)
    context.line_to(*points[-1])


def _arrow_path(context, mark: Mark):
    (x0, y0), (x1, y1) = mark.points[0], mark.points[-1]
    length = math.hypot(x1 - x0, y1 - y0)
    if not length:
        return
    along = (x1 - x0) / length, (y1 - y0) / length
    head = min(mark.size * 5, length)
    half = head * 0.55
    neck = x1 - along[0] * head * 0.8, y1 - along[1] * head * 0.8
    base = x1 - along[0] * head, y1 - along[1] * head
    thin = mark.size * 0.5
    side = -along[1], along[0]
    context.move_to(x0 + side[0] * thin * 0.5, y0 + side[1] * thin * 0.5)
    context.line_to(neck[0] + side[0] * thin, neck[1] + side[1] * thin)
    context.line_to(base[0] + side[0] * half, base[1] + side[1] * half)
    context.line_to(x1, y1)
    context.line_to(base[0] - side[0] * half, base[1] - side[1] * half)
    context.line_to(neck[0] - side[0] * thin, neck[1] - side[1] * thin)
    context.line_to(x0 - side[0] * thin * 0.5, y0 - side[1] * thin * 0.5)
    context.close_path()


def _arrow(context, mark: Mark):
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    _arrow_path(context, mark)
    context.set_source_rgba(*contrast(mark.colour), 0.75)
    context.set_line_width(max(2.0, mark.size * 0.9))
    context.stroke()
    _arrow_path(context, mark)
    context.set_source_rgb(*rgb(mark.colour))
    context.fill()


def _hide(surface: cairo.ImageSurface, mark: Mark):
    box = hide_box(mark, surface.get_width(), surface.get_height())
    if box is None:
        return
    region = cairo.ImageSurface(cairo.FORMAT_ARGB32, box[2] - box[0], box[3] - box[1])
    context = cairo.Context(region)
    context.set_source_surface(surface, -box[0], -box[1])
    context.paint()
    colour = pixels.average(image_from(region))
    blocks = pixels.made_up_blocks((box[2] - box[0], box[3] - box[1]), colour, mark.seed)
    context = cairo.Context(surface)
    context.set_operator(cairo.OPERATOR_SOURCE)  # replaces what was there, nothing is mixed in
    context.set_antialias(cairo.ANTIALIAS_NONE)
    context.set_source_surface(surface_from(blocks), box[0], box[1])
    context.rectangle(box[0], box[1], box[2] - box[0], box[3] - box[1])
    context.fill()
    surface.flush()


def new_seed() -> int:
    return random.SystemRandom().getrandbits(48)


def painted(mark: Mark, base: cairo.ImageSurface) -> tuple[float, float, float, float]:
    """Exactly what the mark covers. `marks.room` is only an estimate: a long text and the label of a ruler reach further."""
    if mark.kind == marks.HIDE:
        return hide_box(mark, base.get_width(), base.get_height()) or (0, 0, 0, 0)
    record = cairo.RecordingSurface(cairo.CONTENT_COLOR_ALPHA, None)
    paint(cairo.Context(record), mark)
    x, y, width, height = record.ink_extents()
    return x, y, x + width, y + height


def patches(base: cairo.ImageSurface, items) -> list[tuple[tuple, tuple]]:
    """What differs from the picture without marks, as [((left, top, right, bottom), marks in there)]. Marks that touch
    share one patch, and patches never overlap, so each of them can be drawn alone and gives the same as `flatten`."""
    found = []
    for index, mark in enumerate(items):
        box = painted(mark, base)
        box = (max(0, math.floor(box[0]) - EDGE), max(0, math.floor(box[1]) - EDGE),
               min(base.get_width(), math.ceil(box[2]) + EDGE), min(base.get_height(), math.ceil(box[3]) + EDGE))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        inside, looking = {index}, True
        while looking:
            looking = False
            for other in found:
                if other[0][0] < box[2] and box[0] < other[0][2] and other[0][1] < box[3] and box[1] < other[0][3]:
                    found.remove(other)
                    box = (min(box[0], other[0][0]), min(box[1], other[0][1]), max(box[2], other[0][2]), max(box[3], other[0][3]))
                    inside |= other[1]
                    looking = True  # it is larger now, and may touch another one
                    break
        found.append((box, inside))
    return [(box, tuple(items[index] for index in sorted(inside))) for box, inside in found]


def patch(base: cairo.ImageSurface, box, items) -> cairo.ImageSurface:
    """One part of the picture with the marks that `patches` found for it."""
    part = cairo.ImageSurface(cairo.FORMAT_ARGB32, box[2] - box[0], box[3] - box[1])
    context = cairo.Context(part)
    context.set_operator(cairo.OPERATOR_SOURCE)
    context.set_source_surface(base, -box[0], -box[1])
    context.paint()
    del context
    for mark in items:
        draw(part, marks.moved(mark, -box[0], -box[1]))
    part.flush()
    return part


def flatten(base: cairo.ImageSurface, items) -> cairo.ImageSurface:
    result = copy(base)
    for mark in items:
        draw(result, mark)
    return result
