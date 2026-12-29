"""What must never happen, in the private session: a picture of the whole desktop left behind, GNOME's question in a silent
shot, a recording that starts unseen, a file that fetches something or freezes the program, memory that stays.

    python3 -B tests/nested/session.py tests/nested/safe.py [leave] [messages] [revoked] [outside] [files] [codes] [memory_of_recordings] [memory_of_windows] [memory_of_shots] [killed]
"""
import http.server
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import home
import more
import session
import video
from gi.repository import Gio, GLib
from PIL import Image

RESULTS, check = home.RESULTS, home.check
# Added to the installed copy: on a signal the program counts what is in its memory.
PROBE = """
import collections, json, signal
class _Used(ctypes.Structure):
    _fields_ = [(name, ctypes.c_size_t) for name in "arena ordblks smblks hblks hblkhd usmblks fsmblks uordblks fordblks keepcost".split()]
_made = []  # every widget class of ours, also those that only GTK still holds
def _follow():
    from . import asking, editor, found, viewer, window
    for kind in (asking.Explain, editor.Editor, editor.Canvas, found.Found, overlay.Pane, overlay.Bar, viewer.Viewer, viewer.Shown, window.MainWindow):
        def begin(self, *args, _begin=kind.__init__, **more):
            _begin(self, *args, **more)
            _made.append((type(self).__name__, self.weak_ref()))
        kind.__init__ = begin
GLib.idle_add(_follow)
def _count():
    gc.collect()
    look = ctypes.CDLL(None).mallinfo2
    look.restype = _Used
    used = look()
    with open(FILE + ".new", "w") as file:
        json.dump([(used.uordblks + used.hblkhd) / 1000, collections.Counter(type(o).__module__ + "." + type(o).__qualname__ for o in gc.get_objects())
                   + collections.Counter("GTK " + name for name, known in _made if known() is not None)], file)
    os.rename(FILE + ".new", FILE)
    return True
GLib.unix_signal_add(0, signal.SIGUSR1, _count)
"""
STORE = "org.freedesktop.impl.portal.PermissionStore"


