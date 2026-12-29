"""Where this copy of the program lives: for one person under their home, or for everybody from the package."""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

CHOSEN = "SCREENSHUTTER_CHOSE_RENDERER"  # says that GSK_RENDERER is from us
SMALL = 1 << 20  # bytes that a file of ours can have at most; settings are never larger
FOR_EVERYBODY = Path("/usr/bin/screenshutter")


def program() -> Path:
    """The command that starts this copy."""
    if sys.platform == "win32":  # <install>\app\screenshutter\paths.py
        return Path(os.path.abspath(__file__)).parents[2] / "bin" / "ScreenShutter.exe"
    if Path(__file__).resolve().is_relative_to("/usr"):
        return FOR_EVERYBODY
    return Path.home() / ".local/bin/screenshutter"


def command(*words: str) -> str:
    """The same as one line, for a shortcut key."""
    if sys.platform == "win32":
        return subprocess.list2cmdline([str(program()), *words])
    return " ".join(map(shlex.quote, (str(program()), *words)))


def small_text(path: Path, encoding="utf-8") -> str:
    """What is in one of our own small files. Not more than that: something else may lie there by now."""
    with path.open("rb") as file:
        found = file.read(SMALL + 1)
    if len(found) > SMALL:
        raise ValueError(f"{path.name} is too large")
    return found.decode(encoding)


def choose_renderer() -> None:
    """How GTK draws. It would take Vulkan by itself, and with NVIDIA's driver that leaves threads behind which wake up
    250 times a second for as long as the program runs, also when it only waits. OpenGL does nothing then. Whoever has
    chosen something keeps it. Before GTK is loaded; `handover.launch` keeps it away from other programs."""
    if sys.platform.startswith("linux") and not os.environ.get("GSK_RENDERER"):
        os.environ.update(GSK_RENDERER="gl", **{CHOSEN: "1"})


def autostart_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "autostart" / "local.screenshutter.ScreenShutter.desktop"
