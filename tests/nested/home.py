"""The timer on the Capture page, the dialog with the recent pictures, and that installing throws nothing away.

    python3 -B tests/nested/session.py tests/nested/home.py [timer] [dialog] [about] [install]
"""
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import session
from PIL import Image

RESULTS = []
TESTS = str(Path(__file__).resolve().parent)
CORNER = 1195, 840  # of the main window, on the wide monitor, with its shadow
PLACES = {"area": (130, 170), "monitor": (288, 170), "all": (446, 170), "text": (604, 170), "ruler": (762, 170),
          "record": (920, 170), 0: (741, 282), 3: (822, 282), 5: (886, 282), 10: (950, 282), "again": (900, 282),
          "capture": (464, 56), "settings": (587, 56), "minimize": (928, 56), "close": (1002, 56), "wait first": (700, 390),
          "include": (957, 510), "recent": (169, 783), "newer": (121, 464), "older": (929, 464), "mark up": (153, 838),
          "copy": (234, 838), "more to copy": (273, 838),
          "bin": (494, 838), "close dialog": (937, 98), "picture": (525, 464), "undo": (673, 761),
          "login": (776, 806), "about": (525, 862), "bin of a recording": (645, 837)}


def place(name):
    """On the screen. The timer is narrower once there is an area that can be taken again."""
    import driver
    x, y = PLACES[name]
    if name in (0, 3, 5, 10) and (driver.HOME / ".config/screenshutter/areas.json").exists():
        x -= 199
    return CORNER[0] + x, CORNER[1] + y


def check(name, right, detail=""):
    RESULTS.append(bool(right))
    print(f"{'ok  ' if right else 'FAIL'} {name}{'   ' + str(detail) if detail != '' else ''}", flush=True)


def known(name, right, detail, why):
    """A failure that is known and planned (`why`): shown as KNOWN, so it is seen, but the suite does not fail on it."""
    RESULTS.append(True)
    print(f"{'ok  ' if right else 'KNOWN'} {name}{'   ' + str(detail) if detail != '' else ''}{'' if right else '   (' + why + ')'}", flush=True)


def purple(pixel):
    return abs(pixel[0] - 0x7c) < 6 and abs(pixel[1] - 0x5c) < 6 and abs(pixel[2] - 0xff) < 6


