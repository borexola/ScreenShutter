"""What is in the menu of the tray icon. Only the contents, so every desktop can show the same menu its own way."""
from __future__ import annotations

from dataclasses import dataclass

from .recording import State


@dataclass(frozen=True)
class Entry:
    action: str = ""  # what `App.from_tray` gets; empty for a submenu, and for a line between two groups
    text: str = ""
    enabled: bool = True
    inside: tuple = ()

    @property
    def is_line(self) -> bool:
        return not self.text


LINE = Entry()


def entries(state: State = State.IDLE, can_repeat: bool = False, update: str = "") -> tuple[Entry, ...]:
    """`can_repeat`: there is an area from last time that can be taken again. `update`: a newer version that is out."""
    free = state == State.IDLE
    top = {State.IDLE: (),
           State.RECORDING: (Entry("pause", "Pause"), Entry("stop", "Stop and save"), LINE),
           State.PAUSED: (Entry("pause", "Go on"), Entry("stop", "Stop and save"), LINE),
           State.FINISHING: (Entry("wait", "Saving the recording …", False), LINE)}.get(
        state, (Entry("stop", "Cancel the recording"), LINE))
    return (*top,
            Entry("area", "Take a screenshot", free),
            Entry("", "Record", free, (Entry("record-area", "An area", free), Entry("record-monitor", "A monitor", free),
                                       Entry("record-all", "Everything", free))),
            Entry("text", "Copy text", free),
            Entry("ruler", "Ruler", free),
            Entry("again", "Same area again", free and can_repeat),
            LINE,
            Entry("open", "Open ScreenShutter"),
            *((Entry("update", f"ScreenShutter {update} is out"),) if update else ()),
            Entry("settings", "Settings"),
            LINE,
            Entry("quit", "Quit"))
