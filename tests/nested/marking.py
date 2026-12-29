"""Marking up: every kind of mark drawn with the mouse in the real editor, then what is saved and copied.

    python3 -B tests/nested/session.py tests/nested/marking.py
"""
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import session
from PIL import Image, ImageChops

RESULTS = []
TESTS = str(Path(__file__).resolve().parent)


def check(name, right, detail=""):
    RESULTS.append(bool(right))
    print(f"{'ok  ' if right else 'FAIL'} {name}{'   ' + str(detail) if detail != '' else ''}", flush=True)


def main(s):
    import driver as d
    import scene
    d.install()
    d.allow("")
    d.allow(session.APP_ID)
    scene.make(d.OUT / "scene")
    s.start([sys.executable, TESTS + "/show.py", str(d.OUT / "scene")], "show.log")
    time.sleep(3)
    hands = d.Hands()
    left, top, width, height = 2310, 1117, 970, 740  # the list of departures

    def new_editor():
        since = time.monotonic()
        d.app("area")
        d.wait_for("overlay", since)
        time.sleep(0.3)
        hands.drag((left, top), (left + width - 1, top + height - 1))
        path = Path(d.wait_for("saved", since)[1].partition(" ")[2])
        d.activate("mark-up")
        d.wait_for("editor", since)
        time.sleep(1.2)
        return path

    original = new_editor()
    before = Image.open(original).convert("RGB")
    # Where the picture is on the screen: look for its first row, in the middle of the wide monitor.
    seen = d.look(d.OUT / "editor-empty.png").convert("RGB")
    place = find(seen, before, (left, top))
    check("the editor shows the picture at its real size", place is not None, place)

    def at(x, y):
        return place[0] + x, place[1] + y

    draw(hands, at)
    d.look(d.OUT / "editor.png")
    since = time.time_ns()
    hands.key("ctrl", "s")
    time.sleep(1)
    marked = d.newest()
    check("Ctrl+S makes a new file and leaves the first one alone",
          marked != original and marked.name == original.stem + " marked.png" and Image.open(original).convert("RGB").tobytes() == before.tobytes(), marked.name)
    after = Image.open(marked).convert("RGB")
    check("same size", after.size == before.size)
    changed = ImageChops.difference(before, after)
    check("something is drawn at every place", all(changed.crop(box).getbbox() for box in DRAWN.values()),
          [name for name, box in DRAWN.items() if not changed.crop(box).getbbox()])
    check("nothing is changed anywhere else", untouched(changed), "")
    hidden = after.crop(HIDDEN)
    check("what was hidden is gone: only a few plain blocks are left", len(set(hidden.get_flattened_data())) < 60,
          f"{len(set(before.crop(HIDDEN).get_flattened_data()))} colours before, {len(set(hidden.get_flattened_data()))} after")
    d.look(d.OUT / "removal.png")
    hands.key("esc")  # keep the first picture
    time.sleep(0.6)
    hands.key("ctrl", "c")
    time.sleep(0.8)
    pasted = subprocess.run([sys.executable, TESTS + "/paste.py"], capture_output=True, timeout=30).stdout
    check("Ctrl+C copies the marked picture", pasted and Image.open(io.BytesIO(pasted)).convert("RGB").tobytes() == after.tobytes())

    # ----- undo everything, redo everything
    time.sleep(0.6)
    hands.click(*at(20, 20))  # the pasting window had the keyboard; with the select tool a click changes nothing
    for _ in range(16):
        hands.key("ctrl", "z")
    time.sleep(0.4)
    count = len(list(d.PICTURES.iterdir()))
    hands.key("ctrl", "s")
    time.sleep(1)
    check("undo leads back to the first picture, which is on the disk already", len(list(d.PICTURES.iterdir())) == count)
    hands.key("ctrl", "c")
    time.sleep(0.8)
    pasted = subprocess.run([sys.executable, TESTS + "/paste.py"], capture_output=True, timeout=30).stdout
    check("and copying gives exactly that one", pasted and Image.open(io.BytesIO(pasted)).convert("RGB").tobytes() == before.tobytes())
    time.sleep(0.6)
    hands.click(*at(20, 20))
    for _ in range(16):
        hands.key("ctrl", "shift", "z")
    time.sleep(0.4)
    hands.key("ctrl", "s")
    time.sleep(1)
    check("redo brings every mark back, and that is no new file either", len(list(d.PICTURES.iterdir())) == count and
          Image.open(d.newest()).convert("RGB").tobytes() == after.tobytes(), d.newest().name)
    time.sleep(0.4)
    hands.key("esc")
    time.sleep(0.6)

    # ----- select, move, delete, crop
    hands.key("v")
    hands.drag(at(120, 204), at(120, 184))  # the box, by its line
    time.sleep(0.3)
    d.look(d.OUT / "selected.png")
    hands.key("ctrl", "s")
    time.sleep(1)
    moved = Image.open(d.newest()).convert("RGB")
    check("a mark can be moved", moved.tobytes() != after.tobytes() and moved.getpixel((140, 184)) == after.getpixel((140, 204)))
    hands.key("esc")
    time.sleep(0.6)
    hands.key("delete")
    hands.key("c")
    hands.drag(at(100, 150), at(500, 450))
    time.sleep(0.5)
    hands.key("ctrl", "s")
    time.sleep(1)
    cropped = Image.open(d.newest()).convert("RGB")
    check("crop", cropped.size == (400, 300), cropped.size)
    check("and the deleted box is not in it", cropped.getpixel((40, 34)) != after.getpixel((140, 204)))

    # ----- leaving with something unsaved
    hands.key("esc")
    time.sleep(0.6)
    hands.key("a")
    hands.drag(at(320, 300), at(420, 380))
    count = len(list(d.PICTURES.iterdir()))
    hands.key("ctrl", "w")
    time.sleep(0.8)
    d.look(d.OUT / "unsaved.png")
    hands.key("enter")  # Save
    time.sleep(1.2)
    check("closing asks, and Save saves", len(list(d.PICTURES.iterdir())) == count + 1)


