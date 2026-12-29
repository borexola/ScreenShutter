"""The area that was picked last, for taking the same one again. It is kept per arrangement of the monitors, because on
other monitors the same place is something else."""
from __future__ import annotations

from pathlib import Path

from .geometry import Layout, Selection
from .settings import clean, read_json, write_json

KEEP = 8  # arrangements


def arrangement(layout: Layout) -> str:
    return "  ".join(f"{m.key} {m.rect.x:g},{m.rect.y:g} {m.rect.width:g}x{m.rect.height:g} at {m.scale:g}"
                     for m in layout.monitors)


class Areas:
    def __init__(self, path: Path):
        self.path = path
        data = read_json(path)
        self.items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def remember(self, layout: Layout, selection: Selection) -> None:
        here = arrangement(layout)
        item = {"arrangement": here, "monitors": [{"key": m.key, "name": m.name} for m in selection.monitors],
                "origin": list(selection.origin), "scale": selection.scale, "box": list(selection.box)}
        self.items = [item, *(old for old in self.items if old.get("arrangement") != here)][:KEEP]
        try:
            write_json(self.path, self.items)
        except OSError:
            pass  # it still counts until the program ends

    def find(self, layout: Layout, included=None) -> tuple[Selection | None, str]:
        """(the area, '') or (None, why not). It is never moved to another place or another monitor."""
        here = arrangement(layout)
        for item in self.items:
            if item.get("arrangement") == here:
                selection = self._read(item, layout)
                if selection is None:
                    break
                out = [m.name for m in selection.monitors if included is not None and m not in included]
                if out:
                    return None, f"The area was on {' and '.join(out)}, which is left out now."
                return selection, ""
        if not self.items:
            return None, "There is no area yet. Pick one first, by dragging."
        try:
            before = [(m["key"], m["name"]) for m in self.items[0]["monitors"]]
        except (KeyError, TypeError):
            before = []
        present = {m.key for m in layout.monitors}
        gone = [clean(name) or "a monitor" for key, name in before if key not in present]
        if gone:
            return None, f"The area was on {' and '.join(gone)}, which is not connected now."
        return None, "The monitors are arranged differently now. Pick the area again."

    @staticmethod
    def _read(item, layout) -> Selection | None:
        """Nothing from a damaged file is believed."""
        try:
            keys = {m["key"] for m in item["monitors"]}
            monitors = tuple(m for m in layout.monitors if m.key in keys)
            origin, scale = tuple(map(float, item["origin"])), float(item["scale"])
            box = tuple(int(value) for value in item["box"])
            selection = Selection(origin, scale, box, monitors)
            proper = len(origin) == 2 and len(box) == 4 and len(monitors) == len(keys) > 0 and box[0] < box[2] and box[1] < box[3] \
                and scale == max(m.scale for m in monitors)
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        return selection if proper and layout.between(selection.rect, monitors) == selection else None
