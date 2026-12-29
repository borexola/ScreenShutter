"""What is drawn on a picture: the marks, finding and changing them, undo and redo. No drawing in here."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

SELECT, ARROW, LINE, BOX, ELLIPSE, PEN = "select", "arrow", "line", "box", "ellipse", "pen"
HIGHLIGHT, TEXT, STEP, HIDE, RULER, CROP = "highlight", "text", "step", "hide", "ruler", "crop"
TOOLS = (SELECT, ARROW, LINE, BOX, ELLIPSE, PEN, HIGHLIGHT, TEXT, STEP, HIDE, RULER, CROP)
KEYS = {"v": SELECT, "a": ARROW, "l": LINE, "b": BOX, "o": ELLIPSE, "p": PEN, "h": HIGHLIGHT, "t": TEXT, "n": STEP,
        "x": HIDE, "u": RULER, "c": CROP}  # U like on the frozen screen, where R records
COLOURS = {"Red": "#e5243b", "Yellow": "#ffd60a", "Green": "#2ec27e", "Blue": "#2f7df6", "Purple": "#7c5cff",
           "White": "#ffffff", "Black": "#111114"}

FROM_TO = (ARROW, LINE, RULER)  # changed by pulling at the two ends
AREAS = (BOX, ELLIPSE, HIDE, CROP)  # changed by pulling at the sides and corners
FREE = (PEN, HIGHLIGHT)
WRITTEN = (TEXT, STEP)  # one point; `size` is the height of the letters
HIGHLIGHT_WIDTH = 5  # a highlighter is this many times as wide as a pen


@dataclass(frozen=True)
class Mark:
    kind: str
    points: tuple  # in pixels of the picture
    colour: str = COLOURS["Red"]
    size: float = 4  # width of the line, or height of the letters for text and steps
    text: str = ""
    number: int = 0  # step
    seed: int = 0  # hide: makes the made-up blocks look the same each time they are drawn
    extent: tuple = (0, 0)  # text: how much room it takes, measured when it was written

    @property
    def radius(self) -> float:
        return self.size * 0.95

    @property
    def box(self) -> tuple[float, float, float, float]:
        if self.kind == STEP:
            (x, y), r = self.points[0], self.radius
            return x - r, y - r, x + r, y + r
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        return min(xs), min(ys), max(xs) + self.extent[0], max(ys) + self.extent[1]

    @property
    def counts(self) -> bool:
        """False for an accidental click that draws nothing."""
        if self.kind == TEXT:
            return bool(self.text.strip())
        if self.kind == STEP:
            return True
        left, top, right, bottom = self.box
        if self.kind in AREAS:
            return right - left >= 3 and bottom - top >= 3
        return max(right - left, bottom - top) >= 3


def next_number(marks) -> int:
    return max((m.number for m in marks if m.kind == STEP), default=0) + 1


def line_width(width: int, height: int) -> int:
    """As thick as the picture needs: visible on a whole monitor, not clumsy on a small area."""
    return round(max(3, min(8, min(width, height) / 200)))


# ----- finding

def to_segment(point, start, end) -> float:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    along = 0 if not length else max(0, min(1, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length))
    return math.hypot(point[0] - start[0] - along * dx, point[1] - start[1] - along * dy)


def inside(mark: Mark, x, y, slack=0.0) -> bool:
    left, top, right, bottom = mark.box
    return left - slack <= x <= right + slack and top - slack <= y <= bottom + slack


def on(mark: Mark, x, y, slack: float) -> bool:
    """Whether a click at this place is on what can be seen of the mark."""
    if mark.kind == STEP:
        return math.dist(mark.points[0], (x, y)) <= mark.radius + slack
    if mark.kind in (TEXT, HIDE):
        return inside(mark, x, y, slack)
    reach = mark.size / 2 * (HIGHLIGHT_WIDTH if mark.kind == HIGHLIGHT else 1) + slack
    left, top, right, bottom = mark.box
    if mark.kind == BOX:
        corners = (left, top), (right, top), (right, bottom), (left, bottom)
        return any(to_segment((x, y), a, b) <= reach for a, b in zip(corners, corners[1:] + corners[:1]))
    if mark.kind == ELLIPSE:
        across, down = max(0.5, (right - left) / 2), max(0.5, (bottom - top) / 2)
        dx, dy = x - (left + right) / 2, y - (top + bottom) / 2
        far = math.hypot(dx, dy)
        turn = math.atan2(dy / down, dx / across)
        return abs(far - math.hypot(across * math.cos(turn), down * math.sin(turn))) <= reach
    points = mark.points if len(mark.points) > 1 else mark.points * 2
    return any(to_segment((x, y), a, b) <= reach for a, b in zip(points, points[1:]))


def stack(marks, x, y, slack: float, frames=False) -> list[int]:
    """Every mark at this place, the topmost first. Of a box and an ellipse only the line counts, so that it stays easy
    to draw inside of them; with `frames` those the place is inside of come after the others."""
    order = range(len(marks) - 1, -1, -1)
    hit = [index for index in order if on(marks[index], x, y, slack)]
    if frames:
        hit += [index for index in order if index not in hit and marks[index].kind in (BOX, ELLIPSE) and inside(marks[index], x, y)]
    return hit


def following(under: list[int], selected: int | None) -> int | None:
    """What another click in the same place selects: the next one below, and after the lowest the topmost again."""
    if not under:
        return None
    return under[(under.index(selected) + 1) % len(under)] if selected in under else under[0]


def step_through(count: int, selected: int | None, back=False) -> int | None:
    """Tab and Shift+Tab."""
    if not count:
        return None
    if selected is None:
        return count - 1 if back else 0
    return (selected + (-1 if back else 1)) % count


# ----- changing

def moved(mark: Mark, dx, dy) -> Mark:
    return replace(mark, points=tuple((x + dx, y + dy) for x, y in mark.points))


def handles(mark: Mark, apart=0.0) -> dict:
    """Name -> place. Areas: n, ne, e, ... ; lines: start and end; text and steps: one corner that sets the size.
    `apart`: how far from each other they have to be, so that each can be grabbed, however small the mark looks."""
    first, last = mark.points[0], mark.points[-1]
    left, top, right, bottom = mark.box
    width, height = right - left, bottom - top
    long = math.dist(first, last)
    # A highlighted line of text is a line too: with eight handles they would lie on top of each other.
    if mark.kind in FROM_TO or mark.kind in FREE and min(width, height) <= apart and long > 0.8 * max(width, height):
        along = ((last[0] - first[0]) / long, (last[1] - first[1]) / long) if long else (1, 0)
        out = max(0.0, apart - long) / 2
        return {"start": (first[0] - along[0] * out, first[1] - along[1] * out),
                "end": (last[0] + along[0] * out, last[1] + along[1] * out)}
    across, down = max(0.0, apart - width) / 2, max(0.0, apart - height) / 2
    left, top, right, bottom = left - across, top - down, right + across, bottom + down
    if mark.kind in WRITTEN:
        return {"se": (right, bottom)}
    middle, centre = (top + bottom) / 2, (left + right) / 2
    places = {"nw": (left, top), "n": (centre, top), "ne": (right, top), "e": (right, middle), "se": (right, bottom),
              "s": (centre, bottom), "sw": (left, bottom), "w": (left, middle)}
    if width < 2 * apart:
        del places["n"], places["s"]
    if height < 2 * apart:
        del places["e"], places["w"]
    return places


def handle_at(mark: Mark, x, y, slack: float, apart=0.0) -> str | None:
    near = [(math.dist(place, (x, y)), name) for name, place in handles(mark, apart).items()]
    distance, name = min(near)
    return name if distance <= slack else None


def corner(mark: Mark, handle: str) -> tuple[float, float]:
    """Where the end, side or corner itself is that a handle stands for."""
    if handle in ("start", "end"):
        return mark.points[0 if handle == "start" else -1]
    left, top, right, bottom = mark.box
    return (left if "w" in handle else right if "e" in handle else (left + right) / 2,
            top if "n" in handle else bottom if "s" in handle else (top + bottom) / 2)


def in_proportion(mark: Mark, handle: str, x, y) -> tuple[float, float]:
    """The place for a corner that keeps the shape: as high for its width as before."""
    left, top, right, bottom = mark.box
    if handle not in ("nw", "ne", "se", "sw") or right - left < 1e-6 or bottom - top < 1e-6:
        return x, y
    fixed = right if "w" in handle else left, bottom if "n" in handle else top
    dx, dy = x - fixed[0], y - fixed[1]
    factor = max(abs(dx) / (right - left), abs(dy) / (bottom - top))
    return fixed[0] + math.copysign(factor * (right - left), dx), fixed[1] + math.copysign(factor * (bottom - top), dy)


def resized(mark: Mark, handle: str, x, y) -> Mark:
    """The mark after its handle was pulled to x, y. Pulled over the opposite side, it turns over."""
    if handle in ("start", "end"):
        if mark.kind in FROM_TO:
            ends = [mark.points[0], mark.points[-1]]
            ends[0 if handle == "start" else 1] = (x, y)
            return replace(mark, points=tuple(ends))
        # Something drawn by hand turns and stretches as a whole around its other end.
        fixed, end = (complex(*mark.points[i]) for i in ((-1, 0) if handle == "start" else (0, -1)))
        turn = (complex(x, y) - fixed) / (end - fixed) if end != fixed else 1
        places = [fixed + (complex(*point) - fixed) * turn for point in mark.points]
        return replace(mark, points=tuple((place.real, place.imag) for place in places))
    left, top, right, bottom = mark.box
    if mark.kind in WRITTEN:
        old = max(1.0, bottom - top)
        new = y - top if mark.kind == TEXT else 2 * max(x - mark.points[0][0], y - mark.points[0][1])
        size = max(8.0, min(400.0, mark.size * max(new, 1) / old))
        return replace(mark, size=size, extent=tuple(value * size / mark.size for value in mark.extent))
    new = [left, top, right, bottom]
    if "w" in handle:
        new[0] = x
    if "e" in handle:
        new[2] = x
    if "n" in handle:
        new[1] = y
    if "s" in handle:
        new[3] = y
    if mark.kind in AREAS:
        return replace(mark, points=((new[0], new[1]), (new[2], new[3])))
    across, down = (new[2] - new[0]) / max(1e-6, right - left), (new[3] - new[1]) / max(1e-6, bottom - top)
    return replace(mark, points=tuple((new[0] + (px - left) * across, new[1] + (py - top) * down)
                                      for px, py in mark.points))


def duplicate(mark: Mark, marks, limits, seed: int) -> Mark:
    """A second one a bit further down to the right, or up or left when that would leave the picture. A step gets the
    next number, because two with the same one would say nothing."""
    left, top, right, bottom = mark.box
    away = max(16, mark.size * 1.5)
    new = moved(mark, away if right + away <= limits[2] else -away, away if bottom + away <= limits[3] else -away)
    if mark.kind == STEP:
        return replace(new, number=next_number(marks))
    return replace(new, seed=seed) if mark.kind == HIDE else new


# ----- the small bar beside the selected mark

def room(mark: Mark) -> tuple[float, float, float, float]:
    """Everything that is painted, with thick lines, the head of an arrow and the number of a ruler."""
    left, top, right, bottom = mark.box
    wide = {HIDE: 0, STEP: 0, TEXT: mark.size / 9, HIGHLIGHT: mark.size * HIGHLIGHT_WIDTH / 2, ARROW: mark.size * 3.2,
            RULER: 9 + mark.size * 2 + 1.5 * max(15, mark.size * 5)}.get(mark.kind, mark.size * 0.8 + 1)
    side = wide + 3 * max(15, mark.size * 5) if mark.kind == RULER and bottom - top > right - left else wide
    return left - side, top - wide, right + side, bottom + wide


def beside(box, size, area, gap=14) -> tuple[float, float]:
    """Where the small bar goes: above the mark, else below, right or left of it, always inside `area` (width, height).
    When the mark fills everything: just inside its upper edge, which for a box is an empty place."""
    left, top, right, bottom = box
    width, height = size
    edge = 6
    across = min(max(edge, (left + right - width) / 2), max(edge, area[0] - width - edge))
    down = min(max(edge, (top + bottom - height) / 2), max(edge, area[1] - height - edge))
    for x, y in ((across, top - gap - height), (across, bottom + gap), (right + gap, down), (left - gap - width, down)):
        if edge <= x <= area[0] - width - edge and edge <= y <= area[1] - height - edge:
            return x, y
    return across, min(max(edge, top + gap), max(edge, area[1] - height - edge))


# ----- undo and redo

@dataclass(frozen=True)
class State:
    marks: tuple = ()
    crop: tuple | None = None  # left, top, right, bottom in pixels of the original picture


class History:
    """Every change makes a new state; undo and redo walk through them."""

    def __init__(self, handled: bool = True):
        self.states = [State()]
        self.index = 0
        self.kept: State | None = self.states[0] if handled else None  # what was last copied or saved
        self.together: tuple | None = None  # what the last change belongs to, if more of the same may join it

    @property
    def now(self) -> State:
        return self.states[self.index]

    def _go(self, state: State, together=None):
        """`together`: changes in a row with the same name are one step, like a slider that is pulled."""
        if state == self.now:
            return False
        if together is None or together != self.together:
            self.index += 1
        self.states[self.index:] = [state]
        self.together = together
        return True

    def settle(self):
        """What comes next is a step of its own."""
        self.together = None

    def add(self, mark: Mark) -> bool:
        return mark.counts and self._go(replace(self.now, marks=(*self.now.marks, mark)))

    def change(self, index: int, mark: Mark, how: str = "") -> bool:
        """`how`: a name for changes that come in small steps ("size", "nudge")."""
        marks = list(self.now.marks)
        marks[index] = mark
        return mark.counts and self._go(replace(self.now, marks=tuple(marks)), (how, index) if how else None)

    def order(self, index: int, front: bool) -> int:
        """To the front or to the back of all others. Returns the new index."""
        marks = list(self.now.marks)
        mark = marks.pop(index)
        new = len(marks) if front else 0
        marks.insert(new, mark)
        self._go(replace(self.now, marks=tuple(marks)))
        return new

    def remove(self, index: int) -> bool:
        marks = self.now.marks
        return self._go(replace(self.now, marks=marks[:index] + marks[index + 1:]))

    def crop(self, box) -> bool:
        return self._go(replace(self.now, crop=box))

    def undo(self) -> bool:
        self.settle()
        if self.index:
            self.index -= 1
            return True
        return False

    def redo(self) -> bool:
        self.settle()
        if self.index + 1 < len(self.states):
            self.index += 1
            return True
        return False

    can_undo = property(lambda self: self.index > 0)
    can_redo = property(lambda self: self.index + 1 < len(self.states))

    def keep(self, state: State | None = None):
        """`state`: what was copied or saved, when that took a while."""
        self.settle()
        self.kept = state or self.now

    @property
    def unsaved(self) -> bool:
        return self.kept != self.now


def crop_box(mark_box, size, current=None) -> tuple[int, int, int, int] | None:
    """Whole pixels, inside the picture (or inside what an earlier crop left of it)."""
    limits = current or (0, 0, *size)
    left, top = max(limits[0], math.floor(mark_box[0] + 0.5)), max(limits[1], math.floor(mark_box[1] + 0.5))
    right, bottom = min(limits[2], math.floor(mark_box[2] + 0.5)), min(limits[3], math.floor(mark_box[3] + 0.5))
    return (left, top, right, bottom) if right - left >= 1 and bottom - top >= 1 else None
