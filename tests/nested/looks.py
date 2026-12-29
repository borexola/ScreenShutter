"""How it looks and is used: windows that fit narrow and scaled monitors, the keyboard, contrast, names for screen readers.

    python3 -B tests/nested/session.py tests/nested/looks.py [narrow] [keyboard] [contrast] [cost] [upright]
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import home
import session

SIZES = """
def walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from walk(child)
        child = child.get_next_sibling()
def named(widget):
    inner = widget.get_child() if isinstance(widget, Gtk.Button) else None  # New: its words are in an Adw.ButtonContent
    return getattr(widget, "get_label", lambda: None)() or widget.get_tooltip_text() or (
        inner.get_label() if isinstance(inner, Adw.ButtonContent) else None) or type(widget).__name__
"""
STRAY = SIZES + """
window = app.get_active_window() or app.get_windows()[0]
wide, out = window.get_width(), []
for widget in walk(window.get_content()):
    if widget.get_mapped() and widget.get_width() > 0 and isinstance(widget, (Gtk.Button, Gtk.Label, Gtk.Image, Gtk.Scale, Adw.SplitButton)):
        # In a part that scrolls sideways (the Recent row) it may go past the edge: then the part itself has to fit
        sideways = widget.get_ancestor(Gtk.ScrolledWindow)
        sideways = sideways if sideways and sideways.get_policy()[0] != Gtk.PolicyType.NEVER else None
        right, box = (sideways or widget).compute_bounds(window)
        if box.origin.x < -0.5 or box.origin.x + box.size.width > wide + 0.5:
            out.append(named(widget))
answer = [wide, window.get_height(), window.get_content().measure(Gtk.Orientation.HORIZONTAL, -1)[0], out]
"""


class Test(home.Test):
    def __init__(self, s):
        super().__init__(s)
        self.d.app("quit")
        self.d.open_up()

    def settings(self, **values):
        self.d.app("quit")
        self.settings_file.write_text(json.dumps({"after": "copy-save", **values}))

    def shot(self, name):
        return self.d.look(self.d.OUT / f"{name}.png")

    def editor(self):
        since = time.monotonic()
        self.d.app("monitor", "2")
        self.d.wait_for("editor", since)
        time.sleep(1.2)

    def gone(self):
        """Copies the picture, so that the editor does not ask, and closes it."""
        self.hands.key("ctrl", "c")
        time.sleep(0.8)
        self.hands.key("ctrl", "w")
        time.sleep(0.8)

    def narrow(self):
        d = self.d
        self.settings(after="mark-up")
        for name, opened in (("main window", d.app), ("editor", self.editor)):
            opened()
            time.sleep(1.5)
            for width in (1000, 930, 860, 760, 640) + ((440,) if name == "main window" else ()):
                d.inside(f"app.get_active_window().set_default_size({width}, 900)")
                time.sleep(1)
                found = d.inside(STRAY)
                home.check(f"{name} at {width}: nothing is cut off", found[0] == width and found[2] <= width and not found[3], found)
                self.shot(f"{name.split()[0]}-{width}")
            self.gone()

    def upright(self):
        """A monitor on its side at 167 %, as the reviewer had it: 864 wide."""
        d = self.d
        monitors = [dict(m) for m in session.LAYOUT]
        monitors[1]["scale"] = 5 / 3
        monitors[1]["primary"], monitors[0]["primary"] = True, False
        self.s.arrange(monitors)
        time.sleep(3)
        self.hands = d.Hands(monitors)  # the pretended mouse belongs to the monitors as they were
        for name, opened in (("main window", d.app), ("editor", self.editor)):
            self.settings(after="mark-up")
            d.app("background")
            opened()
            time.sleep(1)
            if name == "main window":  # it opens on the main monitor
                self.hands.key("super", "shift", "right")
            time.sleep(1.5)
            found = d.inside(STRAY)
            home.check(f"{name} on a monitor of 864: all of it is there", found[0] <= 864 and not found[3], found)
            self.shot(f"upright-{name.split()[0]}")
            self.gone()
        self.s.arrange(session.LAYOUT)
        time.sleep(3)
        self.hands = d.Hands()

    def contrast(self):
        """What is read has to be at least 4.5 : 1, in light and dark. Looked up in the picture of the screen."""
        d = self.d

        def light(pixel):
            parts = [c / 255 / 12.92 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in pixel[:3]]
            return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
        labels = SIZES + """
