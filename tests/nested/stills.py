"""Screenshots from the key to the file, in the private session, compared with the known picture pixel by pixel.

    python3 -B tests/nested/session.py tests/nested/stills.py
"""
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import session
from gi.repository import Gio, GLib
from PIL import Image

RESULTS = []
TESTS = str(Path(__file__).resolve().parent)


def check(name, right, detail=""):
    RESULTS.append(right)
    print(f"{'ok  ' if right else 'FAIL'} {name}{'   ' + str(detail) if detail != '' else ''}", flush=True)


def main(s):
    import driver as d
    import home
    boxes = [(m["x"], m["y"], m["x"] + (m["mode"][1] if m["transform"] % 2 else m["mode"][0]),
              m["y"] + (m["mode"][0] if m["transform"] % 2 else m["mode"][1])) for m in session.LAYOUT]
    whole = Image.new("RGBA", (max(b[2] for b in boxes), max(b[3] for b in boxes)))
    for box in boxes:
        whole.paste(d.pattern(box[0], box[1], box[2] - box[0], box[3] - box[1]), box[:2])

    def same(image, box):
        return image.size == (box[2] - box[0], box[3] - box[1]) and image.convert("RGBA").tobytes() == whole.crop(box).tobytes()

    d.install()
    d.allow("")
    d.allow(session.APP_ID)
    s.start([sys.executable, TESTS + "/show.py", "pattern"], "show.log")
    time.sleep(3)
    hands = d.Hands()
    time.sleep(1)
    check("the pattern is on the screen as expected", same(d.look(), (0, 0, *whole.size)))

    def shot(command, act=None, wanted=None):
        """Runs a command, does something with mouse or keys, and returns the picture that was saved."""
        since = time.monotonic()
        d.app(*command)
        if act:
            d.wait_for("overlay", since)
            time.sleep(0.25)
            act()
        when, event = d.wait_for("saved", since)
        path = Path(event.partition(" ")[2])
        return Image.open(path), path

    # ----- areas and whole monitors
    cases = (
        ("area on the wide monitor", ("area",), lambda: hands.drag((500, 900), (1099, 1249)), (500, 900, 1100, 1250)),
        ("area on the turned monitor", ("area",), lambda: hands.drag((4500, 2100), (3700, 300)), (3700, 300, 4501, 2101)),
        ("area over both, with an empty corner", ("area",), lambda: hands.drag((3000, 1800), (3300, 700), (3900, 700), (3999, 199)), (3000, 199, 4000, 1801)),
        ("area to the last pixel", ("area",), lambda: hands.drag((4000, 2000), (4879.9, 2559.9)), (4000, 2000, 4880, 2560)),
        ("click takes the wide monitor", ("area",), lambda: hands.click(800, 1200), boxes[0]),
        ("click takes the turned monitor", ("area",), lambda: hands.click(4000, 1200), boxes[1]),
        ("key 1", ("area",), lambda: hands.key("1"), boxes[0]),
        ("key 2", ("area",), lambda: hands.key("2"), boxes[1]),
        ("key A", ("area",), lambda: hands.key("a"), (0, 0, *whole.size)),
        ("monitor, then a click", ("monitor",), lambda: hands.click(4000, 1200), boxes[1]),
        ("monitor 1 at once", ("monitor", "1"), None, boxes[0]),
        ("monitor 2 at once", ("monitor", "2"), None, boxes[1]),
        ("all at once", ("all",), None, (0, 0, *whole.size)),
    )
    paths = []
    for name, command, act, box in cases:
        image, path = shot(command, act)
        paths.append(path)
        check(name, same(image, box), f"{image.width} × {image.height}")
    check("every shot has its own file", len(set(paths)) == len(paths) == len(list(d.PICTURES.glob("*.png"))))
    check("GNOME's extra copy is gone", not list((d.HOME / "Pictures").glob("*.png")))

    # ----- the clipboard, long after the overlay has closed
    image, path = shot(("area",), lambda: hands.drag((3400, 700), (3499, 779)))
    time.sleep(1)
    pasted = subprocess.run([sys.executable, TESTS + "/paste.py"], capture_output=True, timeout=30)
    clip = Image.open(io.BytesIO(pasted.stdout)) if pasted.stdout else None
    check("clipboard after an area", clip is not None and same(clip, (3400, 700, 3500, 780)), pasted.stderr[-300:].decode())
    shot(("monitor", "2"))
    time.sleep(1)
    pasted = subprocess.run([sys.executable, TESTS + "/paste.py"], capture_output=True, timeout=30)
    clip = Image.open(io.BytesIO(pasted.stdout)) if pasted.stdout else None
    check("clipboard after a direct shot", clip is not None and same(clip, boxes[1]), pasted.stderr[-300:].decode())

    # ----- putting the screen back
    for name, act in (("Esc", lambda: hands.key("esc")), ("right click", lambda: hands.click(900, 900, "right"))):
        before, since = len(list(d.PICTURES.iterdir())), time.monotonic()
        d.app("area")
        d.wait_for("overlay", since)
        time.sleep(0.25)
        act()
        d.wait_for("cancelled", since)
        time.sleep(0.6)
        check(f"{name} puts the screen back and saves nothing",
              same(d.look(), (0, 0, *whole.size)) and len(list(d.PICTURES.iterdir())) == before)

    # ----- the monitor the pointer is on, a monitor that is left out, and the delay
    def restart(**values):
        d.app("quit")
        time.sleep(0.6)
        folder = d.HOME / ".config/screenshutter"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "settings.json").write_text(json.dumps({"after": "copy-save", **values}))
    restart(key_action="pointer")
    for place, box in (((700, 1000), boxes[0]), ((4100, 300), boxes[1])):
        hands.move(*place)
        image, _ = shot(("shot",))
        check("the monitor the pointer is on", same(image, box), f"pointer at {place}: {image.size}")
    restart(key_action="all", monitors={"unknown|unknown|Meta-0": {}})
    key = json.loads(subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1])\n"
                                     "import gi; gi.require_version('Gtk', '4.0'); from gi.repository import Gtk\n"
                                     "from screenshutter.monitors import Monitors; import json\n"
                                     "print(json.dumps([m.key for m in Monitors(lambda: 0).layout.monitors]))",
                                     str(d.PROJECT)], capture_output=True, text=True).stdout)
    print("     monitors are remembered as", key)
    restart(key_action="all", monitors={key[0]: {"included": False}})
    image, _ = shot(("shot",))
    check("a monitor that is left out is not in “all”", same(image, boxes[1]), image.size)
    restart(key_action="all")
    hands.move(1700, 1900)
    d.app()
    time.sleep(2)
    hands.click(*home.place(3))
    time.sleep(0.4)
    since = time.monotonic()
    hands.click(*home.place("all"))
    taken = d.wait_for("captured", since)[0] - since
    image = Image.open(d.wait_for("saved", since)[1].partition(" ")[2])
    check("the timer in the window: 3 seconds, and neither the window nor a message is in the picture",
          same(image, (0, 0, *whole.size)) and 2.9 < taken < 4.6, f"{taken:.2f} s")
    time.sleep(1)
    hands.key("ctrl", "w")
    time.sleep(0.5)

    # ----- with messages on: the one about the last shot must not be in the next
    restart(key_action="all")
    Gio.Settings.new("org.gnome.desktop.notifications").set_boolean("show-banners", True)
    Gio.Settings.sync()
    shot(("shot",))
    time.sleep(1.2)
    d.look(d.OUT / "banner.png")
    image, _ = shot(("shot",))
    check("two shots in a row: the message is not in the second", same(image, (0, 0, *whole.size)))

    # ----- how fast, and what it costs while waiting
    restart()
    d.app("area")
    time.sleep(3)
    hands.key("esc")
    # Another program takes a picture at the same moment: GNOME refuses one of the two, and we try again.
    time.sleep(1)
    since = time.monotonic()
    other = subprocess.Popen(["gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop", "--object-path",
                              "/org/freedesktop/portal/desktop", "--method", "org.freedesktop.portal.Screenshot.Screenshot", "",
                              "{'interactive': <false>}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    d.app("monitor", "1")
    path = Path(d.wait_for("saved", since)[1].partition(" ")[2])
    other.wait()
    check("another program takes a picture at the same moment", same(Image.open(path), boxes[0]))

    # A window that is open but behind others comes to the front when it is asked for.
    def ours():
        return not same(d.look(), (0, 0, *whole.size))
    hands.move(1700, 1300)  # it opens on the monitor with the pointer
    time.sleep(1.5)
    d.app()
    time.sleep(2)
    opened = ours()
    hands.click(100, 700)  # the window behind it comes to the front
    time.sleep(1)
    behind = not ours()
    d.app()
    time.sleep(1.5)
    check("the main window opens, and comes back to the front", opened and behind and ours(), f"{opened} {behind}")
    hands.key("ctrl", "w")
    time.sleep(0.5)

    times = []
    for _ in range(5):
        time.sleep(0.8)
        since = time.monotonic()
        d.app("shot", wait=False)
        times.append(d.wait_for("overlay", since)[0] - since)
        time.sleep(0.5)
        hands.key("esc")
    print("     from the command to the overlay on both monitors:", ", ".join(f"{t:.2f} s" for t in times))
    pid = d.app_running()

    def used():
        values = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(values[11]) + int(values[12])) / 100
    time.sleep(5)
    start = used()
    time.sleep(20)
    memory = next(l for l in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines() if l.startswith("Pss:")).split()[1]
    check("no work while it waits", used() - start <= 0.02, f"{(used() - start) * 5:.2f} % of one core over 20 s, {int(memory) // 1024} MB")


    # ----- nothing set yet: a shot opens for marking up, and is saved when the owner says so
    d.app("quit")
    time.sleep(0.6)
    (d.HOME / ".config/screenshutter/settings.json").unlink()
    before, since = len(list(d.PICTURES.iterdir())), time.monotonic()
    d.app("area")
    d.wait_for("overlay", since)
    time.sleep(0.25)
    hands.drag((500, 900), (1099, 1249))
    d.wait_for("editor", since)
    time.sleep(1.2)
    check("by default a shot opens for marking up", len(list(d.PICTURES.iterdir())) == before)
    since = time.monotonic()
    hands.key("ctrl", "s")
    time.sleep(1.5)
    files = sorted(d.PICTURES.iterdir(), key=lambda p: p.stat().st_mtime)
    check("and Save there saves it", len(files) == before + 1 and same(Image.open(files[-1]), (500, 900, 1100, 1250)))


with session.Session() as running:
    try:
        main(running)
    except Exception:
        import traceback
        traceback.print_exc(file=sys.stdout)
        RESULTS.append(False)
print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
sys.exit(0 if all(RESULTS) else 1)
