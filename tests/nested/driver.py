"""Hands and eyes for the tests in the private session: a mouse and a keyboard, windows with a known pattern, a look
at the screen, and the app itself, installed with its own installer into the private home."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from pathlib import Path

import session
from gi.repository import Gio, GLib
from PIL import Image

PROJECT = Path(os.environ.get("SCREENSHUTTER_PROJECT") or Path(__file__).resolve().parents[2])  # another copy, to compare
HOME = Path(os.environ["HOME"])
OUT = session.ROOT / "out"
TRACE = OUT / "trace.txt"
PICTURES, VIDEOS = HOME / "Pictures/Screenshots", HOME / "Videos/Recordings"
PACKAGE = os.environ.get("SCREENSHUTTER_PACKAGE") == "1"  # test the one from the package, that is in /usr already
BIN = Path("/usr/bin/screenshutter") if PACKAGE else HOME / ".local/bin/screenshutter"
LIB = Path("/usr/share/screenshutter") if PACKAGE else HOME / ".local/share/screenshutter/lib"
BUTTON = {"left": 0x110, "right": 0x111}
KEYS = {name: code for start, names in ((16, "qwertyuiop"), (30, "asdfghjkl"), (44, "zxcvbnm"), (2, "1234567890"))
        for code, name in enumerate(names, start)}
KEYS |= {"esc": 1, "tab": 15, "enter": 28, "ctrl": 29, "shift": 42, "alt": 56, "space": 57, "print": 99, "delete": 111, "end": 107,
         "super": 125, " ": 57, "f4": 62, "up": 103, "left": 105, "right": 106, "down": 108, "=": 13, "-": 12}


def bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION)


def call(name, path, interface, method, parameters=None, timeout=20000):
    answer = bus().call_sync(name, path, interface, method, parameters, None, Gio.DBusCallFlags.NONE, timeout, None)
    return answer.unpack() if answer is not None else None


class Hands:
    """A mouse and keyboard through Mutter's remote desktop interface. Places are on the desktop, in its units."""

    REMOTE, CAST = "org.gnome.Mutter.RemoteDesktop", "org.gnome.Mutter.ScreenCast"

    def __init__(self, layout=session.LAYOUT):
        self.layout = [dict(m, w=(m["mode"][1] if m["transform"] % 2 else m["mode"][0]) / m["scale"],
                            h=(m["mode"][0] if m["transform"] % 2 else m["mode"][1]) / m["scale"]) for m in layout]
        self.path = call(self.REMOTE, "/org/gnome/Mutter/RemoteDesktop", self.REMOTE, "CreateSession")[0]
        ident = call(self.REMOTE, self.path, "org.freedesktop.DBus.Properties", "Get",
                     GLib.Variant("(ss)", (self.REMOTE + ".Session", "SessionId")))[0]
        cast = call(self.CAST, "/org/gnome/Mutter/ScreenCast", self.CAST, "CreateSession",
                    GLib.Variant("(a{sv})", ({"remote-desktop-session-id": GLib.Variant("s", ident)},)))[0]
        self.streams = {}
        for monitor in self.layout:
            self.streams[monitor["connector"]] = call(
                self.CAST, cast, self.CAST + ".Session", "RecordMonitor",
                GLib.Variant("(sa{sv})", (monitor["connector"], {})))[0]
        self._do("Start")
        time.sleep(0.3)
        time.sleep(0.7)
        self.key("shift")
        for _ in range(2):  # until its first click, the pretended mouse is reported at the edge of the monitor
            for monitor in self.layout:
                self.click(monitor["x"] + 5, monitor["y"] + 5)
                time.sleep(0.1)
        time.sleep(0.3)

    def _do(self, method, parameters=None):
        call(self.REMOTE, self.path, self.REMOTE + ".Session", method, parameters)

    def move(self, x, y):
        """In steps, like a hand: GNOME has barriers at the edges of the monitors that a jump gets caught on."""
        self.here = getattr(self, "here", (x, y))
        steps = 1 + int(max(abs(x - self.here[0]), abs(y - self.here[1])) // 400)
        for step in range(1, steps + 1):
            place = tuple(a + (b - a) * step / steps for a, b in zip(self.here, (x, y)))
            on = [m for m in self.layout if m["x"] <= place[0] < m["x"] + m["w"] and m["y"] <= place[1] < m["y"] + m["h"]]
            if on:
                self._do("NotifyPointerMotionAbsolute", GLib.Variant("(sdd)", (
                    self.streams[on[0]["connector"]], place[0] - on[0]["x"], place[1] - on[0]["y"])))
                time.sleep(0.02 if step == steps else 0.004)
        self.here = x, y

    def button(self, name, down):
        self._do("NotifyPointerButton", GLib.Variant("(ib)", (BUTTON[name], down)))
        time.sleep(0.02)

    def click(self, x, y, name="left"):
        self.move(x, y)
        time.sleep(0.05)
        self.button(name, True)
        self.button(name, False)

    def drag(self, start, *stops, release=True, steps=6):
        self.move(*start)
        time.sleep(0.08)
        self.button("left", True)
        here = start
        for stop in stops:
            for step in range(1, steps + 1):
                place = tuple(a + (b - a) * step / steps for a, b in zip(here, stop))
                if any(m["x"] <= place[0] < m["x"] + m["w"] and m["y"] <= place[1] < m["y"] + m["h"] for m in self.layout):
                    self.move(*place)
            here = stop
        time.sleep(0.05)
        if release:
            self.button("left", False)

    def scroll(self, steps):
        for _ in range(abs(steps)):
            self._do("NotifyPointerAxisDiscrete", GLib.Variant("(ui)", (0, 1 if steps > 0 else -1)))
            time.sleep(0.02)

    def key(self, *names):
        for name in names:
            self._do("NotifyKeyboardKeycode", GLib.Variant("(ub)", (KEYS[name], True)))
        for name in reversed(names):
            self._do("NotifyKeyboardKeycode", GLib.Variant("(ub)", (KEYS[name], False)))
        time.sleep(0.02)

    def type(self, text):
        for letter in text:
            self.key(letter)

    def hold(self, name, down):
        self._do("NotifyKeyboardKeycode", GLib.Variant("(ub)", (KEYS[name], down)))
        time.sleep(0.02)


def look(target: Path | None = None) -> Image.Image:
    """The whole private screen as it is now, through the portal, asked as another program."""
    loop, got = GLib.MainLoop(), []
    connection = bus()
    subscription = connection.signal_subscribe(
        "org.freedesktop.portal.Desktop", "org.freedesktop.portal.Request", "Response", None, None, 0,
        lambda *args: (got.append(args[5].unpack()), loop.quit()))
    call("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Screenshot",
         "Screenshot", GLib.Variant("(sa{sv})", ("", {"interactive": GLib.Variant("b", False)})))
    GLib.timeout_add_seconds(20, loop.quit)
    loop.run()
    connection.signal_unsubscribe(subscription)
    path = Path(GLib.filename_from_uri(got[0][1]["uri"])[0])
    image = Image.open(path).convert("RGBA")
    path.unlink()
    if target:
        image.save(target)
    return image


def allow(app_id: str, value="yes"):
    """Permission for screenshots, in the PRIVATE session's own store."""
    name = "org.freedesktop.impl.portal.PermissionStore"
    call(name, "/" + name.replace(".", "/"), name, "SetPermission",
         GLib.Variant("(sbssas)", ("screenshot", True, "screenshot", app_id, [value])))


def permissions():
    name = "org.freedesktop.impl.portal.PermissionStore"
    return call(name, "/" + name.replace(".", "/"), name, "Lookup", GLib.Variant("(ss)", ("screenshot", "screenshot")))[0]


def install():
    os.environ["SCREENSHUTTER_TRACE"] = str(TRACE)
    call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "UpdateActivationEnvironment",
         GLib.Variant("(a{ss})", ({"SCREENSHUTTER_TRACE": str(TRACE), "WAYLAND_DISPLAY": os.environ["WAYLAND_DISPLAY"]},)))
    if not PACKAGE:
        result = subprocess.run([str(PROJECT / "install.sh")], capture_output=True, text=True)
        print(result.stdout.strip(), result.stderr.strip())
        assert result.returncode == 0
    # The videos of the tests are small and lie on a small RAM disk, so the installed copy asks for less room.
    rules = LIB / "screenshutter/recording.py"
    rules.write_text(rules.read_text().replace("= 2048 * MIB, 512 * MIB", "= 300 * MIB, 100 * MIB"))


