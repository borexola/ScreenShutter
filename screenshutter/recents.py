"""The newest shots and recordings, straight from their folders: there is no list to keep, so nothing can go stale."""
from __future__ import annotations

import re
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

PICTURES, VIDEOS = (".png", ".jpg", ".jpeg", ".webp"), (".mp4", ".mkv")
OURS = re.compile(r"^(Screenshot|Recording) \d{4}-\d\d-\d\d \d\d-\d\d-\d\d")


def video_kind(path: Path) -> str:
    """"mp4" or "mkv" by what is in it, whatever it is called, or "". A playlist with the name of a recording would make
    whoever plays it fetch something from the internet."""
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            return ""
        with path.open("rb") as file:
            start = file.read(8)
    except (OSError, ValueError):
        return ""
    return "mp4" if start[4:] == b"ftyp" else "mkv" if start[:4] == b"\x1a\x45\xdf\xa3" else ""


@dataclass(frozen=True)
class Recent:
    path: Path
    changed: float
    video: bool

    @property
    def _taken(self):
        """(when it was taken, what else is in the name), or None."""
        found = re.match(r"^\w+ (\d{4}-\d\d-\d\d \d\d-\d\d-\d\d)(.*)$", self.path.stem)
        try:
            return datetime.strptime(found[1], "%Y-%m-%d %H-%M-%S"), found[2]
        except (TypeError, ValueError):
            return None

    @property
    def when(self) -> str:
        """Dec 28, 20:13 marked"""
        taken = self._taken
        return taken[0].strftime("%b %d, %H:%M") + taken[1] if taken else self.path.stem

    @property
    def date(self) -> str:
        """Dec 28, 2026, 20:13"""
        taken = self._taken
        return (taken[0] if taken else datetime.fromtimestamp(self.changed)).strftime("%b %d, %Y, %H:%M")


class Browse:
    """Going through the recent ones, one at a time."""

    def __init__(self, items, item):
        self.items = list(items)
        self.index = self.items.index(item)

    @property
    def item(self) -> Recent:
        return self.items[self.index]

    def can(self, by: int) -> bool:
        return 0 <= self.index + by < len(self.items)

    def step(self, by: int) -> bool:
        if self.can(by):
            self.index += by
            return True
        return False

    def remove(self, item) -> int:
        """Then the next one is shown, or the one before it at the end. Returns where it was."""
        at = self.items.index(item)
        del self.items[at]
        if at < self.index or self.index == len(self.items):
            self.index = max(0, self.index - 1)
        return at

    def put_back(self, item, at: int) -> None:
        if item not in self.items:
            self.items.insert(at, item)
        self.index = self.items.index(item)


def newest(folders, limit: int = 8, busy=()) -> list[Recent]:
    found = {}
    for folder in dict.fromkeys(folders):
        try:
            paths = list(folder.iterdir())
        except OSError:
            continue
        for path in paths:
            ending = path.suffix.lower()
            if ending in PICTURES + VIDEOS and OURS.match(path.stem) and path not in busy:
                try:
                    details = path.stat()
                except OSError:
                    continue  # a link to nothing, or just deleted: the others are still there
                if details.st_size and stat.S_ISREG(details.st_mode):
                    found[path] = Recent(path, details.st_mtime, ending in VIDEOS)
    return sorted(found.values(), key=lambda item: item.changed, reverse=True)[:limit]
