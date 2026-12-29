"""The rules of a screen recording, without any video in here: the states it goes through, how long it is, what is
left out by a pause, where each monitor's stream goes, and when the disk is too full."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .geometry import Layout, Monitor, Selection

SECOND = 1_000_000_000
MIB = 1024 * 1024
SPACE_TO_START, SPACE_TO_GO_ON = 2048 * MIB, 512 * MIB


class State(Enum):
    IDLE = "idle"
    ASKING = "asking"  # GNOME asks what may be recorded
    COUNTDOWN = "countdown"
    RECORDING = "recording"
    PAUSED = "paused"
    FINISHING = "finishing"


NEXT = {
    State.IDLE: {State.ASKING},
    State.ASKING: {State.COUNTDOWN, State.RECORDING, State.IDLE},
    State.COUNTDOWN: {State.RECORDING, State.IDLE},
    State.RECORDING: {State.PAUSED, State.FINISHING, State.IDLE},
    State.PAUSED: {State.RECORDING, State.FINISHING, State.IDLE},
    State.FINISHING: {State.IDLE},
}


class Progress:
    """The state, and the time that is in the recording. `clock` gives seconds."""

    def __init__(self, clock):
        self.clock = clock
        self.state = State.IDLE
        self._done, self._since = 0.0, None

    def go(self, state: State) -> bool:
        """False, and nothing changes, when that cannot follow: a second click on Stop is not an error."""
        if state not in NEXT[self.state]:
            return False
        if state == State.RECORDING:
            if self.state != State.PAUSED:
                self._done = 0.0
            self._since = self.clock()
        elif self._since is not None:
            self._done += self.clock() - self._since
            self._since = None
        self.state = state
        return True

    def hold(self, on: bool):
        """Stops the clock for a moment without being paused: while the menu that stops it is open."""
        if on and self._since is not None:
            self._done += self.clock() - self._since
            self._since = None
        elif not on and self.state == State.RECORDING and self._since is None:
            self._since = self.clock()

    @property
    def elapsed(self) -> float:
        return self._done + (self.clock() - self._since if self._since is not None else 0)

    @property
    def active(self) -> bool:
        return self.state in (State.RECORDING, State.PAUSED)


def time_text(seconds: float) -> str:
    seconds = int(seconds)
    hours, minutes, seconds = seconds // 3600, seconds // 60 % 60, seconds % 60
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


class Pauses:
    """Takes the paused parts out of the time stamps, for picture and sound alike, so they stay together.
    All times in nanoseconds, moved to whole frames so the frame rate stays even after a pause."""

    def __init__(self, fps: int):
        self.frame = SECOND // fps
        self.cuts: list[list] = []  # [from, to]; to is None while paused

    @property
    def paused(self) -> bool:
        return bool(self.cuts) and self.cuts[-1][1] is None

    def _whole(self, time: int) -> int:
        return -(-time // self.frame) * self.frame

    def pause(self, time: int):
        if not self.cuts or self.cuts[-1][1] is not None:
            self.cuts.append([self._whole(time), None])

    def resume(self, time: int):
        if self.cuts and self.cuts[-1][1] is None:
            self.cuts[-1][1] = max(self.cuts[-1][0], self._whole(time))

    def place(self, time: int) -> int | None:
        """The time in the recording, or None for something that happened during a pause."""
        removed = 0
        for start, end in self.cuts:
            if time < start:
                break
            if end is None or time < end:
                return None
            removed += end - start
        return time - removed


@dataclass(frozen=True)
class Input:
    """One monitor's stream: bring it to `size`, cut `crop` (left, top, right, bottom) out of it, put it at `at`."""
    monitor: Monitor
    size: tuple[int, int]
    crop: tuple[int, int, int, int]
    at: tuple[int, int]


@dataclass(frozen=True)
class Plan:
    size: tuple[int, int]
    inputs: tuple[Input, ...]


class TooSmall(Exception):
    pass


def plan(layout: Layout, selection: Selection) -> Plan:
    """Where every stream goes in the video. Video needs an even width and height: an odd row at the right or the
    bottom is left out."""
    width, height = (value - value % 2 for value in selection.size)
    if width < 16 or height < 16:
        raise TooSmall("The area is too small to record. Pick at least 16 × 16 pixels.")
    inputs = []
    for piece, monitor in zip(layout.shot(selection, whole_picture(layout)).pieces, _touched(layout, selection)):
        right = min(piece.crop[2], piece.crop[0] + width - piece.at[0])
        bottom = min(piece.crop[3], piece.crop[1] + height - piece.at[1])
        if right > piece.crop[0] and bottom > piece.crop[1]:
            inputs.append(Input(monitor, piece.size, (piece.crop[0], piece.crop[1], right, bottom), piece.at))
    return Plan((width, height), tuple(inputs))


def whole_picture(layout: Layout) -> tuple[int, int]:
    scale = max(m.scale for m in layout.monitors)
    return round(layout.bounds.width * scale), round(layout.bounds.height * scale)


def _touched(layout: Layout, selection: Selection):
    box = selection.rect
    return [m for m in selection.monitors if m.rect.intersect(box)]


def match_streams(layout: Layout, streams) -> dict:
    """Which stream is which monitor. GNOME gives (node, {"position", "size"}) in desktop units, in any order."""
    found = {}
    for node, details in streams:
        position = details.get("position")
        if position is None:
            continue
        for monitor in layout.monitors:
            corner = round(monitor.rect.x), round(monitor.rect.y)
            if tuple(position) == corner and monitor.connector not in found:
                found[monitor.connector] = node
    if not found and len(streams) == 1 and len(layout.monitors) == 1:
        found[layout.monitors[0].connector] = streams[0][0]
    return found


def missing(needed, found: dict) -> list[Monitor]:
    return [m for m in needed if m.connector not in found]


def room_to_start(free: int) -> bool:
    return free >= SPACE_TO_START


def room_to_go_on(free: int) -> bool:
    return free >= SPACE_TO_GO_ON


def room_to_convert(free: int, size: int) -> bool:
    """The MP4 is made beside the raw file before that one is removed."""
    return free >= size + size // 20 + 64 * MIB