def app(*words, wait=True):
    process = subprocess.Popen([str(BIN), *words], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return process.communicate(timeout=40)[0] if wait else process


def activate(action, *values):
    """What a click on a button in the notification does."""
    call(session.APP_ID, "/" + session.APP_ID.replace(".", "/"), "org.freedesktop.Application", "ActivateAction",
         GLib.Variant("(sava{sv})", (action, [GLib.Variant("s", v) for v in values], {})))


INSIDE = """

import json as _json, signal as _signal
def _inside():
    known = {"app": Gio.Application.get_default(), "Gtk": Gtk, "Adw": Adw, "GLib": GLib}
    try:
        exec(open(FILE + ".py").read(), known)
        answer = [known.get("answer"), ""]
    except Exception as error:
        answer = [None, repr(error)]
    with open(FILE + ".new", "w") as file:
        _json.dump(answer, file)
    os.replace(FILE + ".new", FILE)
    return True
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, _signal.SIGUSR2, _inside)
"""


def open_up():
    """Lets the tests ask the installed copy what no picture of the screen can tell. Before it is started."""
    code = LIB / "screenshutter/app.py"
    code.write_text(code.read_text() + INSIDE.replace("FILE", repr(str(OUT / "inside"))))


def inside(code, seconds=10):
    """Runs this in the program, with `app`, and gives what it puts into `answer`."""
    result = OUT / "inside"
    result.unlink(missing_ok=True)
    Path(f"{result}.py").write_text(code)
    os.kill(app_running(), signal.SIGUSR2)
    end = time.monotonic() + seconds
    while not result.exists():
        if time.monotonic() > end:
            raise TimeoutError("the program did not answer: " + code)
        time.sleep(0.01)
    answer, problem = json.loads(result.read_text())
    if problem:
        raise RuntimeError(problem)
    return answer


def spot(label, origin=None, menu=False):
    """Where the middle of a button or menu entry is on the screen, looked up by what it says or its tip. `origin` is where
    the window's surface begins; without it, it is found through the picture in the editor, which is at `place`. `menu`:
    only an entry of an open menu, not a button that says the same (a Recent card's own Move to Bin)."""
    x, y, left, top = inside(f"""
def walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from walk(child)
        child = child.get_next_sibling()
window = app.get_active_window()
for widget in walk(window):
    said = getattr(widget, "get_label", lambda: None)() or getattr(widget, "get_text", lambda: None)()
    if widget.get_mapped() and {label!r} in (said, widget.get_tooltip_text()) and widget.get_width() > 0 and (
            not {menu!r} or widget.get_ancestor(Gtk.Popover) is not None):
        native = widget.get_native()
        _ok, box = widget.compute_bounds(native)
        shift = native.get_surface_transform()
        x, y = box.origin.x + box.size.width / 2 + shift[0], box.origin.y + box.size.height / 2 + shift[1]
        if native is not window:
            x, y = x + native.get_surface().get_position_x(), y + native.get_surface().get_position_y()
        answer = [x, y, 0, 0]
        if hasattr(window, "canvas"):
            _ok, box = window.canvas.compute_bounds(window)
            shift = window.get_surface_transform()
            _scale, left, top = window.canvas.place()
            answer[2:] = [box.origin.x + left + shift[0], box.origin.y + top + shift[1]]
""") or (None,) * 4
    if x is None:
        raise LookupError(f"nothing here says {label!r}")
    return round(origin[0] + x - left), round(origin[1] + y - top)


def app_running():
    """The process number of the program in the background, or None."""
    for process in Path("/proc").iterdir():
        try:
            if process.name.isdigit() and (b"screenshutter/start.py" if PACKAGE else b"screenshutter/lib/start.py") in (process / "cmdline").read_bytes() \
                    and str(session.ROOT).encode() in (process / "environ").read_bytes():
                return int(process.name)
        except OSError:
            continue
    return None


def events():
    if not TRACE.exists():
        return []
    return [(float(line.split(" ", 1)[0]), line.strip().split(" ", 1)[1]) for line in TRACE.read_text().splitlines(keepends=True)
            if line.endswith("\n") and " " in line.strip()]  # the last one may be only half written


def wait_for(text, since=0.0, seconds=15):
    """The first event that starts with the text and happened after `since`."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for when, event in events():
            if when >= since and event.startswith(text):
                return when, event
        time.sleep(0.01)
    raise TimeoutError(f"no '{text}' within {seconds} s; seen: {[e for w, e in events() if w >= since]}")


def newest(folder=PICTURES, pattern="*.png"):
    return max(folder.glob(pattern), key=lambda p: p.stat().st_mtime_ns)


def colour_at(x, y):
    """The pattern: every pixel of the desktop tells where it is."""
    return x % 256, y % 256, (x // 256) * 13 + (y // 256) * 5 & 255


def pattern(x, y, width, height) -> Image.Image:
    data = bytearray(width * height * 3)
    row_red = bytes((x + i) % 256 for i in range(width))
    for j in range(height):
        start = j * width * 3
        data[start:start + width * 3:3] = row_red
        data[start + 1:start + width * 3:3] = bytes([(y + j) % 256]) * width
        data[start + 2:start + width * 3:3] = bytes((((x + i) // 256) * 13 + ((y + j) // 256) * 5) & 255 for i in range(width))
    return Image.frombytes("RGB", (width, height), bytes(data))