class Test(more.Test):
    def permission(self):
        """GNOME's question for the screen, answered with the mouse."""
        one = video.Test.__new__(video.Test)
        one.d, one.hands = self.d, self.hands
        one.share()
        time.sleep(1)
        return one

    def banners(self, on):
        Gio.Settings.new("org.gnome.desktop.notifications").set_boolean("show-banners", on)
        Gio.Settings.sync()

    def leave(self):
        d, left = self.d, []
        for wait in (0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.45):
            d.app("background")
            time.sleep(1.2)
            d.app("monitor", "1", wait=False)
            time.sleep(wait + 0.05)
            before = time.monotonic()
            subprocess.run([str(d.BIN), "quit"], capture_output=True, timeout=30)
            took = time.monotonic() - before
            time.sleep(1.5)
            found = [p.name for p in (d.HOME / "Pictures").glob("Screenshot*.png")]
            for name in found:
                (d.HOME / "Pictures" / name).unlink()
            left.append((wait, len(found), round(took, 1)))
        check("ended right after asking for a shot: no picture of the desktop stays", not any(n for _, n, _ in left)
              and max(t for _, _, t in left) < 4, left)
        self.settings()

    def killed(self):
        """The last one: GNOME's own part for sharing crashes when a program is killed at that moment, until the next sign-in."""
        d = self.d
        self.settings()
        d.app("background")
        time.sleep(1.2)
        since = time.monotonic()
        d.app("monitor", "1", wait=False)
        d.wait_for("captured", since)
        os.kill(d.app_running(), 9)
        time.sleep(1.5)
        stayed = list((d.HOME / "Pictures").glob("Screenshot*.png"))
        since = time.monotonic()
        d.app("background")
        told = False
        try:
            told = bool(d.wait_for("left behind", since, 6))
        except TimeoutError:
            pass
        check("killed in that moment: the next start tells about the picture, and leaves it alone", stayed and told
              and stayed[0].exists(), [p.name for p in stayed])
        for path in stayed:
            path.unlink()
        self.settings(silent=False)
        d.app("record", "monitor", "1")
        d.wait_for("recorder asking", since)
        time.sleep(8)
        self.hands.key("enter")
        time.sleep(2)
        self.settings()

    def messages(self):
        d = self.d
        self.banners(True)
        (d.HOME / ".config/screenshutter/settings.json").write_text('{"after": "copy"}')
        since = time.monotonic()
        d.app("monitor", "1")
        d.wait_for("copied", since)
        time.sleep(2)
        d.look(d.OUT / "message.png")
        self.settings()
        time.sleep(1)
        kept = [p for p in (d.HOME / ".local/share/gnome-shell").rglob("*") if p.is_file()]
        pictures = [(p.name, p.stat().st_size) for p in kept if b"\x89PNG" in p.read_bytes() or p.stat().st_size > 20000]
        check("GNOME has no picture of the shot on the disk", not pictures, pictures or [p.name for p in kept])
        self.banners(False)

    def revoked(self):
        d = self.d
        self.settings()
        self.permission()
        self.settings(silent=True)
        d.app("background")
        time.sleep(2)
        whole = (0, 0, 4880, 2560)
        since = time.monotonic()
        d.app("all")
        check("silent, while GNOME knows the permission", self.same(self.saved(since), whole) and not any(
            e.startswith("not silent") for e in self.events(since)))
        time.sleep(7)
        table = d.call(STORE, "/" + STORE.replace(".", "/"), STORE, "List", GLib.Variant("(s)", ("screencast",)))[0]
        for ident in table:
            d.call(STORE, "/" + STORE.replace(".", "/"), STORE, "Delete", GLib.Variant("(ss)", ("screencast", ident)))
        since = time.monotonic()
        d.app("all")
        path = self.saved(since)
        Image.open(path).save(d.OUT / "revoked-shot.png")
        check("taken away in GNOME's settings: its question is not in the picture", table and self.same(path, whole),
              [e for e in self.events(since) if e.startswith("not silent")])
        time.sleep(1.5)
        d.look(d.OUT / "revoked-after.png")
        check("and the question is gone from the screen", not (d.HOME / ".config/screenshutter/share-token").exists())
        time.sleep(7)
        since = time.monotonic()
        d.app("all")
        path = self.saved(since)
        check("the next one is taken the usual way", self.same(path, whole) and not any(e.startswith("not silent") for e in self.events(since)))
        since = time.monotonic()
        d.activate("ask-silent")
        time.sleep(2)
        d.look(d.OUT / "revoked-ask.png")
        self.hands.key("esc")
        time.sleep(1)
        self.settings()

    def outside(self):
        d, hands = self.d, self.hands
        self.settings()
        self.permission()
        self.banners(True)
        self.settings(record_countdown=0)
        d.app("background")
        time.sleep(1.5)
        since = time.monotonic()
        d.activate("record", "all")
        d.wait_for("recorder countdown", since)
        time.sleep(1.2)
        d.look(d.OUT / "outside-countdown.png")
        started = d.wait_for("recorder recording", since)[0]
        time.sleep(1.5)
        d.app("record", "stop")
        path = Path(d.wait_for("recorded", since, 60)[1].partition(" ")[2])
        check("asked for by another program: counted down for 3 seconds on the screen", started - since > 3, f"{started - since:.1f} s")
        first = video.frame(path, 0)
        first.save(d.OUT / "outside-first.png")
        # The top middle of both monitors, where a message is, and the middle, where the number is.
        clean = all(self.close(first, box) for box in ((1300, 620, 2200, 800), (3700, 40, 4700, 220), (1500, 1100, 1900, 1500), (4000, 1100, 4400, 1500)))
        check("neither the number nor the message is in it", clean)
        for how in ("message", "key"):
            time.sleep(1.5)
            since = time.monotonic()
            d.activate("record", "all")
            d.wait_for("recorder countdown", since)
            time.sleep(0.8)
            d.activate("stop") if how == "message" else d.app("shot")
            d.wait_for("recorder idle", since)
            time.sleep(3.5)
            check(f"cancelled with the {how}", not any(e.startswith("recorder recording") for e in self.events(since)))
        self.banners(False)
        d.app()
        time.sleep(2)
        since = time.monotonic()
        hands.click(*home.place("record"))
        d.wait_for("overlay", since)
        time.sleep(0.4)
        hands.key("1")
        started = d.wait_for("recorder recording", since)[0]
        check("from our own window as it is set: at once", not any(e == "recorder countdown" for e in self.events(since)), f"{started - since:.1f} s")
        time.sleep(1)
        d.app("record", "stop")
        d.wait_for("recorded", since, 60)
        hands.key("ctrl", "w")
        self.settings()

    def close(self, image, box):
        one, two = image.crop(box).resize((60, 40)), self.whole.crop(box).resize((60, 40))
        return max(abs(a - b) for p, q in zip(one.get_flattened_data(), two.get_flattened_data()) for a, b in zip(p, q)) < 40

    def answers(self):
        """Whether the program does what it is told within two seconds."""
        since = time.monotonic()
        try:
            self.d.call(session.APP_ID, "/" + session.APP_ID.replace(".", "/"), "org.gtk.Actions", "Describe", GLib.Variant("(s)", ("quit",)), 2000)
        except GLib.Error:
            return False
        return time.monotonic() - since < 2

    def files(self):
        d, seen = self.d, []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_error(404)
            do_HEAD = do_GET

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.settings()
        videos, pictures = d.VIDEOS, d.PICTURES
        videos.mkdir(parents=True, exist_ok=True), pictures.mkdir(parents=True, exist_ok=True)
        trap = videos / "Recording 2026-12-28 10-00-00.mp4"
        trap.write_text(f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\nhttp://127.0.0.1:{server.server_port}/a.ts\n#EXT-X-ENDLIST\n")
        for number in range(8):
            Image.new("1", (15000, 15000)).save(pictures / f"Screenshot 2026-12-28 10-00-0{number}.png") if number < 7 else None
        # Recordings of the groups before have first frames to read, which is not what is measured here.
        aside = d.OUT / "recordings-aside"
        aside.mkdir(exist_ok=True)
        for path in videos.iterdir():
            if path != trap:
                path.rename(aside / path.name)
        d.app()
        most = 0
        for _ in range(60):
            most = max(most, self.memory()["RssAnon"])
            time.sleep(0.05)
        d.look(d.OUT / "traps.png")
        check("a playlist with the name of a recording fetches nothing", not seen, seen)
        check("pictures that say they are huge are not unpacked", most < 300, f"{most:.0f} MB")
        since = time.monotonic()
        d.activate("play", str(trap))
        time.sleep(1.5)
        check("and Play does not hand it on", not seen, seen)
        self.hands.key("ctrl", "w")
        for path in (*pictures.glob("*2026-12-28*"), trap):
            path.unlink()
        pipe = d.HOME / "Pictures/pipe.png"
        os.mkfifo(pipe)
        before = self.memory()["VmRSS"]
        for path in (pipe, Path("/dev/zero")):
            try:
                d.activate("open", str(path))
            except GLib.Error:
                pass
            time.sleep(1)
            check(f"open {path.name}: the program goes on", self.answers() and self.memory()["VmRSS"] < before + 100, f"{self.memory()['VmRSS']:.0f} MB")
            if self.memory()["VmRSS"] > 3000 or not self.answers():
                os.kill(d.app_running(), 9)
                time.sleep(0.5)
                d.app("background")
                time.sleep(1)
        pipe.unlink()
        good = d.HOME / "Pictures/good.png"
        Image.new("RGB", (300, 200), "red").save(good)
        since = time.monotonic()
        d.activate("open", str(good))
        check("a real picture still opens", d.wait_for("editor", since))
        time.sleep(0.5)
        self.hands.key("ctrl", "w")
        good.unlink()
        server.shutdown()
        self.settings()

    def codes(self):
        """The window about a code, with one that has 800 lines in it."""
        d = self.d
        script = d.OUT / "codes.py"
        script.write_text(f"""if True:
            import sys
            sys.path.insert(0, {str(d.LIB)!r})
            import gi
            gi.require_version("Gtk", "4.0"), gi.require_version("Adw", "1")
            from gi.repository import Adw, GLib
            from screenshutter import codes, style
            from screenshutter.found import Found
            app = Adw.Application(application_id="local.test.codes")
            def show(app):
                style.load()
                window = Found(app, [codes.Code(text, (0, 0, 1, 1)) for text in (
                    "https://evil.example\\\\@good.example/login", "https://g\\u043e\\u043ed.example/login", "a\\n" * 800)], None)
                window.present()
                GLib.timeout_add(1500, lambda: (print(window.get_height(), flush=True), False)[1])
                GLib.timeout_add(4000, app.quit)
            app.connect("activate", show)
            app.run([])""")
        self.hands.move(1700, 1200)
        process = subprocess.Popen([sys.executable, "-B", str(script)], stdout=subprocess.PIPE, text=True)
        time.sleep(2.5)
        d.look(d.OUT / "codes.png")
        height = int(process.communicate(timeout=20)[0].split()[-1])
        check("a code with 800 lines: its window still fits on the screen", height < 800, height)

    def memory(self):
        pid = self.d.app_running()
        lines = Path(f"/proc/{pid}/status").read_text().splitlines()
        found = {name: int(next(line for line in lines if line.startswith(name + ":")).split()[1]) / 1024 for name in ("VmRSS", "RssAnon")}
        found["files"], found["threads"] = len(os.listdir(f"/proc/{pid}/fd")), len(os.listdir(f"/proc/{pid}/task"))
        asked = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
        found["graphics"] = sum(int(line.split(",")[1]) for line in asked.splitlines() if line.split(",")[0].strip() == str(pid) and line.split(",")[1].strip().isdigit())
        return found

    def told(self, name):
        time.sleep(3)  # it tidies up two seconds after the last shot
        now = self.memory()
        print(f"     {name:22} " + ", ".join(f"{key} {value:.0f}" for key, value in now.items()), flush=True)
        return now

    def memory_of_recordings(self, count=10):
        d = self.d
        self.settings()
        self.permission()
        self.settings(record_countdown=0)
        d.app("background")
        time.sleep(1.5)
        self.told("before")
        numbers = []
        for number in range(1, count + 1):
            since = time.monotonic()
            d.app("record", "monitor", "1")
            d.wait_for("recorder recording", since, 30)
            time.sleep(1.2)
            d.app("record", "stop")
            d.wait_for("recorded", since, 60)
            if number in (1, 2, 5, count):
                numbers.append(self.told(f"{number} recordings"))
        print("     encoder:", {e for e in self.events(0) if e.startswith("encoder")})
        first, last = numbers[1], numbers[-1]
        check(f"{count} recordings: files, threads and graphics memory stay the same", last["files"] <= first["files"] + 2
              and last["threads"] <= first["threads"] + 2 and last["graphics"] <= first["graphics"] + 10)
        check("and memory", last["RssAnon"] < first["RssAnon"] + 20, f"{first['RssAnon']:.0f} -> {last['RssAnon']:.0f} MB")

    def memory_of_windows(self, count=10):
        """Nothing of a window may stay after it was closed."""
        d, hands, answer = self.d, self.hands, self.d.OUT / "count.json"
        program = d.LIB / "screenshutter/app.py"
        before = program.read_text()
        program.write_text(before + PROBE.replace("FILE", repr(str(answer))))

        def counted():
            time.sleep(3)
            answer.unlink(missing_ok=True)
            os.kill(d.app_running(), signal.SIGUSR1)
            session.Session.wait_until(answer.exists, 10, "the count")
            return json.loads(answer.read_text())

        def frozen(what, act, event=None):
            since = time.monotonic()
            d.app(what, wait=False)
            d.wait_for("overlay", since)
            time.sleep(0.2)
            act()
            if event:
                d.wait_for(event, since)
            time.sleep(0.6)

        def main_window(then=lambda: None):
            d.app()
            time.sleep(0.9)
            then()
            hands.key("ctrl", "w")
            time.sleep(0.5)

        def recent():
            hands.click(*home.place("recent"))
            time.sleep(0.9)
            hands.key("esc")
            time.sleep(0.6)

        def code():
            frozen("text", lambda: hands.drag((3480, 40), (3800, 380), steps=2), "read")
            time.sleep(1)
            hands.key("esc")
            time.sleep(0.4)

        def editor():
            hands.move(1700, 1300)  # it opens on the monitor with the pointer
            since = time.monotonic()
            d.app("monitor", "1")
            d.wait_for("editor", since)
            time.sleep(0.7)
            hands.key("a")
            hands.drag((900, 1000), (1300, 1200), steps=3)
            hands.click(1100, 1100, "right")
            time.sleep(0.3)
            hands.key("esc")
            time.sleep(0.5)
            hands.key("ctrl", "c")
            time.sleep(0.4)
            hands.key("ctrl", "w")
            time.sleep(0.5)
        for name, act, after in (
                ("the frozen screen, taken", lambda: frozen("area", lambda: hands.drag((500, 900), (1099, 1249), steps=2), "copied"), "copy-save"),
                ("the frozen screen, cancelled", lambda: frozen("area", lambda: hands.key("esc")), "copy-save"),
                ("the ruler", lambda: frozen("ruler", lambda: hands.key("esc")), "copy-save"),
                ("the main window", main_window, "copy-save"), ("a recent picture", lambda: main_window(recent), "copy-save"),
                ("a code", code, "copy-save"), ("marking up", editor, "mark-up")):
            self.settings(after=after)
            d.app("background")
            time.sleep(1.5)
            for _ in range(4):  # the first ones load things that stay
                act()
            used, kinds = counted()
            for _ in range(count):
                act()
            more, now = counted()
            stayed = {kind: now[kind] - kinds.get(kind, 0) for kind in now if now[kind] - kinds.get(kind, 0) >= count and not kind.startswith("builtins.")}
            check(f"{count} times {name}: nothing of it stays", not stayed and more - used < 1500 * count, f"{(more - used) / count:.0f} KB each {stayed or ''}")
        program.write_text(before)
        self.settings()

    def memory_of_shots(self, count=200):
        d, hands = self.d, self.hands
        self.settings(after="copy")
        d.app("background")
        time.sleep(1.5)
        self.told("before")
        numbers = []
        for number in range(1, count + 1):
            since = time.monotonic()
            d.app("area", wait=False)
            d.wait_for("overlay", since)
            time.sleep(0.12)
            hands.drag((500, 900), (1099, 1249), steps=2)
            d.wait_for("copied", since)
            time.sleep(0.35)
            if number in (20, 50, 100, 150, count):
                numbers.append(self.told(f"{number} area shots"))
        first, last = numbers[0], numbers[-1]
        check(f"{count} shots of an area: memory and files stay the same", last["RssAnon"] < first["RssAnon"] + 10 and last["files"] <= first["files"] + 2,
              f"{first['RssAnon']:.0f} -> {last['RssAnon']:.0f} MB")
        self.settings()


if __name__ == "__main__":
    with session.Session() as running:
        try:
            test = Test(running)
            for name in sys.argv[1:] or ("leave", "messages", "revoked", "outside", "files", "codes", "memory_of_recordings", "memory_of_windows", "memory_of_shots", "killed"):
                print(f"-- {name}", flush=True)
                try:
                    getattr(test, name)()
                except Exception:
                    import traceback
                    traceback.print_exc(file=sys.stdout)
                    RESULTS.append(False)
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
