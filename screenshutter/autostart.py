"""Starting when the owner signs in: one small file in their autostart folder, which only this switch makes and removes.
Desktops that follow the freedesktop.org rules read it."""
from __future__ import annotations

import os
from pathlib import Path

from .paths import small_text


class Autostart:
    def __init__(self, path: Path, program: Path):
        self.path, self.program = path, program

    @property
    def on(self) -> bool:
        """The file can also be switched off by another program, which only adds a line to it."""
        try:
            lines = [line.strip().replace(" ", "").lower() for line in small_text(self.path).splitlines()]
        except (OSError, ValueError):
            return False
        return not {"hidden=true", "x-gnome-autostart-enabled=false"} & set(lines)

    def turn(self, on: bool) -> None:
        if not on:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        escaped = str(self.program)
        for sign in '\\"`$':
            escaped = escaped.replace(sign, "\\" + sign)
        escaped = escaped.replace("\\", "\\\\").replace("%", "%%")
        temporary = self.path.with_name(self.path.name + ".new")
        # TryExec: when the program was removed, the desktop skips this without a word.
        temporary.write_text("[Desktop Entry]\nType=Application\nName=ScreenShutter\n"
                             "Comment=Waits in the top bar\nIcon=local.screenshutter.ScreenShutter\n"
                             f'TryExec={self.program}\nExec="{escaped}" background\n'
                             "NoDisplay=true\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")
        os.replace(temporary, self.path)
