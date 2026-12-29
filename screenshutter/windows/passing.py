"""A message that is gone when it has been read: shown like the others, then taken out of the notification centre again,
so what was read from the screen is not kept there."""
from __future__ import annotations

from gi.repository import GLib

KEY, KEPT = "passing", 25  # seconds; Windows shows a message for about 5, longer when the owner points at it


class Passing:
    def __init__(self, notices):
        self.notices, self.timer = notices, 0

    def show(self, title: str, text: str):
        self.close()
        self.notices.show(KEY, title, text)
        self.timer = GLib.timeout_add_seconds(KEPT, self.close)

    def close(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
            self.notices.withdraw(KEY)
        return GLib.SOURCE_REMOVE
