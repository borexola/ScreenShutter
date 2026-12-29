"""Changing what is drawn, with a real mouse and without ever choosing the Select tool: take, move, resize, recolour and
delete marks, marks on top of each other, the small bar beside them, and hidden places that stay hidden.

    python3 -B tests/nested/session.py tests/nested/changing.py [box] [inside] [pile] [ends] [close_together] [hiding] [menu] [zoomed]
"""
import json
import sys
import time
from pathlib import Path

import home
import marking
import session
from PIL import Image, ImageChops, ImageFilter

RESULTS = home.RESULTS
check = home.check
LEFT, TOP, WIDTH, HEIGHT = 2310, 1117, 970, 740
RED, BLUE, GREEN, YELLOW = (229, 36, 59), (47, 125, 246), (46, 194, 126), (255, 214, 10)
COLOURS = {"yellow": 1, "green": 2, "blue": 3}


class Test:
    def __init__(self, s):
        import driver
        import scene
        self.d = d = driver
        d.install()
        d.open_up()
        d.allow("")
        d.allow(session.APP_ID)
        scene.make(d.OUT / "scene")
        s.start([sys.executable, str(Path(__file__).with_name("show.py")), str(d.OUT / "scene")], "show.log")
        time.sleep(3)
        self.hands = d.Hands()
        config = d.HOME / ".config/screenshutter/settings.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"after": "copy-save"}))
        self.place = None
        self.hidden = False  # something was, so saving asks a question

    def open(self):
        """An editor with a fresh picture."""
        d, since = self.d, time.monotonic()
        d.app("area")
        d.wait_for("overlay", since)
        time.sleep(0.3)
        self.hands.drag((LEFT, TOP), (LEFT + WIDTH - 1, TOP + HEIGHT - 1))
        path = Path(d.wait_for("saved", since)[1].partition(" ")[2])
        d.activate("mark-up")
        d.wait_for("editor", since)
        time.sleep(1.2)
        self.before = Image.open(path).convert("RGB")
        if self.place is None:
            self.place = marking.find(d.look().convert("RGB"), self.before, (LEFT, TOP))
            assert self.place, "the picture is not where it can be found"

    def close(self):
        self.hands.key("ctrl", "s")
        time.sleep(0.8)
        self.hands.key("esc")
        self.hands.key("ctrl", "w")
        time.sleep(0.8)

    def at(self, x, y):
        return self.place[0] + x, self.place[1] + y

    def drag(self, *places, **more):
        self.hands.drag(*(self.at(*place) for place in places), **more)
        time.sleep(0.15)

    def click(self, x, y, name="left", pause=0.15):
        self.hands.click(*self.at(x, y), name)
        time.sleep(pause)

    def key(self, *names):
        self.hands.key(*names)
        time.sleep(0.12)

    def saved(self):
        """What comes out now, without closing."""
        self.hands.key("ctrl", "s")
        time.sleep(0.9)
        if self.hidden:
            self.hands.key("esc")  # the question whether the first picture should go
            time.sleep(0.4)
        # Not simply the newest file: what was saved before and is there again after an undo makes no second one.
        return Image.open(self.d.inside("w = app.get_active_window(); answer = str(w.files[w.history.now])")).convert("RGB")

    def seen(self, name=""):
        image = self.d.look().convert("RGB")
        if name:
            image.save(self.d.OUT / f"{name}.png")
        return image

    def bar(self, image=None):
        """Where the small bar is, as a box in the picture; None when there is none."""
        image = image or self.seen()
        x, y = self.place
        area = image.crop((x - 60, y - 20, x + WIDTH + 60, y + HEIGHT + 20))
        parts = [Image.eval(part, lambda v: 255 if v < 3 else 0)
                 for part in ImageChops.difference(area, Image.new("RGB", area.size, (23, 18, 43))).split()]
        solid = ImageChops.darker(ImageChops.darker(*parts[:2]), parts[2]).filter(ImageFilter.MinFilter(5)).getbbox()
        return solid and (solid[0] - 60, solid[1] - 20, solid[2] - 60, solid[3] - 20)

    def press(self, name):
        """A button in the small bar."""
        left, top, right, bottom = self.bar()
        buttons = [n for n in ("edit", "duplicate", "front", "back", "delete") if n != "edit" or right - left > 175]
        step = (right - left) / len(buttons)
        self.click(left + step * (buttons.index(name) + 0.5), (top + bottom) / 2, pause=0.3)

    def colour(self, name):
        """One of the round buttons at the bottom of the window."""
        if not hasattr(self, "round"):
            image = self.seen()
            x, y = self.place
            for row in range(y + HEIGHT, min(y + HEIGHT + 160, image.height)):
                line = [c for c in range(x - 200, x + 400) if image.getpixel((c, row)) == BLUE]
                if len(line) >= 14:
                    self.round = (line[0] + line[-1]) / 2, row + 6
                    break
        across, down = self.round
        self.hands.click(across + (COLOURS[name] - COLOURS["blue"]) * 35, down)
        time.sleep(0.25)

    @staticmethod
    def has(image, x, y, colour):
        return max(abs(a - b) for a, b in zip(image.getpixel((x, y)), colour)) < 12

    def drawn(self, image):
        return ImageChops.difference(self.before, image).getbbox()

    # ----- the tests

    def box(self):
        """Draw a box; then, without touching the tools, move it, resize it, recolour it and delete it."""
        self.open()
        self.key("b")
        self.drag((200, 200), (400, 300))
        self.hands.move(*self.at(600, 600))
        early = self.bar()
        time.sleep(1)
        shown = self.seen("changing-drawn")
        bar = self.bar(shown)
        check("a drawn box stays selected; its small bar comes after a moment and is beside it", early is None and bar is not None
              and (bar[3] <= 196 or bar[1] >= 304), (early, bar))
        first = self.saved()
        check("bar and handles are not in the picture", self.drawn(first) and all(
            abs(a - b) <= 5 for a, b in zip(self.drawn(first), (197, 197, 403, 303))), self.drawn(first))
        self.drag((240, 200), (290, 260), release=False)  # its upper line, away from the handles, still with the box tool
        dragging = self.bar()
        self.hands.button("left", False)
        time.sleep(0.2)
        moved = self.saved()
        check("pulled at its line it moves, and no second box is drawn", self.has(moved, 350, 260, RED)
              and not self.has(moved, 300, 200, RED) and self.drawn(moved)[:2] >= (245, 255), self.drawn(moved))
        check("the bar is away meanwhile", dragging is None and self.bar() is not None)
        self.drag((450, 360), (500, 400))  # its corner
        larger = self.saved()
        check("pulled at a corner it gets larger", self.has(larger, 500, 330, RED) and self.has(larger, 250, 330, RED), self.drawn(larger))
        self.colour("blue")
        blue = self.saved()
        check("a colour changes it", self.has(blue, 500, 330, BLUE) and self.drawn(blue) == self.drawn(larger))
        self.key("right"), self.key("shift", "down")
        nudged = self.saved()
        check("arrow keys move it by 1, with Shift by 10", self.has(nudged, 501, 340, BLUE) and self.drawn(nudged) == tuple(
            a + b for a, b in zip(self.drawn(blue), (1, 10, 1, 10))), self.drawn(nudged))
        self.drag((600, 500), (700, 600))
        two = self.saved()
        check("a press on an empty place draws the next one, in the colour that is shown", self.has(two, 650, 500, BLUE)
              and self.has(two, 501, 340, BLUE))
        self.key("ctrl", "z")
        for wanted, name in ((blue, "arrow keys"), (larger, "colour"), (moved, "size"), (first, "move"), (self.before, "drawing")):
            self.key("ctrl", "z")
            if name == "arrow keys" and self.saved().tobytes() != wanted.tobytes():
                self.key("ctrl", "z")
            if self.saved().tobytes() != wanted.tobytes():
                check(f"undo of {name} is one step", False)
                break
        else:
            check("undo: each of these was one step", True)
        for _ in range(4):
            self.key("ctrl", "shift", "z")
        self.click(500, 300)
        self.key("delete")
        check("clicked and Delete: gone", self.saved().tobytes() == self.before.tobytes())
        self.close()

    def inside(self):
        """New marks inside a big box, right after drawing it."""
        self.open()
        self.key("b")
        self.drag((100, 100), (800, 600))
        self.drag((300, 300), (400, 380))
        both = self.saved()
        check("a box inside a big box that was just drawn", self.has(both, 350, 300, RED) and self.has(both, 450, 100, RED)
              and self.has(both, 100, 300, RED))
        self.key("a")
        self.drag((500, 500), (600, 420))
        arrow = self.saved()
        check("an arrow inside it", self.has(arrow, 550, 460, RED) and self.has(arrow, 100, 300, RED))
        self.hands.hold("ctrl", True)
        self.drag((450, 100), (450, 200))  # starts on the line of the big box
        self.hands.hold("ctrl", False)
        on_top = self.saved()
        check("with Ctrl it draws also where something is", self.has(on_top, 450, 150, RED) and self.has(on_top, 700, 100, RED))
        self.close()

    def pile(self):
        """Three marks on top of each other."""
        self.open()
        for number, colour in enumerate(("yellow", "green", "blue")):
            self.key("x" if number == 0 else "b")  # so that each tool starts without a selection
            self.key("b")
            self.colour(colour)
            self.hands.hold("ctrl", True)  # they share a corner, so drawing starts on the one before
            self.drag((300, 300), (500 + 60 * number, 400 + 60 * number))
            self.hands.hold("ctrl", False)
        three = self.saved()
        check("three boxes that share a corner", self.has(three, 500, 350, YELLOW) and self.has(three, 560, 350, GREEN)
              and self.has(three, 620, 350, BLUE) and self.has(three, 400, 300, BLUE))
        self.key("esc")
        taken = []
        for _ in range(4):  # the same place on the shared edge; each time the handle far right shows which one it is
            self.click(350, 300, pause=0.5)
            image = self.seen()
            x, y = self.place
            taken.append([n for n, right in (("yellow", 500), ("green", 560), ("blue", 620))
                          if self.has(image, round(x + right), round(y + (300 + 400 + (right - 500)) / 2), (124, 92, 255))])
        check("clicking there again and again goes down and around", taken == [["blue"], ["green"], ["yellow"], ["blue"]], taken)
        self.click(350, 300)
        self.drag((350, 300), (350, 340))  # green is selected, blue lies on top of it
        moved = self.saved()
        check("dragging moves the selected one, also under another", self.has(moved, 560, 380, GREEN) and self.has(moved, 400, 340, GREEN)
              and self.has(moved, 400, 300, BLUE) and self.has(moved, 500, 330, YELLOW))
        self.key("delete")
        left = self.saved()
        check("the one in the middle deleted: the others stay where they are", self.has(left, 500, 350, YELLOW)
              and self.has(left, 620, 350, BLUE) and not self.has(left, 560, 380, GREEN))
        self.key("ctrl", "z")
        check("and undo puts it back between them", self.saved().tobytes() == moved.tobytes())
        self.key("ctrl", "z")
        self.key("esc")
        self.key("tab")  # the lowest: yellow
        time.sleep(0.3)
        self.press("front")
        front = self.saved()
        check("Tab goes to the first; its bar brings it to the front", self.has(front, 400, 300, YELLOW) and self.has(front, 560, 350, GREEN))
        self.press("back")
        check("and to the back again", self.saved().tobytes() == three.tobytes())
        self.key("ctrl", "z")
        check("order is a step that can be undone", self.saved().tobytes() == front.tobytes())
        self.key("ctrl", "z")
        self.key("shift", "tab"), self.key("shift", "tab")  # the last one, then green
        time.sleep(0.3)
        self.press("duplicate")
        twice = self.saved()
        check("Shift+Tab goes backwards; Duplicate makes a second one beside it", self.has(twice, 576, 380, GREEN)
              and self.has(twice, 560, 420, GREEN), self.drawn(twice))
        self.press("delete")
        check("Delete in the bar", self.saved().tobytes() == three.tobytes())
        self.close()

    def ends(self):
        """Arrow ends, text, steps, and Shift."""
        self.open()
        self.key("a")
        self.drag((200, 200), (400, 300))
        self.drag((400, 300), (400, 420))
        one = self.saved()
        self.drag((200, 200), (300, 600))
        two = self.saved()
        check("each end of an arrow on its own", self.has(one, 300, 310, RED) and self.drawn(two)[3] > 590 and self.has(two, 350, 510, RED))
        self.hands.hold("shift", True)
        self.drag((400, 420), (520, 590))
        self.hands.hold("shift", False)
        level = self.saved()
        check("Shift: straight", self.has(level, 400, 600, RED), self.drawn(level))
        self.key("ctrl", "z"), self.key("ctrl", "z"), self.key("ctrl", "z"), self.key("ctrl", "z")
        self.key("b")
        self.drag((200, 200), (300, 250))
        self.hands.hold("shift", True)
        self.drag((300, 250), (500, 260))
        self.hands.hold("shift", False)
        shaped = self.saved()
        check("Shift: the shape stays", self.has(shaped, 500, 300, RED) and self.has(shaped, 400, 350, RED), self.drawn(shaped))
        self.key("ctrl", "z"), self.key("ctrl", "z")
        self.key("t")
        self.click(200, 400, pause=0.6)
        self.hands.type("hello")
        self.key("enter")
        time.sleep(1.2)
        small = self.saved()
        box = self.drawn(small)
        self.seen("changing-text")
        self.press("edit")
        time.sleep(0.5)
        self.hands.type(" you")
        self.key("enter")
        time.sleep(0.4)
        longer = self.saved()
        check("a text can be written on with Edit in its bar", self.drawn(longer)[2] > box[2] + 20, (box, self.drawn(longer)))
        self.hands.click(*self.at(205, 415)), self.hands.click(*self.at(205, 415))
        time.sleep(0.6)
        self.hands.type("too")
        self.key("enter")
        time.sleep(0.4)
        check("and with a double click", self.drawn(self.saved())[2] > self.drawn(longer)[2] + 2, self.drawn(self.saved()))
        self.close()

    def close_together(self):
        """Steps side by side, and pen strokes that cross and touch."""
        self.open()
        self.key("n")
        for number in range(4):
            self.hands.click(*self.at(200 + 56 * number, 300))
            time.sleep(0.12)
        time.sleep(1.2)
        for number in range(4):  # slowly, with the small bar there
            self.click(200 + 56 * number, 360, pause=1.1)
        steps = self.saved()
        self.seen("changing-steps")
        check("eight numbers close together", all(self.has(steps, 200 + 56 * n + dx, y, RED) for n in range(4) for y in (300, 360)
                                                  for dx in (-18, 18)), self.drawn(steps))
        self.key("p")
        self.drag((600, 300), (600, 400), steps=5)  # an "E", then an "x"
        for y in (300, 350, 398):
            self.drag((600, y), (650, y), steps=4)
        self.drag((700, 300), (760, 400), steps=5)
        self.drag((760, 300), (700, 400), steps=5)
        written = self.saved()
        check("letters written with the pen", all(self.has(written, x, y, RED) for x, y in (
            (600, 325), (630, 300), (630, 350), (630, 398), (715, 325), (745, 325))), self.drawn(written))
        time.sleep(1.2)
        self.drag((745, 325), (845, 325))
        taken = self.saved()
        check("a moment later a stroke can be taken and moved", self.has(taken, 845, 325, RED) and not self.has(taken, 745, 325, RED))
        self.close()

    def hiding(self):
        """Hidden places that are moved, resized, reordered, and saved in the middle of a drag."""
        self.open()
        first = (100, 200, 220, 250)
        self.key("x")
        self.drag((100, 200), (220, 250))
        self.hidden = True

        def gone(image, box):
            """No line of the picture is left in the box, and beside it everything is as before."""
            inside, was = image.crop(box), self.before.crop(box)
            few = len(set(inside.get_flattened_data())) < 60
            same = sum(a == b for a, b in zip(inside.get_flattened_data(), was.get_flattened_data())) / (inside.width * inside.height)
            around = ImageChops.difference(self.before, image)
            around.paste((0, 0, 0), (box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1))
            return few and same < 0.05 and around.getbbox() is None
        check("hidden", gone(self.saved(), first))
        self.drag((150, 225), (200, 335))
        moved = (150, 310, 270, 360)
        check("moved: the new place is gone, the old one is back", gone(self.saved(), moved))
        self.drag((270, 360), (420, 420))
        check("made larger", gone(self.saved(), (150, 310, 420, 420)))
        self.key("b")
        self.drag((180, 290), (300, 400))
        self.key("esc")
        self.click(400, 330)
        time.sleep(0.3)
        self.press("front")
        on_top = self.saved()
        check("in front of a box", len(set(on_top.crop((150, 310, 420, 420)).get_flattened_data())) < 60 and self.has(on_top, 240, 290, RED))
        self.press("back")
        behind = self.saved()
        plain = [behind.getpixel((x, y)) == self.before.getpixel((x, y)) for x in range(152, 418) for y in range(312, 418)]
        check("behind it: still nothing of the picture to be seen", self.has(behind, 180, 350, RED) and sum(plain) / len(plain) < 0.05,
              f"{sum(plain) / len(plain):.4f}")
        # Saved while the hidden place is being pulled away: the file has it where the window shows it, as if the mouse had
        # been let go there. It must never be missing from the file.
        def hides(image, box):
            return len(set(image.crop(box).get_flattened_data())) < 60 and image.crop(box).tobytes() != self.before.crop(box).tobytes()
        self.drag((380, 380), (700, 560), release=False)
        middle = self.saved()
        self.hands.button("left", False)
        time.sleep(0.3)
        after = self.saved()
        check("saved in the middle of a drag: hidden where it is shown, and letting go changes nothing",
              hides(middle, (474, 494, 736, 596)) and middle.tobytes() == after.tobytes())
        self.key("ctrl", "z")
        check("and that was one step", self.saved().tobytes() == behind.tobytes())
        self.key("x")
        self.drag((500, 100), (700, 180), release=False)
        self.key("a")  # another tool in the middle of drawing it
        after_key = self.saved()
        self.hands.button("left", False)
        time.sleep(0.3)
        check("a new hidden place, another tool in the middle of it, saved: it is hidden", hides(after_key, (504, 104, 696, 176))
              and hides(after_key, (310, 314, 416, 416)))
        self.close()
        self.hidden = False

    def menu(self):
        """Right click."""
        self.open()
        self.key("l")
        self.drag((200, 200), (500, 200))
        one = self.saved()
        self.click(350, 200, "right", 0.7)
        self.seen("changing-menu")
        self.click(400, 216, pause=0.7)  # Duplicate, the first one
        two = self.saved()
        check("right click on a mark, Duplicate", self.drawn(two)[3] > self.drawn(one)[3] + 10, self.drawn(two))
        self.click(600, 500, "right", 0.5)
        self.key("ctrl", "z")
        check("a right click on an empty place does nothing", self.saved().tobytes() == one.tobytes())
        self.click(350, 200, "right", 0.7)
        self.click(400, 330, pause=0.7)  # Delete, the last one
        check("and Delete", self.drawn(self.saved()) is None)
        self.key("t")
        self.click(200, 300, pause=0.5)
        self.hands.type("one")
        self.key("enter")
        time.sleep(0.4)
        short = self.drawn(self.saved())
        self.key("v")
        self.click(210, 312, "right", 0.7)
        self.click(260, 328, pause=0.7)  # Change the text
        self.key("end")
        self.hands.type(" and more")
        self.key("enter")
        time.sleep(0.4)
        long = self.drawn(self.saved())
        check("and Change the text", (short[0], short[3]) == (long[0], long[3]) and long[2] > short[2] + 40, (short, long))
        self.close()

    def zoomed(self):
        """Handles of a tiny mark, small and large on the screen, and the bar at the edge of the window."""
        self.open()
        self.key("b")
        self.drag((2, 2), (WIDTH - 3, HEIGHT - 3))
        self.hands.move(*self.at(300, 500))
        time.sleep(1.2)
        whole = self.bar()
        check("a box around everything: the bar is still in the window", whole and whole[1] > -20 and whole[3] < HEIGHT, whole)
        self.key("ctrl", "z")
        self.drag((480, 365), (490, 375))
        self.hands.move(*self.at(485, 372))
        for _ in range(4):
            self.key("=")
        time.sleep(0.6)
        self.seen("changing-large")
        self.key("0")
        time.sleep(0.4)
        self.drag((498, 383), (548, 423))  # its corner is pushed out so that it can be grabbed
        grown = self.saved()
        box = self.drawn(grown)
        check("a box of 10 pixels can be pulled at its corner", box and 535 < box[2] < 548 and 410 < box[3] < 425, box)
        self.close()


if __name__ == "__main__":
    with session.Session() as running:
        try:
            test = Test(running)
            for name in sys.argv[1:] or ("box", "inside", "pile", "ends", "close_together", "hiding", "menu", "zoomed"):
                getattr(test, name)()
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
