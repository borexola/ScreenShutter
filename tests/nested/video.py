"""Recordings in the private session, of windows with known colours and a counter, checked in the finished file.

    python3 -B tests/nested/session.py tests/nested/video.py [name of one test]
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import session
from PIL import Image

RESULTS = []
TESTS = str(Path(__file__).resolve().parent)
RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)
WIDE, TALL, BLACK = (0x20, 0x40, 0x60), (0x60, 0x20, 0x40), (0, 0, 0)


def check(name, right, detail=""):
    RESULTS.append(bool(right))
    print(f"{'ok  ' if right else 'FAIL'} {name}{'   ' + str(detail) if detail != '' else ''}", flush=True)


def probe(path):
    data = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_streams", "-show_format", "-of", "json", str(path)],
                                     capture_output=True, text=True).stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    sound = [s for s in streams if s["codec_type"] == "audio"]
    rate = video.get("avg_frame_rate", "0/1").split("/")
    return {"size": (video.get("width"), video.get("height")), "codec": video.get("codec_name"), "sound": len(sound),
            "seconds": float(data.get("format", {}).get("duration", 0)), "fps": int(rate[0]) / max(1, int(rate[1])),
            "frames": int(video.get("nb_read_packets", 0)), "megabytes": path.stat().st_size / 1e6}


def frame(path, seconds):
    size = probe(path)["size"]
    # The colours are said to ffmpeg: it does not look at what the file itself says about them.
    data = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(path), "-frames:v", "1",
                           "-vf", "scale=in_color_matrix=bt709:in_range=tv", "-f", "rawvideo",
                           "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return Image.frombytes("RGB", size, data)


def near(pixel, wanted, room=14):
    return all(abs(a - b) <= room for a, b in zip(pixel, wanted))


def counter(image, x=0, y=0):
    """The binary number in the picture. It counts 60 per second."""
    return sum(1 << bit for bit in range(16) if image.getpixel((x + 200 + bit * 40 + 20, y + 220))[0] > 128)


def text(found):
    return "{0[0]} × {0[1]}, {codec}, {seconds:.2f} s, {fps:.2f} fps, {frames} frames, {megabytes:.1f} MB".format(found["size"], **found)


class Test:
    def __init__(self, s):
        import driver
        self.s, self.d = s, driver
        d = driver
        d.install()
        d.allow("")
        d.allow(session.APP_ID)
        s.start([sys.executable, TESTS + "/show.py", "moving"], "show.log")
        time.sleep(3)
        self.hands = d.Hands()
        self.settings(record_countdown=0)
        self.share()

    def settings(self, **values):
        self.d.app("quit")
        time.sleep(0.8)
        folder = self.d.HOME / ".config/screenshutter"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "settings.json").write_text(json.dumps({"record_countdown": 0, **values}))

    def share(self):
        """The first time: our explanation, then GNOME's question, answered with the mouse."""
        d, hands, since = self.d, self.hands, time.monotonic()
        hands.move(1700, 900)  # windows open on the monitor with the pointer
        d.app("record", "monitor", "1")
        d.wait_for("recorder asking", since)
        time.sleep(8)  # GStreamer looks through its parts for the first time
        d.look(d.OUT / "recording-ask-1.png")
        hands.key("enter")
        time.sleep(3)
        for place in ((1640, 1384), (1909, 1378)):
            hands.click(*place)
            time.sleep(0.4)
        d.look(d.OUT / "recording-ask-2.png")
        hands.click(2005, 1085)
        d.wait_for("recorder recording", since)
        time.sleep(1)
        d.app("record", "stop")
        path = self.saved(since)
        check("first recording, after GNOME's question", probe(path)["size"] == (3440, 1440), text(probe(path)))
        token = d.HOME / ".config/screenshutter/share-token"
        check("the permission is remembered in a file only the owner can read", token.exists() and token.stat().st_mode & 0o777 == 0o600)

    def saved(self, since):
        return Path(self.d.wait_for("recorded", since, 60)[1].partition(" ")[2])

    def record(self, *what, seconds=3.0, during=None, act=None, stop=("record", "stop")):
        d, since = self.d, time.monotonic()
        d.app("record", *what)
        if act:
            d.wait_for("overlay", since)
            time.sleep(0.3)
            act()
        started = d.wait_for("recorder recording", since, 30)[0]
        self.started, self.pid = started, d.app_running()
        if during:
            during()
        time.sleep(max(0, started + seconds - time.monotonic()))
        if stop:
            d.app(*stop)
        path = self.saved(since)
        return path, probe(path)

    # ----- the tests

    def sizes(self):
        path, found = self.record("monitor", "1")
        image = frame(path, 1)
        check("the wide monitor", found["size"] == (3440, 1440) and 2.6 < found["seconds"] < 3.5 and abs(found["fps"] - 30) < 0.5, text(found))
        check("  its corners are in the corners", [near(image.getpixel(p), c) for p, c in (
            ((50, 50), RED), ((3390, 50), GREEN), ((50, 1390), BLUE), ((3390, 1390), YELLOW), ((1700, 1300), WIDE))].count(True) == 5)
        ahead = counter(frame(path, 2)) - counter(image)
        check("  one second in the file is one second on the screen", abs(ahead - 60) <= 4, f"{ahead} steps of 1/60 s")
        path, found = self.record("monitor", "2")
        image = frame(path, 1)
        check("the turned monitor stands upright", found["size"] == (1440, 2560) and [near(image.getpixel(p), c) for p, c in (
            ((50, 50), RED), ((1390, 50), GREEN), ((50, 2510), BLUE), ((1390, 2510), YELLOW), ((700, 2200), TALL))].count(True) == 5, text(found))
        path, found = self.record("all")
        image = frame(path, 1)
        check("all monitors, in their real places", found["size"] == (4880, 2560) and [near(image.getpixel(p), c) for p, c in (
            ((50, 627), RED), ((3390, 1967), YELLOW), ((3490, 50), RED), ((4830, 2510), YELLOW), ((100, 100), BLACK), ((100, 2400), BLACK))].count(True) == 6, text(found))
        check("  both monitors are at the same moment", abs(counter(image, 0, 577) - counter(image, 3440, 0)) <= 4,
              f"{counter(image, 0, 577)} and {counter(image, 3440, 0)}")

    def areas(self):
        # The edge between red and the ground colour is at 100, 100 on each monitor.
        path, found = self.record("area", act=lambda: self.hands.drag((40, 637), (740, 1037)))  # 701 x 401
        image = frame(path, 1)
        check("an area with odd size loses at most one row and column", found["size"] == (700, 400), text(found))
        check("  exactly the right place", near(image.getpixel((58, 38)), RED, 30) and near(image.getpixel((61, 41)), WIDE, 30)
              and near(image.getpixel((58, 41)), WIDE, 30), [image.getpixel(p) for p in ((58, 38), (61, 41))])
        path, found = self.record("area", act=lambda: self.hands.drag((3240, 876), (3300, 700), (3700, 700), (3839, 477)))
        image = frame(path, 1)
        check("an area over both, with an empty corner", found["size"] == (600, 400) and [near(image.getpixel(p), c, 30) for p, c in (
            ((150, 102), GREEN), ((50, 150), WIDE), ((300, 50), TALL), ((50, 50), BLACK), ((197, 97), BLACK), ((203, 97), TALL))].count(True) == 6, text(found))
        path, found = self.record("area", act=lambda: self.hands.drag((500, 700), (539, 739)))
        check("a very small area", found["size"] == (40, 40) and abs(found["fps"] - 30) < 0.5, text(found))
        path, found = self.record(act=lambda: self.hands.key("2"))
        check("picking a monitor on the screen, with its key", found["size"] == (1440, 2560), text(found))

    def pauses(self):
        def during():
            time.sleep(1.5)
            self.d.app("record", "pause")
            time.sleep(2)
            self.d.app("record", "pause")
        path, found = self.record("monitor", "1", seconds=5, during=during)
        check("a pause is not in the file", 2.6 < found["seconds"] < 3.5, text(found))
        steps = [counter(frame(path, t / 10)) for t in range(2, 28, 2)]
        jumps = [b - a for a, b in zip(steps, steps[1:])]
        check("  it is one clean cut", sum(j > 60 for j in jumps) == 1 and all(6 <= j <= 18 for j in jumps if j <= 60), jumps)
        path, found = self.record("monitor", "1", seconds=1.5, stop=("shot",))
        check("the shortcut key stops it", found["frames"] > 30, text(found))

    def smooth(self):
        self.settings(record_fps=60)
        for what in (("monitor", "1"), ("all",)):
            def during():
                time.sleep(1)
                before, start = cpu(self.pid), time.monotonic()
                time.sleep(4)
                self.load = (cpu(self.pid) - before) / (time.monotonic() - start) * 100
            path, found = self.record(*what, seconds=6, during=during)
            steps = [counter(frame(path, 2 + n / 60), 0, 577 if what == ("all",) else 0) for n in range(10)]
            check(f"60 pictures a second, {' '.join(what)}", abs(found["fps"] - 60) < 1 and abs(found["seconds"] - 6) < 0.6,
                  f"{text(found)}; {self.load:.0f} % of one core; counter {steps}")
        self.settings()

    def sound(self):
        for name, target, settings in (("the computer", "test-speaker", {"record_computer": True}),
                                       ("the microphone", "test-microphone", {"record_microphone": True})):
            self.settings(**settings)
            tone = self.s.start(["gst-launch-1.0", "audiotestsrc", "freq=1000", "volume=0.25", "!", "audio/x-raw,rate=48000,channels=2", "!",
                                 "pipewiresink", f"target-object={target}"], "tone.log")
            path, found = self.record("monitor", "2", seconds=4)
            tone.terminate()
            loud, pitch = listen(path)
            check(f"sound of {name}", found["sound"] == 1 and -20 < loud < -9 and abs(pitch - 1000) < 12, f"{loud:.1f} dB, {pitch:.0f} Hz; {text(found)}")
        self.settings(record_computer=True)
        path, found = self.record("monitor", "2", seconds=3)
        check("silence stays as long as the picture", found["sound"] == 1 and found["seconds"] > 2.6 and listen(path)[0] < -80, text(found))
        self.settings()
        path, found = self.record("monitor", "2", seconds=2)
        check("without sound there is none in the file", found["sound"] == 0)

    def sound_often(self):
        """Starting and stopping with sound, many times: nothing may depend on what happens to come first."""
        for number in range(int(os.environ.get('TIMES', 12))):
            self.settings(record_computer=True, record_microphone=number % 2 == 1)
            path, found = self.record("monitor", "1" if number % 3 else "2", seconds=(0.3, 1, 2)[number % 3])
            check(f"with sound, number {number + 1}", path.suffix == ".mp4" and found["sound"] == 1 and found["frames"] > 5, text(found))

    def broken(self):
        d, since = self.d, time.monotonic()
        d.app("record", "monitor", "1")
        d.wait_for("recorder recording", since)
        time.sleep(4)
        os.kill(d.app_running(), signal.SIGKILL)
        time.sleep(1)
        raw = d.newest(d.VIDEOS, "*.mkv")
        found = probe(raw)
        image = frame(raw, 2)
        check("killed in the middle: the raw file plays", found["frames"] > 90 and near(image.getpixel((50, 50)), RED), text(found))
        since = time.monotonic()
        d.app("record", "monitor", "9")  # anything that starts the program
        path = self.saved(since)
        found = probe(path)
        check("the next start makes an MP4 of it", path.suffix == ".mp4" and not raw.exists() and found["seconds"] > 2.8, text(found))

        def during():
            time.sleep(2)
            self.unplugged = time.monotonic()
            session.Session.arrange([dict(session.LAYOUT[0], y=0)])
        path, found = self.record("monitor", "2", seconds=6, during=during, stop=None)
        check("the monitor goes away: what there is is saved", found["size"] == (1440, 2560) and found["seconds"] > 1.5, text(found))
        session.Session.arrange(session.LAYOUT)
        time.sleep(1.5)
        path, found = self.record("monitor", "2", seconds=2)
        check("and after it is back it can be recorded again", found["size"] == (1440, 2560), text(found))

    def together(self):
        """Both monitors, many moments: are they always at the same one?"""
        for number in range(int(os.environ.get("TIMES", 4))):
            path, found = self.record("all", seconds=3)
            apart = [counter(image, 0, 577) - counter(image, 3440, 0) for image in (frame(path, t / 4) for t in range(1, 12))]
            check("both monitors at the same moment", max(map(abs, apart)) <= 4, f"{apart}; {text(found)}")

    def full(self):
        """Writing fails in the middle, as on a full disk."""
        def during():
            time.sleep(2)
            size = self.d.newest(self.d.VIDEOS, "*.mkv").stat().st_size
            subprocess.run(["prlimit", "--pid", str(self.pid), f"--fsize={size + 20000}"], check=True)
        path, found = self.record("monitor", "1", seconds=9, during=during, stop=None)
        check("writing fails: it stops by itself and what was written plays", found["frames"] > 50 and near(frame(path, 1).getpixel((50, 50)), RED),
              f"{path.suffix}, {text(found)}")
        self.settings()

    def tray(self):
        """The sign in the top bar, its menu, and stopping from there."""
        def during():
            time.sleep(1.5)
            self.d.look(self.d.OUT / "tray-1.png")
            self.d.app("record", "pause")
            time.sleep(1)
            self.d.look(self.d.OUT / "tray-2.png")
            self.d.app("record", "pause")
        self.record("monitor", "2", seconds=3, during=during)

    # ----- with the main window: the timer, playing in the dialog, installing meanwhile

    def _click(self, name, pause=0.5):
        import home
        x, y = home.PLACES[name]
        self.hands.click(home.CORNER[0] + x, home.CORNER[1] + y)
        time.sleep(pause)

    def _window(self):
        self.hands.move(1700, 1900)
        self.d.app()
        time.sleep(1.8)

    def timer(self):
        """The timer takes the place of a recording's own countdown; they are never added."""
        d = self.d

        def counted(since, ask):
            ask()
            start = d.wait_for("recorder recording", since, 30)[0]
            before = [when for when, event in d.events() if when >= since and event == "recorder countdown"]
            time.sleep(1)
            d.app("record", "stop")
            self.saved(since)
            time.sleep(1.2)
            return start - before[0] if before else 0.0
        for timer, own, wanted in ((5, 3, 5), (0, 3, 3), (3, 0, 3), (3, 10, 3)):
            self.settings(record_countdown=own)
            self._window()
            self._click(timer)
            spent = counted(time.monotonic(), lambda: d.app("record", "monitor", "2"))
            check(f"timer {timer or 'Off'}, count down first {own}: it counts {wanted}", wanted - 0.4 < spent < wanted + 0.9, f"{spent:.2f} s")
        since = time.monotonic()

        def pick():
            self._click("record", 0)
            self.asked = d.wait_for("overlay", since)[0] - since
            time.sleep(0.4)
            self.hands.key("2")
        spent = counted(since, pick)
        check("Record in the window: choose at once, then the timer", self.asked < 2 and 2.6 < spent < 3.9, f"{self.asked:.2f} s, {spent:.2f} s")
        since = time.monotonic()

        def switch():
            d.app("area")
            self.asked = d.wait_for("overlay", since)[0] - since
            time.sleep(0.4)
            self.hands.key("r")
            time.sleep(0.3)
            self.hands.key("2")
        spent = counted(since, switch)
        check("a shot that waited and then becomes a recording does not wait twice", 2.9 < self.asked < 4.9 and spent < 1.2,
              f"{self.asked:.2f} s, {spent:.2f} s")
        self.hands.key("ctrl", "w")
        time.sleep(0.5)
        self.settings()

    def playing(self):
        """A recording in the dialog with the recent ones."""
        d, hands, area = self.d, self.hands, (1500, 1000, 1950, 1580)
        self.settings(record_computer=True)
        path, found = self.record("monitor", "2", seconds=5)
        self.record("all", seconds=2)
        self._window()
        since = time.monotonic()
        self._click("recent", 0)
        event = d.wait_for("viewer Recording", since, 20)[1]
        time.sleep(1)
        colour = d.look(d.OUT / "playing-all.png").getpixel((1400, 1250))
        check("the colours are those of the screen", near(colour, WIDE, 4), colour)
        check("a recording of all monitors opens in the dialog", event.endswith("4880x2560"), event)
        since = time.monotonic()
        hands.key("right")
        event = d.wait_for("viewer Recording", since, 20)[1]
        time.sleep(1)
        d.look(d.OUT / "playing-1.png")
        check("the next one, at rest", event == f"viewer {path.name} 1440x2560"
              and not [e for w, e in d.events() if w > since and "playing" in e], event)
        since = time.monotonic()
        hands.key("space")
        started = d.wait_for("viewer playing", since)[0]
        shots = [d.look().crop(area) for _ in range(3)]
        d.look(d.OUT / "playing-2.png")
        check("Space plays it: the picture moves", len({s.tobytes() for s in shots}) == 3)
        ended = d.wait_for("viewer paused", started, 20)[0] - started
        check("it plays in real time to its end", abs(ended - found["seconds"]) < 1.2, f"{ended:.2f} s of {found['seconds']:.2f} s")
        time.sleep(0.4)
        d.look(d.OUT / "playing-3.png")
        since = time.monotonic()
        hands.key("space")
        d.wait_for("viewer playing", since)
        time.sleep(1)
        hands.key("space")
        d.wait_for("viewer paused", since)
        time.sleep(0.4)
        still = [d.look().crop(area).tobytes() for _ in range(2)]
        check("again from the start, and Space pauses it", still[0] == still[1])
        hands.click(1195 + 640, 840 + 786)
        time.sleep(1)
        after = d.look(d.OUT / "playing-4.png")
        check("a click on the line jumps", still[1] != after.crop(area).tobytes())
        since = time.monotonic()
        hands.key("space")
        d.wait_for("viewer playing", since)
        hands.key("esc")
        d.wait_for("viewer closed", since)
        time.sleep(4)  # it tidies up its memory first
        pid = d.app_running()
        start = cpu(pid)
        time.sleep(8)
        spent = cpu(pid) - start
        check("closed while playing: nothing goes on", spent < 0.05, f"{spent:.2f} s of work in 8 s")

        damaged = d.VIDEOS / "Recording 2026-12-28 23-59-59.mp4"
        damaged.write_bytes(path.read_bytes()[:20000])
        hands.key("ctrl", "w")
        time.sleep(0.5)
        self._window()
        since = time.monotonic()
        self._click("recent", 0)
        event = d.wait_for("viewer", since, 40)[1]
        time.sleep(0.6)
        d.look(d.OUT / "playing-damaged.png")
        check("a damaged recording is said to be damaged", event.startswith("viewer trouble"), event)
        since = time.monotonic()
        self._click("bin of a recording", 0)
        d.wait_for("viewer binned", since)
        check("and can go to the bin", not damaged.exists() and (d.HOME / ".local/share/Trash/files" / damaged.name).exists())
        hands.key("esc")
        time.sleep(0.6)
        hands.key("ctrl", "w")
        self.settings()

    def without_player(self):
        """On a computer without GStreamer's part for GTK: a still picture with a button for the usual player."""
        d, code = self.d, self.d.HOME / ".local/share/screenshutter/lib/screenshutter/video.py"
        whole = code.read_text()
        code.write_text(whole.replace('"gtk4paintablesink"', '"not-there"'))
        self.record("monitor", "2", seconds=2)
        self.settings()
        self._window()
        since = time.monotonic()
        self._click("recent", 0)
        event = d.wait_for("viewer", since, 40)[1]
        time.sleep(0.8)
        image = d.look(d.OUT / "without-player.png")
        check("without the player: a still picture and the button", event.endswith("1440x2560")
              and image.getpixel((1195 + 525 - 30, 840 + 464))[2] > 180, event)
        code.write_text(whole)
        self.hands.key("esc")
        self.settings()

    def installing(self):
        d, since = self.d, time.monotonic()
        d.app("record", "monitor", "1")
        d.wait_for("recorder recording", since)
        time.sleep(1.5)
        done = subprocess.run([str(d.PROJECT / "install.sh")], capture_output=True, text=True)
        check("install.sh says no during a recording", done.returncode == 1 and "recording is running" in done.stderr, done.stderr.strip())
        time.sleep(1)
        d.app("record", "stop")
        found = probe(self.saved(since))
        check("and the recording is whole", 2.3 < found["seconds"] < 5, text(found))

    def order(self):
        left = sorted(p.name for p in self.d.VIDEOS.iterdir())
        check("only finished MP4 files, no names used twice", all(n.endswith(".mp4") for n in left),
              f"{len(left)} {[n for n in left if not n.endswith('.mp4')]}")
        check("the note about a running recording is gone", not (self.d.HOME / ".local/state/screenshutter/recording.json").exists())


def cpu(pid):
    values = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(values[11]) + int(values[12])) / 100


def listen(path):
    """(loudness in dB, pitch in Hz) of the sound in the file, from its second second."""
    data = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-t", "1", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "48000", "-"],
                          capture_output=True).stdout
    import array
    import math
    values = array.array("h", data)
    if not values:
        return -200, 0
    loud = math.sqrt(sum(v * v for v in values) / len(values)) / 32768
    up = sum(a < 0 <= b for a, b in zip(values, values[1:]))
    return 20 * math.log10(max(loud, 1e-9)), up * 48000 / len(values)


if __name__ == "__main__":
    with session.Session() as running:
        test = None
        try:
            test = Test(running)
            for name in sys.argv[1:] or ("sizes", "areas", "pauses", "smooth", "sound", "broken", "order"):
                getattr(test, name)()
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
            if test:
                test.d.look(test.d.OUT / "wrong.png")
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
