"""Text and QR codes, the same area again, a box that stays open, giving the picture to other programs, and shots without
flash, all with a real mouse and compared pixel by pixel.

    python3 -B tests/nested/session.py tests/nested/more.py [text] [again] [adjust] [hand] [silent]
"""
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import home
import marking
import session
from gi.repository import Gio
from PIL import Image, ImageChops

RESULTS = home.RESULTS
check = home.check
TESTS = str(Path(__file__).resolve().parent)
LIST = 2310, 1117, 970, 740  # the departures, on the wide monitor
CODE = 3500, 60  # where the QR code is put on the tall one
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qr


class Test:
    def __init__(self, s):
        import driver
        import scene
        self.d, self.s = driver, s
        d = driver
        d.install()
        d.open_up()
        d.allow("")
        d.allow(session.APP_ID)
        folder = d.OUT / "scene"
        scene.make(folder)
        tall = Image.open(folder / "2.png").convert("RGB")
        self.code = qr.picture(qr.ADDRESS, 5)
        tall.paste("white", (0, 0, 1440, 460))
        tall.paste(self.code, (CODE[0] - 3440, CODE[1]))
        tall.save(folder / "2.png")
        self.whole = Image.new("RGB", (4880, 2560))
        self.whole.paste(Image.open(folder / "1.png").convert("RGB"), (0, 577))
        self.whole.paste(tall, (3440, 0))
        s.start([sys.executable, TESTS + "/show.py", str(folder)], "show.log")
        time.sleep(3)
        self.hands = d.Hands()
        self.settings()

    def settings(self, **values):
        refused = self.d.app("quit")
        time.sleep(0.5)
        if self.d.app_running():  # then it would go on with the settings from before
            self.d.look(self.d.OUT / "still-running.png")
            raise RuntimeError(f"the program did not end: {refused}")
        file = self.d.HOME / ".config/screenshutter/settings.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"after": "copy-save", "record_countdown": 0, **values}))

    def paste(self, what="text"):
        time.sleep(0.4)
        for _ in range(2):  # GNOME does not always give a new window the keyboard right after another one opened
            done = subprocess.run([sys.executable, TESTS + "/paste.py", what], capture_output=True, timeout=30)
            time.sleep(0.4)
            if done.stdout:
                break
        if done.stderr and not done.stdout:
            print("     pasting:", done.stderr.decode()[-300:].strip())
        return done.stdout if what == "picture" else done.stdout.decode()

    def events(self, since):
        return [e for w, e in self.d.events() if w >= since]

    def pick(self, what, act, event):
        since = time.monotonic()
        self.d.app(what)
        self.d.wait_for("overlay", since)
        time.sleep(0.3)
        act()
        return self.d.wait_for(event, since)[1]

    def same(self, path, box):
        image = Image.open(path)
        return image.size == (box[2] - box[0], box[3] - box[1]) and image.convert("RGB").tobytes() == self.whole.crop(box).tobytes()

    def saved(self, since):
        return Path(self.d.wait_for("saved", since)[1].partition(" ")[2])

    # ----- the tests

    def text(self):
        d, hands = self.d, self.hands
        Gio.Settings.new("org.gnome.desktop.notifications").set_boolean("show-banners", True)
        Gio.Settings.sync()
        left, top, width, height = LIST
        since = time.monotonic()
        event = self.pick("text", lambda: hands.drag((left, top), (left + width - 1, top + height - 1)), "read")
        picked = d.wait_for("captured", since)[0]
        d.wait_for("text copied", since)
        print("     read in", f"{d.wait_for('read', since)[0] - picked - 0.3:.2f} s with dragging;", event)
        time.sleep(0.8)
        d.look(d.OUT / "text-copied.png")
        pasted = self.paste()
        wanted = ("Next departures", "14:05 Gull Island Pier 2 Boarding", "14:20 Northpoint Pier 5 On time",
                  "14:35 Old Lighthouse Pier 1 On time", "14:50 Seal Bay Pier 3 10 min late")
        lines = [" ".join(line.split()) for line in pasted.splitlines() if line]
        check("dragged over a list: its lines are on the clipboard", all(line in lines for line in wanted), lines)
        check("nothing was saved for that", not list(d.PICTURES.glob("*")))
        since = time.monotonic()
        self.pick("text", lambda: hands.drag((3480, 40), (3800, 380)), "read")
        time.sleep(1.5)
        d.look(d.OUT / "code-found.png")
        check("a QR code is only shown: nothing opened, the clipboard as it was", self.paste() == pasted
              and "text copied True" not in self.events(since), self.events(since))
        self.focus_found()
        hands.key("enter")
        time.sleep(0.6)
        check("Copy in its window copies the address", self.paste() == qr.ADDRESS)
        self.focus_found()
        hands.key("esc")
        time.sleep(0.5)
        since = time.monotonic()
        self.pick("text", lambda: hands.drag((3900, 20), (4300, 200)), "read")
        time.sleep(1)
        d.look(d.OUT / "no-text.png")
        check("an empty place: said so, and the clipboard as it was", "read 0 letters, 0 codes" in self.events(since)
              and self.paste() == qr.ADDRESS)
        data = d.LIB / "screenshutter/data/tessdata/eng.traineddata"
        data.rename(data.with_name("away"))
        d.app("quit")
        time.sleep(0.5)
        since = time.monotonic()
        event = self.pick("text", lambda: hands.drag((left, top), (left + 400, top + 100)), "read")
        time.sleep(1)
        d.look(d.OUT / "text-unavailable.png")
        image = self.pick("area", lambda: hands.key("1"), "saved")
        check("a part is missing: said so, and everything else works", event.endswith("problem") and image)
        data.with_name("away").rename(data)
        d.app("quit")
        time.sleep(1)
        kept = [str(p) for p in d.HOME.rglob("*") if p.is_file() and b"Lighthouse" in p.read_bytes()]
        check("what was read is in no file and no log", not kept and "Lighthouse" not in d.TRACE.read_text(), kept)
        Gio.Settings.new("org.gnome.desktop.notifications").set_boolean("show-banners", False)
        Gio.Settings.sync()

    def focus_found(self):
        """Its window has the keyboard again once the pasting program has gone."""
        time.sleep(0.6)

    def again(self):
        d, hands = self.d, self.hands
        (d.HOME / ".config/screenshutter/areas.json").unlink(missing_ok=True)
        self.settings()
        count = len(list(d.PICTURES.glob("*")))
        since = time.monotonic()
        d.app("again")
        time.sleep(1.5)
        check("again, before anything was picked: nothing is taken", len(list(d.PICTURES.glob("*"))) == count
              and "captured" not in self.events(since))
        d.app()
        time.sleep(2)
        box = 100, 700, 400, 900
        self.pick("area", lambda: hands.drag(box[:2], (box[2] - 1, box[3] - 1)), "saved")
        time.sleep(1.5)
        since = time.monotonic()
        hands.click(*home.place("again"))
        check("the button for it appears in a window that is already open, and takes it", self.same(self.saved(since), box))
        time.sleep(1)
        hands.key("ctrl", "w")
        for box in ((3000, 700, 3801, 1301), (500, 900, 777, 1111)):
            self.pick("area", lambda: hands.drag(box[:2], (box[2] - 1, box[3] - 1)), "saved")
            time.sleep(0.5)
            self.settings()  # it is still known after a restart
            since = time.monotonic()
            d.app("again")
            check("the same area again, to the pixel" + (", over both monitors" if box[2] > 3440 else ""), self.same(self.saved(since), box))
            time.sleep(0.8)
        self.pick("area", lambda: hands.key("enter"), "saved")
        check("Enter on the frozen screen takes it too", self.same(d.newest(), box))
        self.pick("area", lambda: hands.key("2"), "saved")
        time.sleep(0.5)
        since = time.monotonic()
        d.app("again")
        check("a whole monitor in between does not count", self.same(self.saved(since), box))
        time.sleep(0.8)
        import video
        permission = video.Test.__new__(video.Test)
        permission.d, permission.hands = d, hands
        permission.settings()
        permission.share()
        for ask in (("record", "again"), ("record",)):  # the second: Enter on the frozen screen
            path, found = permission.record(*ask[1:], seconds=1.5, act=(lambda: hands.key("enter")) if len(ask) == 1 else None)
            check(f"{' '.join(ask)}: a recording of the same area", found["size"] == (276, 210), video.text(found))
        time.sleep(0.8)
        self.settings()

    def adjust(self):
        d, hands = self.d, self.hands

        def open_box():
            hands.move(500, 900)
            hands.button("left", True)
            hands.move(800, 1000)
            hands.move(1099, 1249)
            hands.hold("ctrl", True)
            hands.button("left", False)
            hands.hold("ctrl", False)
            time.sleep(0.3)

        def pulled():
            open_box()
            for _ in range(3):
                hands.key("right")
            hands.key("up")
            hands.key("shift", "down"), hands.key("shift", "down"), hands.key("shift", "left")
            hands.drag((1102, 1070), (1202, 1070))  # its right side
            hands.drag((503, 899), (453, 849))  # its corner
            hands.drag((800, 1050), (900, 1150))  # the whole of it
            time.sleep(0.2)
            d.look(d.OUT / "adjusting.png")
            hands.click(800, 1100), hands.click(800, 1100)
        self.pick("area", pulled, "saved")
        size = Image.open(d.newest()).size
        # 500..1099 and 900..1249; moved 3, -1; one narrower, two higher; 100 more right; 50 more up left; moved 100, 100
        check("moved, resized with keys and mouse, taken with a double click", self.same(d.newest(), (553, 949, 1302, 1351)), size)
        self.pick("area", lambda: (open_box(), hands.key("enter")), "saved")
        check("Enter takes it", self.same(d.newest(), (500, 900, 1100, 1250)), Image.open(d.newest()).size)
        count, since = len(list(d.PICTURES.glob("*"))), time.monotonic()
        d.app("area")
        d.wait_for("overlay", since)
        time.sleep(0.3)
        open_box()
        hands.key("esc")
        time.sleep(0.3)
        still = "cancelled" not in self.events(since)
        hands.key("esc")
        d.wait_for("cancelled", since)
        check("Esc lets go of the box first, then of the screen", still and len(list(d.PICTURES.glob("*"))) == count)
        time.sleep(0.8)
        self.pick("area", lambda: hands.drag((500, 900), (1099, 1249)), "saved")
        check("without the key: let go and it is done, as before", self.same(d.newest(), (500, 900, 1100, 1250)))

    def hand(self):
        d, hands = self.d, self.hands
        left, top, width, height = LIST
        self.pick("area", lambda: hands.drag((left, top), (left + width - 1, top + height - 1)), "saved")
        first = d.newest()
        time.sleep(0.6)
        hands.move(1700, 1900)
        d.app()
        time.sleep(2.5)
        note = d.OUT / "dropped.txt"
        note.unlink(missing_ok=True)
        taker = self.s.start([sys.executable, TESTS + "/show.py", "taking", str(note)], "taking.log")
        time.sleep(2)
        recent = home.place("recent")
        hands.click(*recent, "right")
        time.sleep(0.7)
        d.look(d.OUT / "recent-menu.png")
        hands.click(*d.spot("Copy file", home.CORNER))
        time.sleep(0.5)
        got = self.paste("files")
        check("right click on a recent picture, Copy file", got == str(first), got)
        hands.click(*recent, "right")
        time.sleep(0.7)
        hands.click(*d.spot("Copy path", home.CORNER))
        time.sleep(0.5)
        check("and Copy path", self.paste() == str(first), self.paste())

        def dropped():
            time.sleep(0.8)
            return note.read_text().splitlines() if note.exists() else []
        hands.drag(recent, (recent[0] + 60, recent[1] - 60), (3700, 1000), (4000, 1200), steps=10)
        check("a recent picture dragged into another program", dropped() == [str(first)], dropped())
        hands.click(*recent)
        time.sleep(1.2)
        d.look(d.OUT / "viewer.png")
        for name, wanted, what in (("Copy file", str(first), "files"), ("Copy path", str(first), "text"),
                                   ("Copy text", "Next departures", "text")):
            hands.click(*home.place("more to copy"))
            time.sleep(0.6)
            hands.click(*d.spot(name, home.CORNER))
            time.sleep(1.8 if name == "Copy text" else 0.5)
            got = self.paste(what)
            check(f"in the dialog: {name}", got == wanted or name == "Copy text" and got.startswith(wanted), got[:80])
        hands.drag(home.place("picture"), (3700, 1000), (4000, 1200), steps=10)
        check("dragged out of the dialog", dropped() == [str(first)] * 2, len(dropped()))
        hands.key("esc")
        time.sleep(0.5)
        hands.key("ctrl", "w")
        taker.terminate()
        time.sleep(1)

        # The editor, with a picture that is in no file yet.
        self.settings(after="mark-up")
        count, since = len(list(d.PICTURES.glob("*"))), time.monotonic()
        d.app("area")
        d.wait_for("overlay", since)
        time.sleep(0.3)
        hands.drag((left, top), (left + width - 1, top + height - 1))
        d.wait_for("editor", since)
        time.sleep(1.5)
        place = marking.find(d.look().convert("RGB"), self.whole.crop((left, top, left + width, top + height)), (left, top))

        def at(name):
            return d.spot({"grip": "Drag this into a chat, a mail or a folder. The picture is saved for that"}.get(name, name), place)

        def copy(name):
            hands.click(*at("More to copy"))
            time.sleep(0.6)
            hands.click(*at(name))
        hands.key("x")
        hands.drag((place[0] + 30, place[1] + 200), (place[0] + 400, place[1] + 265))
        copy("Copy text")
        time.sleep(2)
        d.look(d.OUT / "editor-text.png")
        words = self.paste()
        check("editor: Text reads what is shown, without what is hidden", "Lighthouse" in words and "Northpoint" not in words
              and "14:20" not in words and len(list(d.PICTURES.glob("*"))) == count, words[:60])
        taker = self.s.start([sys.executable, TESTS + "/show.py", "taking", str(note)], "taking.log")
        time.sleep(1.5)
        lines = len(dropped())
        hands.drag(at("grip"), (at("grip")[0] - 40, at("grip")[1] + 60), (at("grip")[0] - 200, 700), steps=8)  # over nothing that takes it
        time.sleep(1.5)
        check("dragged out and let go over nothing: no file is left behind", len(list(d.PICTURES.glob("*"))) == count
              and len(dropped()) == lines, len(list(d.PICTURES.glob("*"))) - count)
        hands.drag(at("grip"), (at("grip")[0] + 40, at("grip")[1] + 60), (3700, 1000), (4000, 1200), steps=10, release=False)
        time.sleep(0.4)
        d.look(d.OUT / "dragging-out.png")
        hands.button("left", False)
        got = dropped()
        new = [str(p) for p in d.PICTURES.glob("*")]
        check("dragged into another program: saved first, and that file arrives", len(got) == lines + 1 and len(new) == count + 1
              and got[-1] in new, got[-1:])
        shown = Image.open(got[-1]).convert("RGB")
        check("with the hidden place hidden", len(set(shown.crop((35, 205, 395, 260)).get_flattened_data())) < 60)
        copy("Copy file")
        time.sleep(0.6)
        check("Copy file now takes the same file, no second one", self.paste("files") == got[-1] and len(list(d.PICTURES.glob("*"))) == count + 1)
        copy("Copy path")
        time.sleep(0.6)
        check("Copy path", self.paste() == got[-1])
        hands.key("ctrl", "w")
        time.sleep(1)
        taker.terminate()
        check("saved, so closing asks nothing", self.d.look().convert("RGB").getpixel((place[0] + 500, place[1] - 60))
              == self.whole.getpixel((place[0] + 500, place[1] - 60)))
        self.settings()

    def silent(self):
        import video
        d, hands = self.d, self.hands
        self.settings(silent=True)
        hands.move(1700, 1900)
        since = time.monotonic()
        d.app("monitor", "1")
        first = self.saved(since)
        check("without the permission: taken the usual way", self.same(first, (0, 577, 3440, 2017)))
        self.settings()
        permission = video.Test.__new__(video.Test)
        permission.d, permission.hands = d, hands
        permission.share()
        time.sleep(1)
        whole = (0, 0, 4880, 2560)

        def timed(number):
            times = []
            for _ in range(number):
                time.sleep(0.6)
                since = time.monotonic()
                d.app("area", wait=False)
                times.append(d.wait_for("overlay", since)[0] - since)
                time.sleep(0.3)
                hands.key("esc")
                d.wait_for("cancelled", since)
            return times
        usual = timed(6)
        self.settings(silent=True)
        d.app("background")
        time.sleep(2)
        since = time.monotonic()
        quiet = timed(6)
        events = self.events(since)
        print("     to the frozen screen, usual:", " ".join(f"{t:.2f}" for t in usual), " silent:", " ".join(f"{t:.2f}" for t in quiet))
        check("silent, and about as fast", not any(e.startswith("not silent") for e in events) and sorted(quiet)[3] < sorted(usual)[3] + 0.15)
        for what, box in ((("all",), whole), (("monitor", "1"), (0, 577, 3440, 2017)), (("monitor", "2"), (3440, 0, 4880, 2560))):
            since = time.monotonic()
            d.app(*what)
            path = self.saved(since)
            change = ImageChops.difference(Image.open(path).convert("RGB"), self.whole.crop(box)).getbbox()
            check(f"silent, {' '.join(what)}: right to the pixel, without the pointer", self.same(path, box)
                  and not any(e.startswith("not silent") for e in self.events(since)), change or "")
            time.sleep(0.5)
        d.app()
        time.sleep(2)
        since = time.monotonic()
        hands.click(*home.place("all"))
        path = self.saved(since)
        check("silent, from the window: the window itself is not in the picture", self.same(path, whole))
        time.sleep(1.5)
        hands.key("ctrl", "w")
        time.sleep(0.5)
        hands.move(1700, 1900)
        pid = d.app_running()
        numbers = []
        for _ in range(12):
            since = time.monotonic()
            d.app("monitor", "1")
            self.saved(since)
            time.sleep(0.4)
            numbers.append(len(os.listdir(f"/proc/{pid}/fd")))
        check("nothing stays open after a shot", numbers[-1] <= numbers[1] + 1, numbers)
        hands.move(1700, 1900)
        self.settings(silent=True, shot_pointer=True)
        d.app("background")
        time.sleep(1.5)
        since = time.monotonic()
        d.app("all")
        path = self.saved(since)
        change = ImageChops.difference(Image.open(path).convert("RGB"), self.whole).getbbox()
        check("with the pointer, when that is wished", change and change[0] >= 1660 and change[2] <= 1760 and change[1] >= 1860
              and change[3] <= 1960, change)
        done = subprocess.run([str(d.BIN), "silent-check"], capture_output=True, text=True, timeout=60)
        print("     " + done.stdout.strip().replace("\n", "\n     "))
        check("silent-check: five times right, and no picture kept", done.returncode == 0)
        # The remembered permission is gone, as after "Ask me again" or when another monitor is plugged in.
        (d.HOME / ".config/screenshutter/share-token").write_text("not-a-real-token")
        self.settings(silent=True)
        since = time.monotonic()
        d.app("monitor", "2")
        path = self.saved(since)
        took = time.monotonic() - since
        check("the permission is gone: taken the usual way by itself", self.same(path, (3440, 0, 4880, 2560)), f"after {took:.1f} s")
        time.sleep(1.5)  # GNOME takes one picture at a time
        d.look(d.OUT / "after-lost-permission.png")
        self.settings()


if __name__ == "__main__":
    with session.Session() as running:
        try:
            test = Test(running)
            for name in sys.argv[1:] or ("text", "again", "adjust", "hand", "silent"):
                getattr(test, name)()
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