class Test:
    def __init__(self, s):
        import driver
        import scene
        self.s, self.d = s, driver
        d = driver
        self.settings_file = d.HOME / ".config/screenshutter/settings.json"
        d.install()
        d.allow("")
        d.allow(session.APP_ID)
        scene.make(d.OUT / "scene")
        s.start([sys.executable, TESTS + "/show.py", str(d.OUT / "scene")], "show.log")
        time.sleep(3)
        self.hands = d.Hands()

    def at(self, name):
        return place(name)

    def click(self, name, pause=0.4):
        self.hands.click(*self.at(name))
        time.sleep(pause)

    def open(self):
        self.hands.move(1700, 1900)
        self.d.app()
        time.sleep(1.8)

    def look(self, name="last"):
        image = self.d.look()
        image.crop((*CORNER, CORNER[0] + 1050, CORNER[1] + 950)).save(self.d.OUT / f"{name}.png")
        return image

    def chosen(self):
        """Which time is purple on the Capture page, seen on the screen. None when the window is not there."""
        image = self.d.look()
        found = [seconds for seconds in (0, 3, 5, 10) if purple(image.getpixel(self.at(seconds)))]
        return found[0] if len(found) == 1 else None

    def state(self):
        """What both places say, from the program itself."""
        return [event for _, event in self.d.events() if event.startswith("timer")][-1]

    def takes(self, ask, event="captured"):
        """Seconds from asking to the picture."""
        since = time.monotonic()
        ask()
        asked = self.d.wait_for("asked", since)[0]
        return self.d.wait_for(event, since, 25)[0] - asked

    def write(self, **values):
        self.d.app("quit")
        self.settings_file.write_text(json.dumps({"after": "copy-save", **values}))

    def esc(self):
        time.sleep(0.4)
        self.hands.key("esc")
        time.sleep(1.2)

    # ----- the timer

    def timer(self):
        d, hands = self.d, self.hands
        self.write(delay=10)  # as version 1.0 left it
        self.open()
        check("starts at Off, also with an old delay in the settings file",
              (self.chosen(), self.state()) == (0, "timer home 0 settings 0"), self.state())
        self.click(3)
        self.look("home-3")
        check("a click on 3 s: chosen here, and the same in Settings", (self.chosen(), self.state()) == (3, "timer home 3 settings 3"))
        for name, event in (("area", "overlay"), ("monitor", "overlay"), ("all", "saved")):
            spent = self.takes(lambda what=name: self.click(what, 0), "captured")
            d.wait_for(event, time.monotonic() - 3)
            if event == "overlay":
                self.esc()
            time.sleep(1.2)
            check(f"{name} from the window waits 3 seconds, and the timer is still set afterwards",
                  2.9 < spent < 4.6 and self.chosen() == 3, f"{spent:.2f} s, {self.chosen()}")
        spent = self.takes(lambda: self.click("ruler", 0), "overlay")
        check("the ruler does not wait", spent < 2, f"{spent:.2f} s")
        self.esc()
        spent = self.takes(lambda: d.app("all"))
        check("with the window open it counts for the key and commands too", 2.9 < spent < 4.6, f"{spent:.2f} s")
        time.sleep(1.5)

        self.click("settings", 0.8)
        self.click("wait first", 0.8)
        for _ in range(3):  # Off, 3, 5
            hands.key("down")
            time.sleep(0.1)
        hands.key("enter")
        time.sleep(0.8)
        self.look("settings-5")
        self.click("capture", 0.8)
        check("changed to 5 in Settings: the Capture page follows", (self.chosen(), self.state()) == (5, "timer home 5 settings 5"), self.state())
        self.click("include", 0.8)
        self.click("include", 0.8)
        saved = json.loads(self.settings_file.read_text())
        check("saving other settings drops the old delay and does not save the timer", "delay" not in saved and "monitors" in saved, sorted(saved))

        for how, close in (("the close button", lambda: self.click("close")), ("Ctrl+W", lambda: hands.key("ctrl", "w")),
                           ("Alt+F4", lambda: hands.key("alt", "f4"))):
            self.click(5)
            before, since = self.chosen(), time.monotonic()
            close()
            d.wait_for("window closed", since)
            time.sleep(0.6)
            gone = self.chosen() is None
            spent = self.takes(lambda: d.app("all"))
            time.sleep(1)
            self.open()
            check(f"closed with {how}: back to 0", (before, gone, self.chosen(), self.state()) == (5, True, 0, "timer home 0 settings 0")
                  and spent < 2, f"{before} -> {self.chosen()}, the next shot took {spent:.2f} s")
        self.click(3)
        hands.key("esc")
        time.sleep(0.6)
        check("Esc does not close the window, so the timer stays", self.chosen() == 3)

        since = time.monotonic()
        spent = [None]

        def ask():
            d.app("all")
            time.sleep(1)
            hands.key("ctrl", "w")
            d.wait_for("window closed", since)
        spent = self.takes(ask)
        next_one = self.takes(lambda: (time.sleep(1), d.app("all")))
        check("closed during the countdown: that shot still waits, the next does not", 2.9 < spent < 4.6 and next_one < 2,
              f"{spent:.2f} s, then {next_one:.2f} s")
        time.sleep(1)
        self.open()
        check("and it is at 0", self.chosen() == 0)

        self.click(10)
        self.write(delay=5)
        spent = self.takes(lambda: d.app("all"))
        self.open()
        check("0 after the program was started again, with an old delay in the file", self.chosen() == 0 and spent < 3, f"{spent:.2f} s")

        # As it comes: the shot opens for marking up, and the window is behind it.
        self.write(after="mark-up")
        self.open()
        self.click(3)
        since = time.monotonic()
        self.click("area", 0)
        d.wait_for("overlay", since)
        time.sleep(0.4)
        hands.drag((300, 900), (500, 1000))
        d.wait_for("editor", since)
        time.sleep(1.5)
        self.look("editor-in-front")
        hands.key("ctrl", "w")
        time.sleep(0.8)
        hands.key("tab")
        self.look("unsaved")
        hands.key("esc")  # go back
        time.sleep(0.5)
        hands.key("ctrl", "c")
        time.sleep(0.5)
        hands.key("ctrl", "w")
        time.sleep(1.2)
        check("marking up: the window is back behind the editor, with its timer", self.chosen() == 3, self.chosen())
        hands.key("ctrl", "w")
        time.sleep(0.5)

    # ----- the dialog

    def dialog(self):
        d, hands = self.d, self.hands
        d.app("quit")
        for old in d.PICTURES.glob("*"):
            old.unlink()
        d.PICTURES.mkdir(parents=True, exist_ok=True)
        small = d.pattern(300, 700, 160, 90)
        names = {}
        for number, (name, image) in enumerate({
                "small": small, "wide": d.pattern(0, 0, 9000, 24), "tall": d.pattern(0, 0, 24, 9000),
                "damaged": None, "normal": d.pattern(0, 0, 3440, 1440)}.items()):
            path = d.PICTURES / f"Screenshot 2026-12-01 10-00-0{9 - number}.png"
            if image is None:
                data = io.BytesIO()
                small.save(data, "PNG")
                path.write_bytes(data.getvalue()[:len(data.getvalue()) // 2])
            else:
                image.save(path)
            names[name] = path
            stamp = time.time() - 100 * number
            os.utime(path, (stamp, stamp))
        self.open()
        self.click(3)

        def seen(event, act):
            since = time.monotonic()
            act()
            return d.wait_for(event, since, 8)[1]

        def title(name, size):
            return f"viewer {names[name].name} {size[0]}x{size[1]}"
        event = seen("viewer", lambda: self.click("recent", 0))
        time.sleep(1)
        image = self.look("dialog-small").convert("RGB")
        row = small.crop((0, 40, 160, 41)).tobytes()
        x0, y0 = CORNER[0] + 90, CORNER[1] + 120
        area = image.crop((x0, y0, x0 + 870, y0 + 680))
        found = next((y for y in range(area.height) if row in area.crop((0, y, area.width, y + 1)).tobytes()), None)
        column = small.crop((80, 0, 81, 90)).tobytes()
        across = next((x for x in range(area.width) if column in area.crop((x, 0, x + 1, area.height)).tobytes()), None)
        check("a click on a recent picture opens it in the dialog; a small one is shown pixel for pixel",
              event == title("small", (160, 90)) and found is not None and across is not None, event)
        event = seen("viewer", lambda: hands.key("right"))
        time.sleep(0.5)
        self.look("dialog-wide")
        check("right arrow: the next, very wide", event == title("wide", (9000, 24)), event)
        event = seen("viewer", lambda: self.click("older", 0))
        time.sleep(0.5)
        self.look("dialog-tall")
        check("the button: the next, very tall", event == title("tall", (24, 9000)), event)
        event = seen("viewer", lambda: hands.key("right"))
        time.sleep(0.5)
        self.look("dialog-damaged")
        check("a damaged file is said to be damaged", event.startswith("viewer trouble It is damaged"), event)
        event = seen("viewer", lambda: hands.key("right"))
        check("and the arrow keys go on from there", event == title("normal", (3440, 1440)), event)
        since = time.monotonic()
        hands.key("right")
        time.sleep(0.8)
        check("at the end the arrow key does nothing", not [e for w, e in d.events() if w > since])
        self.look("dialog-last")
        for wanted in ("damaged", "tall", "wide", "small"):
            hands.key("left")
            time.sleep(0.5)
        event = [e for _, e in d.events() if e.startswith("viewer")][-1]
        check("left goes back to the first", event == title("small", (160, 90)), event)

        def pasted():
            time.sleep(0.8)
            data = subprocess.run([sys.executable, TESTS + "/paste.py"], capture_output=True, timeout=30).stdout
            return data and Image.open(io.BytesIO(data)).convert("RGB").tobytes()
        self.click("copy")
        check("Copy copies the picture", pasted() == small.tobytes())
        event = seen("viewer closed", lambda: hands.click(*self.at("close dialog")))
        time.sleep(1)
        check("closing the dialog does not count as closing the window", self.chosen() == 3)
        for how, keys in (("Esc", ("esc",)), ("Ctrl+W", ("ctrl", "w"))):
            seen("viewer S", lambda: self.click("recent", 0))
            time.sleep(0.7)
            seen("viewer closed", lambda: hands.key(*keys))
            time.sleep(1)
            check(f"{how} closes the dialog only", self.chosen() == 3)

        # ----- the bin
        seen("viewer S", lambda: self.click("recent", 0))
        time.sleep(0.7)
        hands.key("right")
        time.sleep(0.8)
        data, bin_files = names["wide"].read_bytes(), d.HOME / ".local/share/Trash/files"
        event = seen("viewer S", lambda: self.click("bin", 0))
        time.sleep(1)
        self.look("dialog-bin")
        inside = list(bin_files.iterdir()) if bin_files.is_dir() else []
        check("Move to Bin: it is in the bin, whole, and the next one is shown",
              event == title("tall", (24, 9000)) and not names["wide"].exists() and [p.read_bytes() for p in inside] == [data], event)
        event = seen("viewer S", lambda: self.click("undo", 0))
        time.sleep(0.6)
        self.look("dialog-undo")
        check("Undo puts it back where it was, and shows it", event == title("wide", (9000, 24)) and names["wide"].exists()
              and names["wide"].read_bytes() == data and not list(bin_files.iterdir()), event)

        # ----- a file that goes away
        names["tall"].unlink()
        event = seen("viewer", lambda: hands.key("right"))
        time.sleep(0.5)
        self.look("dialog-gone")
        check("a file that is gone is said to be gone", event == "viewer trouble gone", event)
        hands.key("right")
        time.sleep(0.6)
        event = seen("viewer S", lambda: hands.key("right"))
        time.sleep(0.6)

        # ----- marking up
        since = time.monotonic()
        hands.click(*self.at("picture"))
        time.sleep(0.03)
        hands.click(*self.at("picture"))
        d.wait_for("editor", since)
        time.sleep(1.2)
        self.look("dialog-editor")
        events = [e for w, e in d.events() if w > since]
        check("a double click opens it for marking up, once", events.count("editor") == 1 and "viewer closed" in events, events)
        hands.key("ctrl", "w")
        time.sleep(1)
        check("closing the editor brings the window back, with its timer", self.chosen() == 3, self.chosen())
        seen("viewer S", lambda: self.click("recent", 0))
        time.sleep(0.8)
        check("the button Mark up does it too", seen("editor", lambda: self.click("mark up", 0)) == "editor")
        time.sleep(1)
        hands.key("ctrl", "w")
        time.sleep(1)

        # ----- a small window
        hands.drag((CORNER[0] + 1024, CORNER[1] + 912), (CORNER[0] + 500, CORNER[1] + 500), steps=12)
        time.sleep(1)
        self.look("window-small")
        since = time.monotonic()
        hands.move(CORNER[0] + 250, CORNER[1] + 300)  # the window is smaller than where the drag ended
        hands.scroll(40)
        time.sleep(1)
        self.look("window-small-end")
        for y in range(CORNER[1] + 120, CORNER[1] + 900, 40):
            hands.click(CORNER[0] + 130, y)
            time.sleep(0.25)
            if any(e.startswith("viewer S") for w, e in d.events() if w > since):
                break
        time.sleep(1)
        self.look("dialog-in-small-window")
        check("it opens in a small window too", any(e.startswith("viewer S") for w, e in d.events() if w > since))

        # ----- closing the window with the dialog open
        since = time.monotonic()
        hands.key("alt", "f4")
        time.sleep(1.5)
        print("     Alt+F4 with the dialog open:", [e for w, e in d.events() if w > since])
        self.look("alt-f4")
        if not any(e == "window closed" for w, e in d.events() if w > since):
            hands.key("alt", "f4")
            time.sleep(1)
        self.open()
        check("after closing the window with the dialog open the timer is 0 and it opens again", self.state() == "timer home 0 settings 0")
        hands.key("ctrl", "w")
        time.sleep(0.5)

    # ----- installing

    def about(self):
        """The words about the licence, and the link, with a pretended browser that only writes down what it gets."""
        d, hands, asked = self.d, self.hands, self.d.OUT / "asked-browser.txt"
        folder = d.HOME / ".local/share/applications"
        script = d.OUT / "browser.sh"
        script.write_text(f'#!/bin/sh\necho "$1" >> {asked}\n')
        script.chmod(0o755)
        (folder / "browser.desktop").write_text(f"[Desktop Entry]\nType=Application\nName=Browser\nExec={script} %u\n"
                                                "MimeType=x-scheme-handler/https;x-scheme-handler/mailto;\n")
        (d.HOME / ".config/mimeapps.list").write_text("[Default Applications]\nx-scheme-handler/https=browser.desktop\n"
                                                      "x-scheme-handler/mailto=browser.desktop\n")
        self.write()
        self.open()
        self.click("settings", 1)
        hands.move(1740, 1300)
        hands.scroll(40)
        time.sleep(0.8)
        self.click("about", 1.2)
        self.look("about")
        hands.click(CORNER[0] + 525, CORNER[1] + 571)  # Details
        time.sleep(1)
        self.look("about-details")
        found = {}
        for name, y in (("the page", 435), ("the page, its second line", 456), ("the address", 476)):
            asked.unlink(missing_ok=True)
            for x in (385, 470, 560, 640):
                hands.click(CORNER[0] + x, CORNER[1] + y)
                time.sleep(0.7)
            found[name] = set(asked.read_text().split()) if asked.exists() else set()
        self.look("about-clicked")
        page = {"https://github.com/borexola"}
        check("About: the GitHub page is a link, and the address is not", list(found.values()) == [page, page, set()], found)

    def install(self):
        d, hands = self.d, self.hands
        script = [str(d.PROJECT / "install.sh")]

        def run(*command):
            done = subprocess.run([*command], capture_output=True, text=True, timeout=60)
            return done.returncode, (done.stdout + done.stderr).strip()

        def editor_with_a_shot():
            hands.move(1700, 1900)
            since = time.monotonic()
            d.app("monitor", "2")
            d.wait_for("editor", since)
            time.sleep(1.5)
        self.write(after="mark-up")
        editor_with_a_shot()
        pid, marker = d.app_running(), d.HOME / ".local/share/screenshutter/lib/marker"
        marker.touch()
        code, text = run(str(d.BIN), "quit")
        check("quit says no while a picture is unsaved", code == 1 and "not saved" in text and d.app_running() == pid, text)
        code, text = run(*script)
        check("install.sh says no too, and changes nothing", code == 1 and "Not installed" in text and marker.exists()
              and d.app_running() == pid, text)
        code, text = run(str(d.HOME / ".local/share/screenshutter/uninstall.sh"))
        check("and uninstall.sh", code == 1 and d.BIN.exists() and d.app_running() == pid, text)
        time.sleep(0.5)
        hands.click(1700, 1300)
        hands.key("ctrl", "s")
        time.sleep(1.2)
        self.look("quit-saved")
        saved = list(d.PICTURES.glob("*.png"))
        code, text = run(*script)
        running = d.app_running()
        # It was running, so install.sh starts the new one again (since 1.3.0): another process, not the old one
        check("once it is saved it installs, and starts again", code == 0 and not marker.exists() and running not in (None, pid)
              and saved and "runs again" in text,
              (code, marker.exists(), running, len(saved), text))
        run(str(d.BIN), "quit")
        time.sleep(0.5)
        code, text = run(*script)
        check("and again with nothing running", code == 0, text)

        # ----- over version 1.0, which knows nothing of this
        old = os.environ.get("SCREENSHUTTER_OLD")
        if not old:
            print("     not tested: over an older version (set SCREENSHUTTER_OLD to its lib folder)")
            return
        library = d.HOME / ".local/share/screenshutter/lib"
        shutil.rmtree(library / "screenshutter")
        shutil.copytree(old + "/screenshutter", library / "screenshutter")
        marker.touch()
        print("     over", run(str(d.BIN), "--version")[1])
        editor_with_a_shot()
        pid = d.app_running()
        code, text = run(*script)
        check("over 1.0 with a window open: refused, still running", code == 1 and marker.exists() and d.app_running() == pid, text)
        hands.key("ctrl", "s")
        time.sleep(1)
        hands.key("ctrl", "w")
        time.sleep(1)
        code, text = run(*script)
        check("over 1.0 with the windows closed: installed", code == 0 and not marker.exists() and "1.2" in text, text)


if __name__ == "__main__":
    with session.Session() as running:
        try:
            test = Test(running)
            for name in sys.argv[1:] or ("timer", "dialog", "about", "install"):
                getattr(test, name)()
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