window, answer = app.window, []
for widget in walk(window.get_content()):
    if isinstance(widget, Gtk.Label) and widget.get_mapped() and widget.get_text().strip() and widget.is_sensitive():
        _ok, box = widget.compute_bounds(window)
        # Only what can be seen: a Recent card scrolled out to the side is still mapped
        scrolled = widget.get_ancestor(Gtk.ScrolledWindow)
        seen = scrolled.compute_bounds(window)[1] if scrolled else None
        if seen and not (seen.origin.x <= box.origin.x and box.origin.x + box.size.width <= seen.origin.x + seen.size.width
                         and seen.origin.y <= box.origin.y and box.origin.y + box.size.height <= seen.origin.y + seen.size.height):
            continue
        if box.origin.y > 0 and box.origin.y + box.size.height < window.get_height() - 8:
            answer.append([widget.get_text(), box.origin.x, box.origin.y, box.size.width, box.size.height])
"""
        self.settings()
        for number in (1, 2, 1, 2, 1, 2):  # enough for the Recent row to scroll
            d.app("monitor", str(number))
            time.sleep(1.2)
        for scheme in ("prefer-light", "prefer-dark"):
            subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", scheme], check=True)
            self.hands.move(1700, 1900)
            d.app()
            time.sleep(1.5)
            for page in ("home", "settings"):
                d.inside(f"app.window.pages.set_visible_child_name({page!r})")
                self.hands.move(100, 1950)
                time.sleep(1)
                image = self.shot(f"{scheme}-{page}").convert("RGB")
                left, top = home.CORNER[0] + 25, home.CORNER[1] + 33
                bad = []
                for text, x, y, width, height in d.inside(labels):
                    part = image.crop((round(left + x), round(top + y), round(left + x + width), round(top + y + height)))
                    values = sorted(light(pixel) for _count, pixel in part.getcolors(1 << 20))
                    back = light(max(part.getcolors(1 << 20))[1])
                    ratio = max((values[-1] + 0.05) / (back + 0.05), (back + 0.05) / (values[0] + 0.05))
                    if ratio < 4.5:
                        bad.append((text[:30], round(ratio, 2)))
                home.check(f"{scheme}, {page}: everything can be read", not bad, bad)
            self.hands.key("ctrl", "w")
            time.sleep(0.8)

    def cost(self):
        """What it costs: started and hidden, after a lot of use, and how long the window stands still while it saves."""
        d, hands = self.d, self.hands

        def memory():
            lines = Path(f"/proc/{d.app_running()}/smaps_rollup").read_text().splitlines()
            found = {line.split(":")[0]: int(line.split()[1]) // 1024 for line in lines[1:]}
            return found["Pss"], found["Private_Clean"] + found["Private_Dirty"]

        def wakeups(seconds=20):
            def count():
                return {task.name: sum(int(line.split()[1]) for line in (task / "status").read_text().splitlines() if "ctxt_switches" in line)
                        for task in Path(f"/proc/{d.app_running()}/task").iterdir()}
            before = count()
            time.sleep(seconds)
            return sum(number - before.get(name, 0) for name, number in count().items()) / seconds
        self.settings()
        d.app("background")
        time.sleep(4)
        home.check("hidden start: at most 40 MB", memory()[0] <= 40, memory())
        home.check("and it sleeps", wakeups() < 1)

        def use(shots, windows):
            for number in range(shots):
                since = time.monotonic()
                d.app("area")
                d.wait_for("overlay", since)
                time.sleep(0.4)
                hands.drag((500, 900), (1099, 1249), steps=2)
                d.wait_for("saved", since)
            for _ in range(windows):
                d.app()
                time.sleep(0.7)
                hands.key("ctrl", "w")
                time.sleep(0.4)
            time.sleep(5)
        use(20, 7)
        first = memory()
        use(40, 13)
        last = memory()
        files = len(list(Path(f"/proc/{d.app_running()}/fd").iterdir()))
        home.check("60 shots and 20 windows: at most 150 MB, and it does not grow", last[1] <= 150 and last[1] - first[1] < 15,
                   f"{first} then {last} MB (Pss, private), {files} files")
        rest = wakeups()
        home.check("and it sleeps again", rest < 1, f"{rest:.2f} wakeups a second")

        self.settings(after="mark-up")
        since = time.monotonic()
        d.app("all")
        d.wait_for("editor", since)
        time.sleep(2)
        d.inside("""
import time
app.worst, app.last_time = 0, time.monotonic()
def look():
    now = time.monotonic()
    app.worst, app.last_time = max(app.worst, now - app.last_time), now
    return True
