"""Measuring between two points, in real pixels."""
from __future__ import annotations

import math
from dataclasses import dataclass


def lock(start, end) -> tuple[float, float]:
    """Moves the end so that the line runs level, straight up, or at exactly 45 degrees, whichever is nearest."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    step = round(math.atan2(dy, dx) / (math.pi / 4)) % 8
    if step % 4 == 0:
        return end[0], start[1]
    if step % 4 == 2:
        return start[0], end[1]
    side = (abs(dx) + abs(dy)) / 2
    return start[0] + math.copysign(side, dx), start[1] + math.copysign(side, dy)


def square(start, end) -> tuple[float, float]:
    """The end that makes a square or a circle."""
    side = max(abs(end[0] - start[0]), abs(end[1] - start[1]))
    return start[0] + math.copysign(side, end[0] - start[0]), start[1] + math.copysign(side, end[1] - start[1])


@dataclass(frozen=True)
class Measure:
    """From the edge of one pixel to the edge of another, so a button 120 pixels wide measures 120."""
    width: int
    height: int

    @property
    def length(self) -> float:
        return math.hypot(self.width, self.height)

    @property
    def angle(self) -> float:
        """Of the line, not of the direction it was drawn in: level is 0, straight up is 90, below 180."""
        return round(math.degrees(math.atan2(-self.height, self.width)) % 180, 1) % 180

    @property
    def text(self) -> str:
        return f"{number(self.length)} px"

    @property
    def details(self) -> str:
        return f"{abs(self.width)} × {abs(self.height)}   ·   {number(self.angle)}°"


def number(value: float) -> str:
    """523.4, but 523 and not 523.0."""
    return f"{value:.1f}".removesuffix(".0")


def measure(start, end, scale: float = 1.0) -> Measure:
    """`scale`: pixels per unit of the points. Both ends are put on the nearest edge between two pixels first."""
    (x0, y0), (x1, y1) = ((round_half_up(x * scale), round_half_up(y * scale)) for x, y in (start, end))
    return Measure(x1 - x0, y1 - y0)


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)
