"""The settings, one small JSON file. Everything that is missing or damaged falls back to a sensible default."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .geometry import Layout, Monitor
from .paths import small_text

AREA, POINTER, DEFAULT, ALL = "area", "pointer", "default", "all"
KEY_ACTIONS = (AREA, POINTER, DEFAULT, ALL)
COPY_SAVE, COPY, SAVE, MARK_UP = "copy-save", "copy", "save", "mark-up"
AFTER = (MARK_UP, COPY_SAVE, COPY, SAVE)
DELAYS = (0, 3, 5, 10)
RATES = (30, 60)


def clean(value, longest: int = 4000) -> str:
    """Text out of a file, or '' when it has something in it that neither the screen nor the disk can take."""
    if not isinstance(value, str) or len(value) > longest or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return ""
    try:
        value.encode("utf-8")  # half a character
    except UnicodeEncodeError:
        return ""
    return value


@dataclass
class Settings:
    key_action: str = AREA
    after: str = MARK_UP
    copy_always: bool = True  # every shot on the clipboard at once, also with "Mark up" or "Save" (1.3.1)
    folder: str = ""  # empty: Screenshots in the Pictures folder
    delay: int = 0  # the timer: never saved, and back to 0 when the owner closes the window
    silent: bool = False  # a frame of GNOME's screen sharing instead of its screenshot: no flash and no sound
    shot_pointer: bool = False  # only possible with `silent`
    default_monitor: str = ""  # a monitor key; empty: the main one
    monitors: dict = field(default_factory=dict)  # monitor key -> {"included": bool, "name": str}
    record_computer: bool = False  # the sound the computer plays
    record_microphone: bool = False
    record_pointer: bool = True
    record_fps: int = 30
    record_countdown: int = 3
    record_folder: str = ""  # empty: Recordings in the Videos folder
    check_updates: bool = True  # asks GitHub about once a day whether a newer version is out

    @classmethod
    def from_dict(cls, data) -> "Settings":
        new = cls()
        if not isinstance(data, dict):
            return new
        for name, allowed in (("key_action", KEY_ACTIONS), ("after", AFTER), ("record_fps", RATES),
                              ("record_countdown", DELAYS)):
            if data.get(name) in allowed and not isinstance(data[name], bool):
                setattr(new, name, data[name])
        for name in ("record_computer", "record_microphone", "record_pointer", "silent", "shot_pointer", "check_updates",
                     "copy_always"):
            if isinstance(data.get(name), bool):
                setattr(new, name, data[name])
        new.default_monitor = clean(data.get("default_monitor"))
        for name in ("folder", "record_folder"):
            if os.path.isabs(clean(data.get(name))):
                setattr(new, name, data[name])
        if isinstance(data.get("monitors"), dict):
            for key, value in data["monitors"].items():
                if isinstance(value, dict) and clean(key):
                    new.monitors[key] = {"included": value.get("included") is not False, "name": clean(value.get("name"))}
        return new

    def copies(self) -> bool:
        """Whether a shot goes to the clipboard the moment it is taken."""
        return self.after in (COPY_SAVE, COPY) or self.copy_always

    def to_dict(self) -> dict:
        data = asdict(self)
        del data["delay"]
        return data

    def countdown(self, waited: bool) -> int:
        """Seconds to count down before a recording. The timer takes the place of the recording's own setting, they are
        never added together. `waited`: the timer has already run, before the screen was frozen."""
        return 0 if waited else self.delay or self.record_countdown

    # ----- monitors

    def entry_key(self, monitor: Monitor, layout: Layout) -> str:
        """The stored key for a connected monitor. The same model in another socket is the same monitor, as long as
        it is clear which one is meant; with two of a kind, the socket decides."""
        if monitor.key in self.monitors:
            return monitor.key
        kind = (monitor.maker, monitor.model)
        if not monitor.model or sum((m.maker, m.model) == kind for m in layout.monitors) > 1:
            return monitor.key
        moved = [key for key in self.monitors if tuple(key.split("|")[:2]) == kind]
        return moved[0] if len(moved) == 1 else monitor.key

    def is_included(self, monitor: Monitor, layout: Layout) -> bool:
        return self.monitors.get(self.entry_key(monitor, layout), {}).get("included", True)

    def included(self, layout: Layout) -> tuple[Monitor, ...]:
        """Never empty: when the only monitors that count are unplugged, the ones that are there are used."""
        return tuple(m for m in layout.monitors if self.is_included(m, layout)) or layout.monitors

    def default(self, layout: Layout) -> Monitor:
        included = self.included(layout)
        chosen = next((m for m in included if self.default_monitor
                       and self.default_monitor in (m.key, self.entry_key(m, layout))), None)
        return chosen or (layout.primary if layout.primary in included else included[0])

    def default_is_missing(self, layout: Layout) -> bool:
        return bool(self.default_monitor) and not any(
            self.default_monitor in (m.key, self.entry_key(m, layout)) for m in layout.monitors)

    def set_included(self, monitor: Monitor, layout: Layout, included: bool) -> bool:
        """False when refused: at least one connected monitor has to stay in."""
        if not included and self.included(layout) == (monitor,):
            return False
        self._remember(monitor, layout)["included"] = included
        return True

    def set_default(self, monitor: Monitor, layout: Layout) -> None:
        self._remember(monitor, layout)["included"] = True
        self.default_monitor = monitor.key

    def _remember(self, monitor: Monitor, layout: Layout) -> dict:
        old = self.entry_key(monitor, layout)
        entry = self.monitors.pop(old, {"included": True})
        entry["name"] = monitor.name
        self.monitors[monitor.key] = entry
        if self.default_monitor == old:
            self.default_monitor = monitor.key
        return entry

    def not_connected(self, layout: Layout) -> list[str]:
        present = {self.entry_key(m, layout) for m in layout.monitors}
        return [value["name"] or key.split("|")[-1] for key, value in self.monitors.items() if key not in present]


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "screenshutter"


def state_dir() -> Path:
    """For what belongs to this computer only and may go, such as the note about a running recording."""
    windows = os.environ.get("LOCALAPPDATA") if sys.platform == "win32" else None
    base = os.environ.get("XDG_STATE_HOME") or windows or Path.home() / ".local/state"
    return Path(base) / "screenshutter"


def write_json(path: Path, data) -> None:
    """Written beside it and moved into place, so a crash leaves the old or the new file, never half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path):
    try:
        return json.loads(small_text(path))
    except (OSError, ValueError, RecursionError):
        return None


def load(folder: Path | None = None) -> Settings:
    return Settings.from_dict(read_json((folder or config_dir()) / "settings.json"))


def save(settings: Settings, folder: Path | None = None) -> None:
    write_json((folder or config_dir()) / "settings.json", settings.to_dict())