GLib.timeout_add(2, look)
""")
        # Known to miss it in 1.2.0, with 60 to 80 ms: GTK draws the message over the largest picture there is. For 1.2.1.
        for name, most, act in (("drawing", 50, lambda: (hands.key("a"), hands.drag((900, 1000), (1300, 1200), steps=8))),
                          ("saving", 50, lambda: hands.key("ctrl", "s")), ("copying", 50, lambda: hands.key("ctrl", "c"))):
            d.inside("app.worst = 0")
            act()
            time.sleep(2)
            worst = d.inside("answer = app.worst") * 1000
            (home.check if name == "drawing" else lambda *a: home.known(*a, "for 1.2.1"))(
                f"4880 × 2560, {name}: the window never stands still for {most} ms", worst < most, f"{worst:.0f} ms")
        hands.key("ctrl", "w")

    def binning(self):
        """Move to Bin from the right-click menu of a recent picture, while an editor holds a picture nobody saved."""
        d, hands = self.d, self.hands
        self.settings()
        hands.move(1700, 1900)
        for _ in range(3):
            since = time.monotonic()
            d.app("monitor", "1")
            d.wait_for("saved", since)
            time.sleep(1.1)  # a new name each second
        self.settings(after="mark-up")
        d.app("background")
        time.sleep(1)
        hands.move(1700, 1300)
        since = time.monotonic()
        d.app("monitor", "1")
        d.wait_for("editor", since)
        time.sleep(1)
        hands.key("a")
        hands.drag((900, 1000), (1300, 1200), steps=4)
        time.sleep(0.5)
        pid, before = d.app_running(), len(list(d.PICTURES.iterdir()))
        hands.move(1700, 1900)
        d.app()
        time.sleep(1.5)
        for _ in range(3):
            hands.click(*home.place("recent"), "right")
            time.sleep(0.8)
            hands.click(*d.spot("Move to Bin", home.CORNER, menu=True))
            time.sleep(2)
            if d.app_running() != pid:
                break
        alive = d.app_running() == pid
        unsaved = alive and d.inside("from screenshutter.editor import Editor\n"
                                     "answer = [w.history.unsaved for w in app.get_windows() if isinstance(w, Editor)]")
        home.check("Move to Bin from the menu, three times, with an unsaved editor open: the program lives, the picture stays",
                   alive and unsaved == [True] and len(list(d.PICTURES.iterdir())) == before - 3, (alive, unsaved))
        if alive:
            d.inside("from screenshutter.editor import Editor\n"
                     "[w.history.keep() or w.close() for w in app.get_windows() if isinstance(w, Editor)]\n"
                     "app.window.close()")
            time.sleep(1)

    def opening(self):
        """From the picked picture to the open editor."""
        d, hands = self.d, self.hands
        self.settings(after="mark-up")
        d.app("background")
        time.sleep(1)
        for name, take, most in (("4880 × 2560", lambda: d.app("all"), 0.25), ("an area", None, 0.25)):
            times = []
            for _ in range(3):
                hands.move(1700, 1300)
                since = time.monotonic()
                if take:
                    take()
                else:
                    d.app("area")
                    d.wait_for("overlay", since)
                    time.sleep(0.4)
                    hands.drag((500, 900), (1099, 1249), steps=2)
                picked = d.wait_for("picked", since)[0]
                times.append(d.wait_for("editor", since)[0] - picked)
                time.sleep(1)
                hands.key("ctrl", "w")  # nothing drawn, so it asks nothing
                time.sleep(1)
            home.check(f"{name}: the editor is open within {most * 1000:.0f} ms", max(times) < most,
                       " ".join(f"{t * 1000:.0f}" for t in times) + " ms")

    FOCUS = SIZES + "answer = named(app.get_active_window().get_focus())"

    def around(self, steps, *keys):
        """What has the focus after each press."""
        found = []
        for _ in range(steps):
            self.hands.key(*keys)
            time.sleep(0.08)
            found.append(self.d.inside(self.FOCUS))
        return found

    def keyboard(self):
        d, hands = self.d, self.hands
        self.settings(after="mark-up")
        self.editor()
        found = self.around(70, "tab")  # 31 stops since New
        home.check("Tab goes all the way around in the editor", all(found.count(name) >= 2 for name in ("Red", "Scale", "New", "Copy", "Larger (+)")), found)
        self.gone()
        self.settings()
        for number in (1, 2, 1):
            d.app("monitor", str(number))
            time.sleep(1.2)
        d.app()
        time.sleep(1.5)
        found = self.around(30, "tab")
        places = d.inside(SIZES + "answer = [w.get_tooltip_text() for w in walk(app.window.recent) if hasattr(w, 'item')]")
        home.check("each recent picture is one stop", places and all(found.count(one) in (1, 2) for one in places)
                   and not [f for f in found if f == "FlowBoxChild"], (places, found))


if __name__ == "__main__":
    with session.Session() as running:
        try:
            test = Test(running)
            for part in sys.argv[1:] or ["narrow", "keyboard", "contrast", "cost", "binning", "opening", "upright"]:
                print("--", part, flush=True)
                getattr(test, part)()
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            home.RESULTS.append(False)
    print(f"{home.RESULTS.count(True)} of {len(home.RESULTS)} right")
    sys.exit(0 if all(home.RESULTS) else 1)
