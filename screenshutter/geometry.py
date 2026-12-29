"""Where the monitors are, and which pixels belong to a selection. No GTK in here, so it can be tested anywhere.

Two kinds of numbers are used:
* desktop units: how the desktop places monitors and the pointer. A 2560 wide monitor at 200 % is 1280 units wide.
* pixels: what is in the picture. GNOME's picture of the whole desktop has one pixel density for all of it, that
  of the sharpest monitor, so a monitor with a lower scale is enlarged in there and is brought back to its own size.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


class LayoutMismatch(Exception):
    """The picture does not fit the monitors: they were changed at that very moment."""


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    @property
    def right(self):
        return self.x + self.width

    @property
    def bottom(self):
        return self.y + self.height

    def contains(self, x, y) -> bool:
        return self.x <= x < self.right and self.y <= y < self.bottom

    def intersect(self, other: "Rect") -> "Rect | None":
        x, y = max(self.x, other.x), max(self.y, other.y)
        right, bottom = min(self.right, other.right), min(self.bottom, other.bottom)
        return Rect(x, y, right - x, bottom - y) if right > x and bottom > y else None


def around(rects) -> Rect:
    rects = list(rects)
    x, y = min(r.x for r in rects), min(r.y for r in rects)
    return Rect(x, y, max(r.right for r in rects) - x, max(r.bottom for r in rects) - y)


@dataclass(frozen=True)
class Monitor:
    connector: str  # the socket it is plugged into: DP-1
    rect: Rect  # desktop units
    scale: float = 1.0
    maker: str = ""
    model: str = ""
    primary: bool = False
    view: float = 1.0  # desktop units per unit of a window on it. 1 on Linux; Windows counts its desktop in pixels
    zoom: float = 0.0  # what the desktop's settings say, where that is not `scale`

    @property
    def dense(self) -> float:
        """Pixels per unit of a window."""
        return self.scale * self.view

    @property
    def name(self) -> str:
        return self.model or self.connector

    @property
    def key(self) -> str:
        """What its settings are kept under. Serial numbers are not used: two different monitors can report the
        same one. The socket is part of it, so two monitors of the same model stay apart."""
        return "|".join((self.maker, self.model, self.connector))

    @property
    def pixels(self) -> tuple[int, int]:
        return round(self.rect.width * self.scale), round(self.rect.height * self.scale)


@dataclass(frozen=True)
class Piece:
    """One monitor's share of a shot: cut `source` out of the desktop picture, bring that to `size` when it was
    enlarged there, cut `crop` out of the result and put it at `at`."""
    source: tuple[int, int, int, int]
    size: tuple[int, int]
    crop: tuple[int, int, int, int]
    at: tuple[int, int]


@dataclass(frozen=True)
class Shot:
    size: tuple[int, int]
    pieces: tuple[Piece, ...]


@dataclass(frozen=True)
class Selection:
    """A selection in whole pixels. `box` counts from `origin` in pixels of `scale`."""
    origin: tuple[float, float]
    scale: float
    box: tuple[int, int, int, int]  # left, top, right, bottom
    monitors: tuple[Monitor, ...]

    @property
    def size(self) -> tuple[int, int]:
        return self.box[2] - self.box[0], self.box[3] - self.box[1]

    @property
    def rect(self) -> Rect:
        """The same in desktop units, for drawing the frame exactly around the pixels that will be taken."""
        left, top, right, bottom = (value / self.scale for value in self.box)
        return Rect(self.origin[0] + left, self.origin[1] + top, right - left, bottom - top)


class Layout:
    def __init__(self, monitors):
        # Numbered from left to right, and from top to bottom when they are above each other.
        self.monitors: tuple[Monitor, ...] = tuple(
            sorted(monitors, key=lambda m: (m.rect.x, m.rect.y, m.connector)))
        if not self.monitors:
            raise LayoutMismatch("No monitor is connected.")
        self.bounds = around(m.rect for m in self.monitors)

    def __eq__(self, other):
        return isinstance(other, Layout) and self.monitors == other.monitors

    def number(self, monitor: Monitor) -> int:
        return self.monitors.index(monitor) + 1

    def by_number(self, number: int) -> Monitor | None:
        return self.monitors[number - 1] if 1 <= number <= len(self.monitors) else None

    def at(self, x, y) -> Monitor | None:
        return next((m for m in self.monitors if m.rect.contains(x, y)), None)

    @property
    def primary(self) -> Monitor:
        return next((m for m in self.monitors if m.primary), self.monitors[0])

    # ----- selecting

    def select(self, start, end, included=None) -> Selection | None:
        """The pixels between two points, both ends included, so the outermost row of a screen can be reached.
        Works over the edge between monitors. None when it touches no included monitor."""
        included = self.monitors if included is None else tuple(m for m in self.monitors if m in included)
        if not included:
            return None
        box = around(m.rect for m in included)
        (left, right), (top, bottom) = sorted((start[0], end[0])), sorted((start[1], end[1]))
        if right < box.x or bottom < box.y or left >= box.right or top >= box.bottom:
            return None
        touched = tuple(m for m in included if left < m.rect.right and right >= m.rect.x
                        and top < m.rect.bottom and bottom >= m.rect.y)
        if not touched:
            return None
        return self._selection(touched, (left, top, right, bottom), box, points=True)

    def whole(self, monitors) -> Selection:
        monitors = tuple(m for m in self.monitors if m in monitors)
        box = around(m.rect for m in monitors)
        return self._selection(monitors, (box.x, box.y, box.right, box.bottom), box, points=False)

    def between(self, rect: Rect, included=None) -> Selection | None:
        """The pixels of a rectangle that is given by its edges, not by two points. None when no monitor is there."""
        included = self.monitors if included is None else tuple(m for m in self.monitors if m in included)
        touched = tuple(m for m in included if m.rect.intersect(rect))
        if not touched:
            return None
        return self._selection(touched, (rect.x, rect.y, rect.right, rect.bottom), around(m.rect for m in included), points=False)

    # ----- changing a selection afterwards

    def moved(self, old: Selection, across: int, down: int, included=None) -> Selection:
        """By whole pixels, always at the same size: at an edge it stops."""
        limits = around(m.rect for m in (included or self.monitors))
        box = old.rect
        x = min(max(limits.x, box.x + across / old.scale), limits.right - box.width)
        y = min(max(limits.y, box.y + down / old.scale), limits.bottom - box.height)
        new = self.between(Rect(x, y, box.width, box.height), included)
        # Into a corner where there is no monitor a part of it would be lost.
        return new if new is not None and (new.scale != old.scale or new.size == old.size) else old

    def pulled(self, old: Selection, edges: str, across: float, down: float, included=None) -> Selection:
        """`edges`: which of them move (n, s, w, e), by how many pixels. Past the other edge they change places, and one
        pixel is always left."""
        limits, box, one = around(m.rect for m in (included or self.monitors)), old.rect, 1 / old.scale
        left, top, right, bottom = box.x, box.y, box.right, box.bottom
        across, down = round(across) * one, round(down) * one
        if "w" in edges:
            left += across
        if "e" in edges:
            right += across
        if "n" in edges:
            top += down
        if "s" in edges:
            bottom += down
        left, right = max(limits.x, min(left, right)), min(limits.right, max(left, right))
        top, bottom = max(limits.y, min(top, bottom)), min(limits.bottom, max(top, bottom))
        if right - left < one / 2:
            left, right = (right - one, right) if left > limits.x + one / 2 else (left, left + one)
        if bottom - top < one / 2:
            top, bottom = (bottom - one, bottom) if top > limits.y + one / 2 else (top, top + one)
        return self.between(Rect(left, top, right - left, bottom - top), included) or old

    @staticmethod
    def _selection(monitors, edges, limits: Rect, points: bool) -> Selection:
        scale = max(m.scale for m in monitors)  # of one monitor: its own, so its pixels stay as they are
        if len(monitors) == 1:
            limits = monitors[0].rect
        origin = limits.x, limits.y
        size = round(limits.width * scale), round(limits.height * scale)
        left, top = ((value - start) * scale for value, start in zip(edges[:2], origin))
        right, bottom = ((value - start) * scale for value, start in zip(edges[2:], origin))
        if points:
            box = math.floor(left), math.floor(top), math.floor(right) + 1, math.floor(bottom) + 1
        else:
            box = round(left), round(top), round(right), round(bottom)
        box = max(0, box[0]), max(0, box[1]), min(size[0], box[2]), min(size[1], box[3])
        return Selection(origin, scale, box, monitors)

    # ----- cutting it out of the picture of the whole desktop

    def picture_scale(self, size) -> float:
        """How many pixels of the picture make one desktop unit. Raises when it is not a picture of this layout."""
        across, down = size[0] / self.bounds.width, size[1] / self.bounds.height
        if abs(across * self.bounds.height - size[1]) > 2 or abs(down * self.bounds.width - size[0]) > 2:
            raise LayoutMismatch(f"The picture is {size[0]} × {size[1]} and does not fit the monitors.")
        highest = max(m.scale for m in self.monitors)
        # The rounded size of the picture gives the scale only roughly; the monitors know it exactly.
        return highest if abs(highest * self.bounds.width - size[0]) <= 2 else across

    def source(self, monitor: Monitor, size) -> tuple[int, int, int, int]:
        """Where a monitor is in the picture of the whole desktop."""
        scale = self.picture_scale(size)
        left, top = (monitor.rect.x - self.bounds.x) * scale, (monitor.rect.y - self.bounds.y) * scale
        return (round(left), round(top), min(size[0], round(left + monitor.rect.width * scale)),
                min(size[1], round(top + monitor.rect.height * scale)))

    def shot(self, selection: Selection, picture_size) -> Shot:
        left, top, right, bottom = selection.box
        pieces = []
        for monitor in selection.monitors:
            size = (round(monitor.rect.width * selection.scale), round(monitor.rect.height * selection.scale))
            x = round((monitor.rect.x - selection.origin[0]) * selection.scale)
            y = round((monitor.rect.y - selection.origin[1]) * selection.scale)
            crop = max(left, x), max(top, y), min(right, x + size[0]), min(bottom, y + size[1])
            if crop[0] >= crop[2] or crop[1] >= crop[3]:
                continue
            pieces.append(Piece(self.source(monitor, picture_size), size,
                                (crop[0] - x, crop[1] - y, crop[2] - x, crop[3] - y),
                                (crop[0] - left, crop[1] - top)))
        return Shot(selection.size, tuple(pieces))


def grip(box: Rect, x: float, y: float, reach: float = 9) -> str:
    """What the pointer would take hold of: edges ("n", "se" ...), "move" inside, or "" outside. In a small box the
    middle still moves it."""
    if not (box.x - reach <= x <= box.right + reach and box.y - reach <= y <= box.bottom + reach):
        return ""
    inside_x, inside_y = min(reach, box.width / 4), min(reach, box.height / 4)
    down = "n" if y < box.y + inside_y else "s" if y > box.bottom - inside_y else ""
    across = "w" if x < box.x + inside_x else "e" if x > box.right - inside_x else ""
    return down + across or "move"


def shown(size, room, dense: float = 1.0) -> tuple[float, float, float, float]:
    """(left, top, width, height) of a picture in the middle of a space: as large as it fits, but never with one of its
    pixels larger than one of the screen. `dense`: pixels of the screen per unit. It starts on a whole pixel."""
    scale = min(room[0] / size[0], room[1] / size[1], 1 / dense)
    width, height = (max(1 / dense, side * scale) for side in size)
    return round((room[0] - width) / 2 * dense) / dense, round((room[1] - height) / 2 * dense) / dense, width, height


def beside(box, size, room, gap=12, edge=8) -> tuple[float, float]:
    """Where the size of an area is written: below it, else above, else beside it, and in the area itself only when there
    is no room left on the monitor. `box`: left, top, right, bottom in a space of `room`."""
    left, top, right, bottom = box
    width, height = size
    across = min(max(edge, right - width), max(edge, room[0] - width - edge))
    down = min(max(edge, bottom - height), max(edge, room[1] - height - edge))
    for x, y in ((across, bottom + gap), (across, top - gap - height), (right + gap, down), (left - gap - width, down)):
        if edge <= x <= room[0] - width - edge and edge <= y <= room[1] - height - edge:
            return x, y
    return across, min(bottom, room[1]) - gap - height


def aside(start, end, size, room, avoid=None, gap=16, edge=8) -> tuple[float, float]:
    """Where the length of a line is written: beside its middle, off the line whatever its slope. Of the two sides the lower
    one (for an upright line the right one), unless there is no room, or it would cover `avoid`."""
    across, down = end[0] - start[0], end[1] - start[1]
    length = (across * across + down * down) ** 0.5 or 1.0
    side = -down / length, across / length
    if side[1] < -0.1 or abs(side[1]) <= 0.1 and side[0] < 0:
        side = -side[0], -side[1]
    away = abs(side[0]) * size[0] / 2 + abs(side[1]) * size[1] / 2 + gap
    places = [((start[0] + end[0]) / 2 + way * side[0] * away - size[0] / 2,
               (start[1] + end[1]) / 2 + way * side[1] * away - size[1] / 2) for way in (1, -1)]

    def right(place):
        x, y = place
        free = avoid is None or x + size[0] < avoid.x or y + size[1] < avoid.y or x > avoid.right or y > avoid.bottom
        return free and edge <= x <= room[0] - size[0] - edge and edge <= y <= room[1] - size[1] - edge
    return next((place for place in places if right(place)), places[0])


def fit(bounds: Rect, width: float, height: float, margin: float = 0) -> tuple[float, float, float]:
    """Scale and offset that show `bounds` centred in a space of the given size (the monitor map)."""
    scale = min((width - 2 * margin) / bounds.width, (height - 2 * margin) / bounds.height)
    return scale, (width - bounds.width * scale) / 2 - bounds.x * scale, (height - bounds.height * scale) / 2 - bounds.y * scale
