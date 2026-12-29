"""The icon in the top bar, with real clicks on Ubuntu's own extension for it: double click, menu, minimizing, no top bar
icons at all, quitting with something unsaved, and starting hidden.

    python3 -B tests/nested/session.py tests/nested/traying.py [clicks] [menus] [recording] [gone] [quitting] [login]
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import home
import session
from gi.repository import Gio, GLib
from PIL import Image, ImageChops

RESULTS = home.RESULTS
check = home.check
TESTS = str(Path(__file__).resolve().parent)
ICON = 3256, 593  # beside GNOME's sharing sign, which is there because the pretended mouse is a remote control
ENTRIES = {"area": 62, "record": 98, "text": 134, "ruler": 170, "again": 206, "open": 261, "settings": 297, "quit": 352}
MENU = 3146, 617, 3366, 1000  # where it is on the screen


class Test:
    def __init__(self, s):
        import driver
        self.d, self.s = driver, s
        d = driver
        settings = Gio.Settings.new("org.gnome.desktop.wm.preferences")
        settings.set_string("button-layout", ":minimize,maximize,close")  # as on Ubuntu
        Gio.Settings.sync()
        d.install()
        d.allow("")
        d.allow(session.APP_ID)
        self.hands = d.Hands()
        self.hands.move(1700, 1900)

    def at(self, name):
        return home.place(name)

    def click(self, name, pause=0.5):
        self.hands.click(*self.at(name))
        time.sleep(pause)

    def shown(self):
        """Which time is chosen in the main window, seen on the screen; None: it is not there, or something covers it."""
        image = self.d.look()
        found = [n for n in (0, 3, 5, 10) if home.purple(image.getpixel(self.at(n)))]
        return found[0] if len(found) == 1 else None

    def double(self):
        self.hands.click(*ICON)
        self.hands.click(*ICON)
        time.sleep(1.6)

    def menu(self):
        since = time.monotonic()
        self.hands.click(*ICON, "right")
        self.d.wait_for("menu opened", since, 5)
        time.sleep(0.5)

    def choose(self, name, down=0):
        self.hands.click(3240, 577 + ENTRIES[name] + down)

    def write(self, **values):
        self.d.app("quit")
        time.sleep(0.5)
        (self.d.HOME / ".config/screenshutter/settings.json").write_text(
            json.dumps({"after": "copy-save", "record_countdown": 0, **values}))
        self.d.app("background")
        time.sleep(1.5)

    def events(self, since):
        return [e for w, e in self.d.events() if w >= since]

    def clean(self, image, left=0, top=577):
        """Nothing of the menu: only the empty desktop, in one colour, is where it would be."""
        box = MENU[0] - left, MENU[1] - top, MENU[2] - left, MENU[3] - top
        part = image.convert("RGB").crop(box)
        plain = Image.new("RGB", part.size, part.getpixel((0, part.height - 1)))
        return max(top for _low, top in ImageChops.difference(part, plain).getextrema()) < 14

    # ----- the tests

    def clicks(self):
        d, hands, since = self.d, self.hands, time.monotonic()
        d.app("background")
        d.wait_for("tray on", since)
        time.sleep(1.5)
        check("started in the background: an icon, no window", self.shown() is None and "window shown" not in self.events(since)
              and max(d.look().convert("L").crop((ICON[0] - 8, 585, ICON[0] + 8, 601)).getextrema()) > 180, self.events(since))
        since = time.monotonic()
        hands.click(*ICON)
        when = d.wait_for("menu opened", since, 5)[0] - since
        time.sleep(0.4)
        check("one left click: Ubuntu waits whether a second one follows, then shows the menu", when > 0.3, f"after {when:.2f} s")
        hands.key("esc")
        time.sleep(0.6)
        since = time.monotonic()
        self.double()
        check("a double click opens the window, without the menu", self.shown() == 0 and "menu opened" not in self.events(since))
        self.click(3)
        since = time.monotonic()
        self.click("minimize", 1)
        check("minimizing: gone from the screen, into the tray", self.shown() is None and "window in the tray" in self.events(since),
              self.events(since))
        hands.key("super")
        time.sleep(1.5)
        d.look(d.OUT / "overview.png")
        hands.key("esc")
        time.sleep(1)
        self.double()
        check("a double click brings it back, and the timer is still set", self.shown() == 3, self.shown())
        hands.key("super", "h")
        time.sleep(1)
        gone, tray = self.shown() is None, [e for e in self.events(since) if e == "window in the tray"]
        print("     Super+H:", "hidden by GNOME," if gone else "nothing,", "the program heard nothing of it" if len(tray) == 1 else "seen")
        self.double()
        check("minimized with GNOME's own key: a double click brings it back too", gone and self.shown() == 3)
        other = self.s.start([sys.executable, TESTS + "/show.py", "window"], "other.log")
        time.sleep(2)
        behind = self.shown() is None
        self.double()
        check("behind another window: a double click brings it to the front", behind and self.shown() == 3)
        other.terminate()
        time.sleep(1)
        self.click("close", 1)
        since = time.monotonic()
        running = d.app_running()
        self.double()
        check("closing leaves the icon, and puts the timer back to Off", running and self.shown() == 0)
        self.click("close", 1)

    def menus(self):
        d, hands = self.d, self.hands
        self.write()

        def overlay(name, down=0):
            since = time.monotonic()
            self.menu()
            if down:
                self.choose("record")
                time.sleep(0.7)
            self.choose(name, down)
            d.wait_for("overlay", since, 8)
            time.sleep(0.5)
            return since
        since = overlay("area")
        hands.key("1")
        path = d.wait_for("saved", since)[1].partition(" ")[2]
        check("Take a screenshot: and the menu is not in the picture", self.clean(Image.open(path)), Path(path).name)
        since = overlay("text")
        hands.key("esc")
        time.sleep(0.8)
        check("Copy text opens the screen for that", "asked text" in self.events(since))
        since = overlay("ruler")
        hands.key("esc")
        time.sleep(0.8)
        check("Ruler", "asked ruler" in self.events(since))
        since = time.monotonic()
        self.menu()
        self.choose("again")
        time.sleep(1.2)
        nothing = "tray again" not in self.events(since)
        hands.key("esc")
        time.sleep(0.8)
        since = overlay("area")
        hands.drag((3000, 700), (3399, 999))
        d.wait_for("saved", since)
        time.sleep(1)
        since = time.monotonic()
        self.menu()
        self.choose("again")
        image = Image.open(d.wait_for("saved", since)[1].partition(" ")[2])
        check("Same area again: grey as long as there is none, then the same size", nothing and image.size == (400, 300), image.size)
        plain = Image.new("RGB", (366 - 146, 260), image.convert("RGB").getpixel((5, 295)))
        check("and there is no menu in it", ImageChops.difference(image.convert("RGB").crop((146, 0, 366, 260)), plain).getbbox() is None)
        time.sleep(1)
        self.menu()
        self.choose("open")
        time.sleep(1.8)
        check("Open ScreenShutter", self.shown() == 0)
        since = time.monotonic()
        self.menu()
        self.choose("settings")
        time.sleep(1.5)
        d.look(d.OUT / "settings.png")
        check("Settings: the same window, on that page", self.shown() is None and "window shown" in self.events(since))
        self.click("close", 1)
        since = time.monotonic()
        self.menu()
        self.choose("quit")
        time.sleep(2)
        check("Quit", d.app_running() is None)
        time.sleep(1)
        icon = d.look().convert("L").crop((ICON[0] - 8, 585, ICON[0] + 8, 601)).getextrema()[1]
        check("and its icon is gone", icon < 60, icon)

    def recording(self):
        """Started and stopped with the menu. The empty desktop is recorded, so everything else in it is noticed."""
        import video
        d, hands = self.d, self.hands
        self.write(record_pointer=False)
        since = time.monotonic()
        hands.move(1700, 1000)
        d.app("record", "monitor", "2")
        d.wait_for("recorder asking", since)
        time.sleep(8)
        hands.key("enter")
        time.sleep(3)
        for place in ((1640, 1384), (1909, 1378)):
            hands.click(*place)
            time.sleep(0.4)
        hands.click(2005, 1085)
        d.wait_for("recorder recording", since, 30)
        time.sleep(1)
        d.app("record", "stop")
        d.wait_for("recorded", since, 30)
        time.sleep(5)

        def frames(path, down):
            data = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf",
                                   f"crop={MENU[2] - MENU[0] + 60}:{MENU[3] - MENU[1]}:{MENU[0] - 60}:{MENU[1] - 577 + down}", "-f", "rawvideo",
                                   "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            size = MENU[2] - MENU[0] + 60, MENU[3] - MENU[1]
            step = size[0] * size[1] * 3
            return [Image.frombytes("RGB", size, data[i:i + step]) for i in range(0, len(data) - step + 1, step)]

        def without_menu(path, down):
            pictures = frames(path, down)
            plain = Image.new("RGB", pictures[0].size, pictures[len(pictures) // 2].getpixel((0, 300)))
            odd = [i for i, one in enumerate(pictures) if max(v for _, v in ImageChops.difference(one, plain).getextrema()) > 14]
            if odd:
                pictures[odd[0]].save(d.OUT / "menu-in-recording.png")
            return not odd, f"{len(pictures)} pictures, with the menu: {odd[:6]}"
        for name, down, pick in (("record-area", 36, lambda: hands.drag((2800, 640), (3420, 1200))),
                                 ("record-monitor", 72, lambda: hands.click(2500, 1300)), ("record-all", 108, None)):
            since = time.monotonic()
            self.menu()
            self.choose("record")
            time.sleep(0.7)
            if name == "record-area":
                d.look(d.OUT / "submenu.png")
            self.choose("record", down)
            if pick:
                d.wait_for("overlay", since, 8)
                time.sleep(0.4)
                pick()
            d.wait_for("recorder recording", since, 20)
            if name == "record-area":
                d.wait_for("recorder recording", since)
                time.sleep(1.2)
                d.app("record", "stop")
            else:
                time.sleep(2)
                since_menu = time.monotonic()
                # Our look at the screen flashes, and only while the menu is open that is not in the recording. The icon is
                # wider now, and still ends where it did.
                hands.click(3232, 593, "right")
                d.wait_for("menu opened", since_menu, 5)
                time.sleep(0.8)
                image = d.look(d.OUT / f"{name}-menu.png").convert("RGB").crop((2900, 577, 3300, 609))
                white = [x for x in range(400) if min(image.getpixel((x, 16))) > 200]
                dot = [x for x in white if x < white[0] + 14] if white else []
                check("the same icon is a round dot now, with the time beside it", len(dot) > 8 and white[-1] > dot[-1] + 15)
                spot = 3232
                time.sleep(1.2)
                if name == "record-monitor":
                    hands.key("esc")  # nothing chosen: it goes on
                    time.sleep(1.5)
                    hands.click(spot, 593, "right")
                    time.sleep(0.6)
                    hands.click(spot, 577 + 62)  # Pause
                    d.wait_for("recorder paused", since_menu, 5)
                    time.sleep(1)
                    hands.click(spot, 593, "right")
                    time.sleep(0.6)
                    d.look(d.OUT / "paused-menu.png")
                    time.sleep(1)
                    hands.click(spot, 577 + 62)  # Go on
                    time.sleep(2)
                    hands.click(spot, 593, "right")
                    time.sleep(0.6)
                hands.click(spot, 577 + 98)  # Stop and save
            path = Path(d.wait_for("recorded", since, 40)[1].partition(" ")[2])
            if name == "record-area":
                check("Record, An area", video.probe(path)["size"] == (620, 560), video.probe(path)["size"])
            else:
                right, detail = without_menu(path, 577 if name == "record-all" else 0)
                check(f"{name}: started, looked at and stopped with the menu, which is in none of its pictures", right,
                      f"{detail}; {video.probe(path)['seconds']:.1f} s")
            time.sleep(6)
        check("afterwards the icon is the usual one again", max(d.look().convert("L").crop(
            (ICON[0] - 8, 585, ICON[0] + 8, 601)).getextrema()) > 180)

    def gone(self):
        """Ubuntu's extension switched off and on while the program runs."""
        d = self.d
        self.write()
        shell = Gio.Settings.new("org.gnome.shell")
        names = shell.get_strv("enabled-extensions")
        self.double()
        self.click(3)
        self.click("minimize", 1)
        hidden, since = self.shown() is None, time.monotonic()
        shell.set_strv("enabled-extensions", [])
        Gio.Settings.sync()
        d.wait_for("tray off", since)
        d.wait_for("window shown", since, 12)
        time.sleep(1)
        check("the icons are switched off while the window is in the tray: the window comes back", hidden and self.shown() == 3)
        since = time.monotonic()
        self.click("minimize", 1.2)
        ordinary = self.shown() is None and "window in the tray" not in self.events(since)
        d.app()
        time.sleep(1.8)
        check("without a tray: minimized like any window, and opening the program brings it back", ordinary and self.shown() == 3)
        since = time.monotonic()
        shell.set_strv("enabled-extensions", names)
        Gio.Settings.sync()
        d.wait_for("tray on", since)
        time.sleep(1.5)
        self.click("minimize", 1)
        inside = "window in the tray" in self.events(since)
        self.double()
        check("switched on again: the icon is there and minimizing goes into it", inside and self.shown() == 3)
        self.click("close", 1)
        # The program is there before the top bar takes icons, as after signing in on a slow day.
        shell.set_strv("enabled-extensions", [])
        Gio.Settings.sync()
        d.app("quit")
        time.sleep(1)
        since = time.monotonic()
        d.app("background")
        time.sleep(3)
        late = "tray on" not in self.events(since)
        shell.set_strv("enabled-extensions", names)
        Gio.Settings.sync()
        d.wait_for("tray on", since)
        time.sleep(1.5)
        self.double()
        check("a top bar that comes later gets the icon as well", late and self.shown() == 0)
        self.click("close", 1)

    def quitting(self):
        d, hands = self.d, self.hands
        self.write(after="mark-up")
        since = time.monotonic()
        d.app("monitor", "2")
        d.wait_for("editor", since)
        time.sleep(1.5)
        since = time.monotonic()
        self.menu()
        self.choose("quit")
        d.wait_for("not leaving", since, 5)
        time.sleep(1)
        d.look(d.OUT / "quit-refused.png")
        check("Quit with an unsaved picture: it stays", d.app_running() is not None)
        hands.key("ctrl", "s")  # its window is in front, so it has the keyboard
        d_saved = list(d.PICTURES.glob("*.png"))
        time.sleep(1.5)
        saved = [p for p in d.PICTURES.glob("*.png") if p not in d_saved]
        self.menu()
        self.choose("quit")
        time.sleep(2)
        check("its window came to the front and says why; once it is saved, Quit works", len(saved) == 1 and d.app_running() is None)

    def login(self):
        d = self.d
        self.write()
        file = d.HOME / ".config/autostart/local.screenshutter.ScreenShutter.desktop"
        off = not file.exists()

        def toggle():
            self.menu()
            self.choose("settings")
            time.sleep(1.5)
            self.hands.move(1700, 1400)
            self.hands.scroll(60)
            time.sleep(1)
            d.look(d.OUT / "login.png")
            self.click("login", 1)
        toggle()
        check("“Start when I sign in” is off, and turning it on makes one file", off and file.exists(), file.exists() and file.read_text().splitlines())
        d.app("quit")
        time.sleep(1)
        since = time.monotonic()
        entry = Gio.DesktopAppInfo.new_from_filename(str(file))
        entry.launch([], None)  # what the desktop does when somebody signs in
        d.wait_for("tray on", since, 20)
        time.sleep(2)
        check("started that way: only the icon", self.shown() is None and "window shown" not in self.events(since))
        pid = d.app_running()

        def used():
            values = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            return (int(values[11]) + int(values[12])) / 100
        time.sleep(4)
        start = used()
        time.sleep(20)
        memory = next(l for l in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines() if l.startswith("Pss:")).split()[1]
        check("and no work while it waits", used() - start <= 0.02, f"{(used() - start) * 5:.2f} % of one core, {int(memory) // 1024} MB")
        toggle()
        check("turned off: the file is gone", not file.exists())
        self.click("login", 1)
        there = file.exists()
        self.click("close", 1)
        if d.PACKAGE:  # its own way of removing was tried in a container
            return
        subprocess.run([str(d.HOME / ".local/share/screenshutter/uninstall.sh")], capture_output=True)
        check("uninstalling removes it too", there and not file.exists() and not d.BIN.exists())


if __name__ == "__main__":
    with session.Session() as running:
        try:
            test = Test(running)
            for name in sys.argv[1:] or ("clicks", "menus", "recording", "gone", "quitting", "login"):
                getattr(test, name)()
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