HIDDEN = (696, 112, 816, 158)
DRAWN = {"arrow": (330, 20, 480, 130), "line": (36, 60, 240, 84), "box": (18, 200, 600, 278), "ellipse": (672, 400, 854, 492),
         "pen": (180, 530, 330, 566), "highlight": (30, 322, 400, 362), "text": (480, 20, 760, 70), "step 1": (610, 206, 670, 270),
         "step 2": (610, 312, 670, 372), "hide": HIDDEN, "ruler": (30, 670, 880, 730)}


def draw(hands, at):
    """Every kind of mark, on the list of departures."""
    def tool(key):
        hands.key(key)
        time.sleep(0.12)

    def drag(*places, **more):
        hands.drag(*(at(*place) for place in places), **more)
        time.sleep(0.12)
    tool("l"), drag((40, 72), (236, 72))
    tool("b"), drag((22, 204), (596, 274))
    tool("a"), drag((470, 40), (340, 120))
    tool("o"), drag((676, 404), (850, 488))
    tool("p"), drag((184, 560), (220, 538), (250, 560), (290, 538), (326, 556), steps=5)
    tool("h"), drag((36, 342), (392, 342))
    tool("t")
    hands.click(*at(486, 24))
    time.sleep(0.5)
    hands.type("ask about this")
    hands.key("enter")
    time.sleep(0.4)
    tool("n")
    hands.click(*at(640, 239))
    time.sleep(0.15)
    hands.click(*at(640, 342))
    time.sleep(0.15)
    tool("x"), drag((HIDDEN[0], HIDDEN[1]), (HIDDEN[2], HIDDEN[3]))
    tool("u"), drag((36, 700), (870, 700))
    tool("v")
    time.sleep(0.4)


def find(screen, picture, desktop):
    """Where the picture is on the screen, exactly, apart from the place it was taken from."""
    rows = {y: picture.crop((30, y, 330, y + 1)).tobytes() for y in (112, 134, 325)}  # through the times
    first, *others = rows
    for y in range(577, 1900):
        line = screen.crop((0, y, 3440, y + 1)).tobytes()
        start = line.find(rows[first])
        while start >= 0:
            x = start // 3 - 30
            if start % 3 == 0 and (x, y - first) != desktop and all(
                    screen.crop((x + 30, y - first + other, x + 330, y - first + other + 1)).tobytes() == rows[other]
                    for other in others):
                return x, y - first
            start = line.find(rows[first], start + 1)
    return None


def untouched(changed):
    """No change outside of the places where something was drawn (with room for thick lines and labels)."""
    rest = changed.copy()
    for box in DRAWN.values():
        rest.paste((0, 0, 0), (box[0] - 40, box[1] - 40, box[2] + 40, box[3] + 40))
    return rest.getbbox() is None


if __name__ == "__main__":
    with session.Session() as running:
        try:
            main(running)
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
