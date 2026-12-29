"""The parts that depend on the desktop, under the same names for GNOME and for Windows. Everything else in the program is
the same on both. What each part has to do is written in its Linux version."""
from __future__ import annotations

import sys

WINDOWS = sys.platform == "win32"

if WINDOWS:
    from .windows import files as trash
    from .windows.capture import Capture
    from .windows.monitors import Monitors
    from .windows.screen import Share, Token
    DESKTOP, BIN = "Windows", "Recycle Bin"
    WHERE_THE_TIME_IS = "The icon beside the clock turns red: point at it for the time, right-click it to pause and stop."
    WHERE_IT_WAITS = "It waits beside the clock, without a window. With a key of its own it starts anyway"

    def screenshots_permission() -> str:
        return "yes"  # Windows does not ask
else:
    from . import trash
    from .asking import screenshots_permission
    from .capture import Capture
    from .monitors import Monitors
    from .share import Share, Token
    DESKTOP, BIN = "GNOME", "Bin"
    WHERE_THE_TIME_IS = "The time is in the top bar, with a menu to pause and stop."
    WHERE_IT_WAITS = "It waits in the top bar, without a window"
