"""The switch "Start when I sign in" on Windows. The entry under Run is shared with the key (shortcut.py), which needs the
program running: it stays while either of them wants it."""
from __future__ import annotations

from pathlib import Path

from ..settings import read_json, write_json


def wanted(record: Path) -> bool:
    return (read_json(record) or {}).get("on") is True


class Autostart:
    """The same as ../autostart.py for the window: `on` and `turn(on)`."""

    def __init__(self, record: Path, shortcut):
        self.record, self.shortcut = record, shortcut

    @property
    def on(self) -> bool:
        return wanted(self.record)

    def turn(self, on: bool) -> None:
        if on:
            write_json(self.record, {"on": True})
        else:
            self.record.unlink(missing_ok=True)
        self.shortcut.update_start()
