"""A new screenshot from the Mark up window, and install.sh starting a running copy again.

    python3 -B tests/nested/session.py tests/nested/newshot.py
Pictures go to out/new-*.png."""
import json
import subprocess
import sys
import time
from pathlib import Path

import session
from marking import find
from PIL import Image, ImageChops

RESULTS = []
TESTS = str(Path(__file__).resolve().parent)

SHOT = """
paintable = Gtk.WidgetPaintable.new(WINDOW)
width, height = WINDOW.get_width(), WINDOW.get_height()
snap = Gtk.Snapshot()
paintable.snapshot(snap, width, height)
WINDOW.get_renderer().render_texture(snap.to_node(), None).save_to_png(FILE)
"""
EDITORS = "from screenshutter.editor import Editor\neditors = [w for w in app.get_windows() if isinstance(w, Editor)]\n"


def check(name, right, detail=""):
    RESULTS.append(bool(right))
    print(f"{'ok  ' if right else 'FAIL'} {name}{'   ' + str(detail) if detail != '' else ''}", flush=True)


def main(s):
    import driver as d
    import scene
    d.install()
    d.allow("")
    d.allow(session.APP_ID)
    d.open_up()
    scene.make(d.OUT / "scene")
    s.start([sys.executable, TESTS + "/show.py", str(d.OUT / "scene")], "show.log")
    time.sleep(3)
    hands = d.Hands()
    out = d.OUT
    desktop = d.look(out / "new-desktop.png").convert("RGB")  # nothing of ours on it
    left, top, width, height = 2310, 1117, 970, 740

    def state():
        return d.inside(EDITORS + "answer = [[e.get_visible(), len(e.history.now.marks), e.new_button.get_sensitive(), "
                        "e.new_button.get_tooltip_text()] for e in editors]")

    def asked(since):
        return [e for w, e in d.events() if w >= since and e.startswith("asked")]

    # ----- a Mark up window with a mark on it
    since = time.monotonic()
    d.app("area")
    d.wait_for("overlay", since)
    time.sleep(0.3)
    hands.drag((left, top), (left + width - 1, top + height - 1))
    first = Path(d.wait_for("saved", since)[1].partition(" ")[2])
    first_picture = Image.open(first).convert("RGB")

    def spot(label):
        """A button of the first Mark up window on the screen: through where its picture is shown."""
        place = find(d.look().convert("RGB"), first_picture, (left, top))
        if place is None:
            raise LookupError("the first Mark up window is not on the screen")
        return d.spot(label, place)
    d.activate("mark-up")
    d.wait_for("editor", since)
    time.sleep(1.2)
    new_at = spot("New screenshot (Ctrl+N)")
    hands.key("b")
    hands.drag((new_at[0] + 650, new_at[1] + 300), (new_at[0] + 850, new_at[1] + 460))
    time.sleep(0.5)
    check("a Mark up window with one mark, and New in its header", state() == [[True, 1, True, "New screenshot (Ctrl+N)"]], state())

    for scheme, name in (("FORCE_LIGHT", "light"), ("FORCE_DARK", "dark")):
        d.inside(f"Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.{scheme})")
        time.sleep(0.8)
        d.inside(EDITORS + SHOT.replace("WINDOW", "editors[0]").replace("FILE", repr(str(out / f"new-header-{name}.png"))))
    d.inside(EDITORS + "editors[0].set_default_size(600, 500)")  # as narrow as it goes
    time.sleep(1)
    d.inside(EDITORS + SHOT.replace("WINDOW", "editors[0]").replace("FILE", repr(str(out / "new-header-narrow.png"))))
    narrow = d.inside(EDITORS + "answer = [editors[0].get_width(), editors[0].new_button.get_mapped()]")
    check("at its narrowest the header still has New", narrow[1] and narrow[0] <= 620, narrow)
    d.inside(EDITORS + "editors[0].set_default_size(1060, 958)")
    time.sleep(1)
    d.inside("Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.DEFAULT)")
    time.sleep(0.8)
    hands.click(*spot("A monitor, or everything"))
    time.sleep(0.8)
    d.look().crop((new_at[0] - 120, new_at[1] - 40, new_at[0] + 420, new_at[1] + 220)).save(out / "new-dropdown.png")
    entries = d.inside("answer = []\nfor w in app.get_windows():\n    stack = [w]\n    while stack:\n        x = stack.pop()\n"
                       "        if isinstance(x, Gtk.PopoverMenu) and x.get_visible(): answer.append(True)\n"
                       "        c = x.get_first_child()\n        while c is not None: stack.append(c); c = c.get_next_sibling()")
    check("the arrow beside it opens a menu", entries == [True], entries)

    # ----- Everything, from the menu: no window of ours is in the picture
    since = time.monotonic()
    hands.click(*spot("Everything"))  # straight away: no frozen screen for everything
    taken = Path(d.wait_for("saved", since, 20)[1].partition(" ")[2])
    time.sleep(1.5)
    picture = Image.open(taken).convert("RGB")
    difference = ImageChops.difference(picture, desktop).crop((0, 80, picture.width, picture.height))  # below the top bar's clock
    changed = sum(1 for value in difference.convert("L").point(lambda v: 255 if v > 24 else 0).get_flattened_data() if value)
    check("the new picture shows the desktop without it", picture.size == desktop.size and changed < 2000, changed)
    check("it was saved as the setting says, and the Mark up window is back with its mark", taken != first and state()[0][:2] == [True, 1],
          state())
    small = picture.copy()
    small.thumbnail((1600, 1600))
    small.save(out / "new-shot-everything.png")

    # ----- Area by a plain click, then Esc
    since = time.monotonic()
    spot_now = spot("New screenshot (Ctrl+N)")
    hands.click(*spot_now)
    hands.click(*spot_now)  # a quick second click
    d.wait_for("overlay", since)
    time.sleep(0.6)
    away = state()
    hands.key("esc")
    time.sleep(1.2)
    check("a click is Area; while the screen is frozen the window is away; two quick clicks start one; Esc brings it back",
          asked(since) == ["asked area"] and away[0][0] is False and state()[0][:2] == [True, 1], (asked(since), away, state()))

    # ----- Ctrl+N, with the setting Mark up: a new window for the new picture, the first one stays
    d.inside("from screenshutter import settings as options\napp.settings.after = options.MARK_UP")
    d.inside(EDITORS + "editors[0].present()")
    time.sleep(0.8)
    since = time.monotonic()
    hands.key("ctrl", "n")
    d.wait_for("overlay", since)
    time.sleep(0.3)
    hands.drag((left, top), (left + 400, top + 300))
    d.wait_for("editor", since)
    time.sleep(1.2)
    now = state()
    check("Ctrl+N, then Mark up: its own new window, and the first one keeps its mark", len(now) == 2
          and sorted(e[1] for e in now) == [0, 1] and all(e[0] for e in now), now)
    d.inside(EDITORS + "for e in editors:\n    if not e.history.now.marks:\n        e.handled = True\n        e.destroy()")
    d.inside("app.settings.after = 'copy-save'")

    # ----- the timer of the home page
    d.inside("app.settings.delay = 3")
    since = time.monotonic()
    d.inside(EDITORS + "editors[0].new_shot('area')")
    time.sleep(1.5)
    waiting = state()
    overlay_at = d.wait_for("overlay", since, 10)[0]
    time.sleep(0.6)  # the frozen screen takes keys a moment after it shows
    hands.key("esc")
    time.sleep(1.2)
    check("the timer counts first, with the window away", waiting[0][0] is False and overlay_at - since > 2.5 and state()[0][0],
          round(overlay_at - since, 1))
    d.inside("app.settings.delay = 0")

    # ----- not while recording: the button says why
    d.inside("from screenshutter.recording import State\napp.recorder._go(State.ASKING)")
    time.sleep(0.5)
    during = state()
    d.inside(EDITORS + "editors[0].new_shot('area')")
    time.sleep(0.8)
    d.inside("from screenshutter.recording import State\napp.recorder._go(State.IDLE)")
    time.sleep(0.5)
    check("while recording it is off and says why; afterwards on again",
          during[0][2:] == [False, "No new screenshot while recording"] and state()[0][2:] == [True, "New screenshot (Ctrl+N)"]
          and d.inside("answer = app.overlay is None"), (during, state()))
    d.inside(EDITORS + "editors[0].handled = True\neditors[0].destroy()")
    time.sleep(0.5)

    # ----- install.sh: a copy that was running runs again; none runs when none was running
    before = d.app_running()
    done = subprocess.run([str(d.PROJECT / "install.sh")], capture_output=True, text=True, timeout=120)
    time.sleep(3)
    after = d.app_running()
    check("installing over a running copy starts it again in the background", done.returncode == 0 and before and after
          and after != before and "runs again" in done.stdout,
          (before, after, done.stdout.strip().splitlines()[-1:]))
    d.app("quit")
    time.sleep(2)
    done = subprocess.run([str(d.PROJECT / "install.sh")], capture_output=True, text=True, timeout=120)
    time.sleep(3)
    check("installing when none runs starts none", done.returncode == 0 and d.app_running() is None and "runs again" not in done.stdout,
          d.app_running())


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
