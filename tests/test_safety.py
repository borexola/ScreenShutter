"""What must never happen: something fetched from the internet by a file, a file deleted that is not ours, memory that
stays, a recording nobody notices, a secret left behind. No window is opened and no real program of the desktop is asked."""
import http.server
import io
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

import screenshutter
from screenshutter import codes, naming, pixels, recents
from screenshutter import recording as rules
from screenshutter import settings as options
from screenshutter.geometry import Layout, Monitor, Rect

ROOT = Path(__file__).resolve().parents[1]
WIDE = Monitor("DP-1", Rect(0, 0, 320, 180), 1, "AAA", "Wide", True)
TALL = Monitor("HDMI-2", Rect(320, 0, 100, 200), 1, "AAA", "Tall")
DESK = Layout([WIDE, TALL])
NAME = "Recording 2026-12-28 10-00-00"

try:
    from gi.repository import Gio, GLib

    from screenshutter import app, capture, editor, recorder, render, share, stream, video, window
    from screenshutter.marks import HIDE, History, Mark
    from screenshutter.recording import State
except (ImportError, ValueError):
    app = None

needs_gnome = unittest.skipIf(app is None, "GTK or GStreamer is not here")
# /proc, /dev/zero and named pipes. On Windows sys.executable is the program itself, not a Python to run code with.
linux_only = unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
TOP = "C:/" if sys.platform == "win32" else "/"  # where an absolute folder begins


class Folder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.folder / "state"
        self.enterContext(mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.state)}))


def turn(seconds=2.0, until=lambda: False):
    """Lets GLib work for a while."""
    end, context = time.monotonic() + seconds, GLib.MainContext.default()
    while time.monotonic() < end and not until():
        context.iteration(False)
        time.sleep(0.002)


class Limits(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
    def test_these_tests_cannot_fill_the_memory(self):
        """In a process of its own, which may take more than the limit but must not get it."""
        self.assertTrue(os.environ.get("SCREENSHUTTER_TEST_LIMIT"))
        group = Path("/proc/self/cgroup").read_text().strip().partition("::")[2]
        most = Path(f"/sys/fs/cgroup{group}/memory.max")
        if most.exists():
            self.assertLessEqual(int(most.read_text()), 3 << 30)
            self.assertEqual(most.with_name("memory.swap.max").read_text().strip(), "0")
        else:
            import resource
            self.assertLessEqual(resource.getrlimit(resource.RLIMIT_DATA)[0], 3 << 30)


# ----- files that are not what they say

class Pictures(Folder):
    def test_only_the_three_kinds(self):
        for kind in ("BMP", "GIF", "TIFF", "PPM", "ICO", "EPS"):
            data = io.BytesIO()
            Image.new("RGB", (64, 64), "red").save(data, kind)
            with self.assertRaises(ValueError, msg=kind):
                pixels.load_bytes(data.getvalue())
        for kind in ("PNG", "JPEG", "WEBP"):
            data = io.BytesIO()
            Image.new("RGB", (64, 64), "red").save(data, kind)
            self.assertEqual(pixels.load_bytes(data.getvalue()).size, (64, 64))

    @linux_only
    def test_a_huge_picture_in_a_small_file(self):
        data = io.BytesIO()
        Image.new("1", (15000, 15000)).save(data, "PNG")
        code = f"""if True:
            import sys
            sys.path.insert(0, {str(ROOT)!r})
            from screenshutter import pixels
            try:
                pixels.load_bytes(sys.stdin.buffer.read())
            except ValueError as error:
                print(error)
            print(int(next(l for l in open('/proc/self/status') if l.startswith('VmHWM')).split()[1]) // 1024)"""
        done = subprocess.run([sys.executable, "-B", "-c", code], input=data.getvalue(), capture_output=True)
        *said, megabytes = done.stdout.decode().split("\n")[:-1]
        self.assertLess(int(megabytes), 100)
        self.assertEqual(said, ["The picture is too large."])

    def test_large_desktops_still_work(self):
        self.assertGreaterEqual(pixels.MOST_PIXELS, 3 * 7680 * 4320)
        self.assertGreater(capture.MOST if app else pixels.MOST_PIXELS * 4, pixels.MOST_PIXELS)

    @linux_only
    def test_things_that_never_end(self):
        pipe = self.folder / "Screenshot 2026-12-28 10-00-00.png"
        os.mkfifo(pipe)
        for path in (pipe, Path("/dev/zero")):
            with self.assertRaises(ValueError):
                pixels.read(path)
        self.assertEqual(recents.newest([self.folder]), [])
        with mock.patch.object(pixels, "MOST_BYTES", 10):
            (self.folder / "long").write_bytes(bytes(11))
            with self.assertRaises(ValueError):
                pixels.read(self.folder / "long")

    def test_a_small_copy(self):
        for kind in ("PNG", "JPEG"):
            data = io.BytesIO()
            Image.new("RGB", (4000, 3000), (10, 200, 30)).save(data, kind)
            small = pixels.thumbnail(data.getvalue(), (408, 232))
            self.assertEqual(small.size, (408, 232))
            self.assertLess(max(abs(a - b) for a, b in zip(small.convert("RGB").getpixel((5, 5)), (10, 200, 30))), 6)

    def test_formats_that_cannot_be_that_large(self):
        for ending in (".webp", ".jpg"):
            with self.assertRaisesRegex(ValueError, "PNG"):
                pixels.encode(Image.new("RGBA", (70000, 1)), ending)


class Requests(http.server.BaseHTTPRequestHandler):
    seen: list = []

    def do_GET(self):
        self.seen.append(self.path)
        self.send_error(404)
    do_HEAD = do_GET

    def log_message(self, *_):
        pass


def box(kind, *inside):
    data = b"".join(inside)
    return struct.pack(">I", len(data) + 8) + kind + data


@needs_gnome
class Videos(Folder):
    def setUp(self):
        super().setUp()
        Requests.seen = []
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Requests)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.web = f"http://127.0.0.1:{self.server.server_port}"
        self.path = self.folder / f"{NAME}.mp4"

    def test_a_playlist_with_the_name_of_a_recording(self):
        hls = f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\n{self.web}/hls.ts\n#EXT-X-ENDLIST\n"
        dash = (f'<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT5S" '
                f'profiles="urn:mpeg:dash:profile:isoff-main:2011"><Period><AdaptationSet mimeType="video/mp4"><Representation id="1" '
                f'bandwidth="1000" codecs="avc1.4d401f" width="64" height="64"><BaseURL>{self.web}/dash.mp4</BaseURL>'
                f'<SegmentBase indexRange="0-100"/></Representation></AdaptationSet></Period></MPD>')
        for text in (hls, dash):
            self.path.write_text(text)
            self.assertEqual(recents.video_kind(self.path) if hasattr(recents, "video_kind") else "", "")
            self.assertEqual(video.first_frame(self.path)[0], None)
            time.sleep(0.3)
            self.assertEqual(Requests.seen, [])

    def test_a_real_mp4_that_points_somewhere_else(self):
        link = f"{self.web}/other.mp4\0".encode()
        reference = box(b"rmra", box(b"rmda", box(b"rdrf", bytes(4), b"url ", struct.pack(">I", len(link)), link)))
        self.path.write_bytes(box(b"ftyp", b"qt  ", bytes(4), b"qt  ") + box(b"moov", reference))
        self.assertEqual(video.first_frame(self.path), (None, 0.0))
        time.sleep(0.3)
        self.assertEqual(Requests.seen, [])

    def test_a_playlist_inside_a_real_mkv(self):
        """The part for MKV hands on whatever the file says is in it; only recordings go further."""
        def number(value):
            return (0x01 << 56 | value).to_bytes(8)

        def element(ident, *inside):
            data = b"".join(inside)
            return bytes.fromhex(ident) + number(len(data)) + data
        playlist = f"#EXTM3U\n#EXTINF:5,\n{self.web}/inside.ts\n#EXT-X-ENDLIST\n".encode()
        track = element("AE", element("D7", b"\1"), element("73C5", b"\1"), element("83", b"\1"),
                        element("86", b"V_MS/VFW/FOURCC"), element("63A2", struct.pack("<IiiHH4sIiiII", 40, 64, 64, 1, 24, b"M3U8", 0, 0, 0, 0, 0)),
                        element("E0", element("B0", b"\x40"), element("BA", b"\x40")))
        self.path = self.path.with_suffix(".mkv")
        self.path.write_bytes(element("1A45DFA3", element("4282", b"matroska"), element("4287", b"\4"), element("4285", b"\2"))
                              + element("18538067", element("1549A966", element("2AD7B1", (1000000).to_bytes(4))),
                                        element("1654AE6B", track),
                                        element("1F43B675", element("E7", b"\0"), element("A3", b"\x81\0\0\x80", playlist))))
        self.assertEqual(video.first_frame(self.path)[0], None)
        self.assertEqual(Requests.seen, [])

    @linux_only
    def test_a_pipe_is_not_waited_for(self):
        os.mkfifo(self.path)
        self.assertEqual(recents.video_kind(self.path), "")

    def test_whoever_reads_a_video_uses_these_parts(self):
        """GStreamer's free choice (decodebin, playbin) may only begin behind the filter for H.264 and H.265."""
        from gi.repository import Gst
        Gst.init(None)
        self.path.write_bytes(box(b"ftyp", b"isom", bytes(4)))
        texts = []

        def launch(text):
            texts.append(text)
            raise InterruptedError
        nothing = lambda *_: None
        with mock.patch.object(Gst, "parse_launch", launch), mock.patch.object(Gst.ElementFactory, "find", lambda _name: True):
            for use in (lambda: video.first_frame(self.path), lambda: video.Player(self.path, nothing, nothing, nothing)):
                with self.assertRaises(InterruptedError):
                    use()
        self.assertEqual(len(texts), 2)
        for text in texts:
            begin, _, rest = text.partition(video.PICTURE)
            self.assertNotIn("bin", begin)
            self.assertIn("decodebin", rest)
            self.assertNotIn("playbin", rest)

    def test_the_parts_have_no_free_choice(self):
        self.path.write_bytes(box(b"ftyp", b"isom", bytes(4)))
        text = video.taken_apart(self.path)
        self.assertIn("qtdemux", text)
        self.assertIn('caps="video/x-h264;video/x-h265" ! ', text)
        self.path.write_bytes(b"\x1a\x45\xdf\xa3" + bytes(9))
        self.assertIn("matroskademux", video.taken_apart(self.path))
        self.path.write_bytes(b"#EXTM3U\n")
        with self.assertRaises(ValueError):
            video.taken_apart(self.path)


@needs_gnome
class NothingStays(Folder):
    """A whole recording of a made-up picture: the real pipeline, only the screen is replaced."""

    def record(self, path, seconds=0.4):
        from gi.repository import Gst
        import re
        Gst.init(None)
        real = Gst.parse_launch

        def made_up(text):
            return real(re.sub(r"pipewiresrc name=(\w+) .*?keepalive-time=1000 ! video/x-raw ", r"videotestsrc name=\1 is-live=true "
                               "! video/x-raw,format=BGRx,width=320,height=180,framerate=30/1 ", text))
        plan = rules.plan(DESK, DESK.whole([WIDE]))
        encoder = next(one for one in video.encoders(plan.size, 30) if one[0] == "openh264enc")
        if Gst.ElementFactory.find("openh264enc") is None:
            self.skipTest("OpenH264 is not here")
        with mock.patch.object(Gst, "parse_launch", made_up):
            made = video.Video(plan, {"DP-1": 1}, 0, 30, encoder, path, False, False, lambda *a: self.fail(a))
        gone, done = [], []
        made.pipeline.weak_ref(lambda: gone.append(True))
        made.start()
        turn(5, lambda: made.ready)
        made.go_on()
        turn(seconds)
        made.finish(lambda: done.append(True))
        turn(5, lambda: done)
        made.close()  # a second time does nothing
        return made, gone

    @linux_only
    def test_files_threads_and_the_encoder_are_let_go(self):
        open_files = []
        for number in range(4):
            raw = self.folder / f"{NAME} ({number + 2}).mkv"
            made, gone = self.record(raw)
            self.assertTrue(gone, "the pipeline, with the encoder in it, is still there")
            self.assertEqual(video.to_mp4(raw, raw.with_suffix(".mp4")), "")
            picture, seconds = video.first_frame(raw.with_suffix(".mp4"))
            self.assertEqual(picture.size, (320, 180))
            self.assertGreater(seconds, 0.2)
            open_files.append(len(os.listdir("/proc/self/fd")))
        self.assertLessEqual(open_files[-1], open_files[0], open_files)

    @linux_only
    def test_the_first_frame_is_read_with_one_thread(self):
        """With one thread per core a 3440 x 1440 recording took 780 MB for a moment, with one 270 MB."""
        raw = self.folder / f"{NAME} (9).mkv"
        self.record(raw)
        self.assertEqual(video.to_mp4(raw, raw.with_suffix(".mp4")), "")
        threads = []

        def seen(bin_, parent, element):
            original(bin_, parent, element)
            if element.find_property("max-threads") is not None:
                threads.append(element.get_property("max-threads"))
        original = video._one_thread
        with mock.patch.object(video, "_one_thread", seen):
            self.assertEqual(video.first_frame(raw.with_suffix(".mp4"))[0].size, (320, 180))
        self.assertEqual(threads, [1], "the decoder")

    @linux_only
    def test_memory_goes_back(self):
        """Every thread of GStreamer had a store of free memory of its own, and it was never given back."""
        code = f"""if True:
            import sys, threading
            sys.path.insert(0, {str(ROOT)!r})
            from screenshutter import app
            app.App()
            blocks, go = [], threading.Barrier(12)
            def work():
                go.wait()
                held = [bytearray(3_000_000) for _ in range(6)]
                go.wait()
                held.clear()
                go.wait()
            for _ in range(3):
                threads = [threading.Thread(target=work) for _ in range(12)]
                [t.start() for t in threads], [t.join() for t in threads]
            print(next(l for l in open("/proc/self/status") if l.startswith("RssAnon")).split()[1])"""
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                              env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere"})
        self.assertLess(int(done.stdout) / 1024, 60, done.stderr)


class Ties(unittest.TestCase):
    """What a closed window leaves behind is counted in tests/nested/safe.py (memory_of_windows)."""

    @needs_gnome
    def test_cut(self):
        from gi.repository import GObject
        from screenshutter.ties import Ties as New

        class Thing(GObject.Object):
            __gsignals__ = {"pressed": (GObject.SignalFlags.RUN_FIRST, None, ())}
        ties, one, heard = New(), Thing(), []
        ties(one, "pressed", lambda _one, word: heard.append(word), "a")
        one.emit("pressed")
        for _ in range(1000):
            ties(Thing(), "pressed", print)  # gone at once: not kept, and not remembered for ever either
        self.assertLess(len(ties.all), 500)
        ties.cut()
        ties(one, "pressed", lambda _one: heard.append("late"))
        one.emit("pressed")
        self.assertEqual(heard, ["a"])

    def test_every_window_uses_them(self):
        allowed = {'self.signals = [paintable.connect(name, lambda *_: self.queue_draw())', 'handler[0] = clock.connect("after-paint", first_frame)'}
        for name in ("asking", "editor", "found", "handover", "overlay", "viewer", "window"):
            lines = [line.strip() for line in (Path(screenshutter.__file__).parent / f"{name}.py").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([line for line in lines if ".connect(" in line and line not in allowed], [], name)


# ----- where an address leads

class Addresses(unittest.TestCase):
    def code(self, text):
        return codes.Code(text, (0, 0, 1, 1))

    def test_none_that_a_browser_reads_differently(self):
        for text in ("https://evil.example\\@good.example/login", "https://good.example@evil.example/", "https://a:b@evil.example/",
                     "https://evil.example\\.good.example/", "https://good.example%2eevil.example/", "https://good.example\n.evil.example",
                     "https://good.example\t/", "https://ⓖood.example/", "https://good。example/", "https://good.example/\u200b", "https://straße.example/",
                     "https://3232235777/", "https://0x7f.1/", "https://1.2.3/", "https://good.example:80:80/", "https://good..example/",
                     "https://good example/", "https://<b>.example/", "https://.example/", "HTTPS://user@evil.example", "https://good.example/\\..\\x"):
            self.assertEqual(self.code(text).address, "", text)
            self.assertTrue(self.code(text).doubtful, text)
        self.assertFalse(self.code("WIFI:T:WPA;S:x;;").doubtful)

    def test_letters_that_look_the_same_are_told(self):
        code = self.code("https://gооd.example/login")  # two of them are Cyrillic
        self.assertEqual((code.site, code.address), ("xn--gd-fmca.example", "https://xn--gd-fmca.example/login"))
        self.assertEqual(self.code("https://münchen.example/x?ü=1#a").address, "https://xn--mnchen-3ya.example/x?ü=1#a")

    def test_ordinary_ones(self):
        for text, site in (("https://ferry.example/tickets?boat=14-20&seat=7", "ferry.example"), ("http://192.168.1.10:8080/a", "192.168.1.10"),
                           ("https://[2001:db8::1]:8443/x", "[2001:db8::1]"), ("https://a-b.c_d.example?x@y", "a-b.c_d.example"),
                           ("https://ferry.example/@someone", "ferry.example")):
            self.assertEqual((self.code(text).address, self.code(text).site), (text, site))


# ----- the picture that GNOME leaves in the Pictures folder

class Bus:
    """Stands in for D-Bus: remembers what was asked, and answers when it is told to."""

    def __init__(self):
        self.calls, self.listeners = [], {}

    def get_unique_name(self):
        return ":1.7"

    def signal_subscribe(self, _name, _interface, signal, path, _a, _b, call):
        self.listeners[len(self.listeners) + 1] = signal, path, call
        return len(self.listeners)

    def signal_unsubscribe(self, number):
        self.listeners[number] = None, None, None

    def call(self, _name, path, _interface, method, values, *_rest):
        self.calls.append((method, path, values.unpack() if values is not None else None))

    call_with_unix_fd_list = call

    def answer(self, signal, path, *values):
        for wanted, where, call in list(self.listeners.values()):
            if (wanted, where) == (signal, path):
                call(self, "", path, "", signal, GLib.Variant("(ua{sv})", values) if values else GLib.Variant("()", ()))

    def methods(self):
        return [method for method, _path, _values in self.calls]


@needs_gnome
@linux_only  # GNOME's portal and its copy of the picture
class LeavingWhileTakingAShot(Folder):
    def setUp(self):
        super().setUp()
        self.bus = Bus()
        self.enterContext(mock.patch.object(Gio, "bus_get_sync", lambda *_: self.bus))
        self.enterContext(mock.patch.object(capture, "_folder", lambda: self.folder, create=True))
        self.enterContext(mock.patch.object(capture.GLib, "get_user_special_dir", lambda _kind: str(self.folder)))
        self.enterContext(mock.patch.object(capture, "screenshots_permission", lambda: "yes"))
        self.file = self.folder / "Screenshot.png"
        self.got = []
        getattr(capture.Capture, "waiting", set()).clear()

    def take(self):
        return capture.Capture(lambda picture: picture, self.got.append, lambda *why: self.got.append(why))

    def leave(self, taking):
        fake = SimpleNamespace(leaving=0.0, capture=taking, tray=None, quits=[], _stop_waiting=lambda: None, working=0,
                               recorder=SimpleNamespace(stop=lambda: None, progress=SimpleNamespace(state=State.IDLE)))
        fake.quit = lambda: fake.quits.append(time.monotonic())
        app.App.leave(fake)
        return fake

    def appear(self):
        Image.new("RGB", (40, 40), "red").save(self.file)

    def test_it_waits_for_the_answer_and_removes_the_picture(self):
        taking = self.take()
        fake = self.leave(taking)
        turn(0.2)
        self.assertEqual(fake.quits, [], "it ended before GNOME had answered, so the picture stays")
        self.appear()
        turn(0.1)
        self.bus.answer("Response", taking.request, 0, {"uri": GLib.Variant("s", self.file.as_uri())})
        turn(0.3, lambda: fake.quits)
        self.assertTrue(fake.quits)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.got, [], "nobody wants it any more")
        self.assertFalse((self.state / "screenshutter/capture.json").exists())

    def test_it_does_not_wait_for_ever(self):
        with mock.patch.object(app, "LEAVING", 0.3):
            fake = self.leave(self.take())
            turn(1.5, lambda: fake.quits)
        self.assertTrue(fake.quits)

    def test_after_a_crash_only_what_is_certainly_ours_is_removed(self):
        note = self.state / "screenshutter/capture.json"
        taking = self.take()
        capture.Capture.waiting.clear()
        self.assertTrue(note.exists())
        self.appear()
        self.assertEqual(capture.left_behind(), self.file, "GNOME had not answered: its owner has to look")
        self.assertTrue(self.file.exists())
        self.assertFalse(note.exists())
        details = self.file.stat()
        sure = {"path": str(self.file), "asked": time.time(), "answered": [details.st_ino, details.st_size, details.st_mtime_ns]}
        options.write_json(note, {**sure, "answered": [details.st_ino, details.st_size + 1, details.st_mtime_ns]})
        capture.left_behind()
        self.assertTrue(self.file.exists(), "changed since then")
        options.write_json(note, {**sure, "asked": time.time() + 60, "answered": None})
        self.assertIsNone(capture.left_behind(), "it is older than the question")
        options.write_json(note, sure)
        self.assertIsNone(capture.left_behind())
        self.assertFalse(self.file.exists())
        del taking

    def test_a_note_that_is_wrong(self):
        note, other = self.state / "screenshutter/capture.json", self.folder / "Holiday.png"
        self.appear()
        self.file.rename(other)
        details = other.stat()
        answered = [details.st_ino, details.st_size, details.st_mtime_ns]
        for data in ([], {}, {"path": 5, "asked": 1}, {"path": str(other), "asked": time.time(), "answered": answered}, {"path": "/x\0", "asked": "a"}):
            options.write_json(note, data)
            self.assertIsNone(capture.left_behind())
        self.assertTrue(other.exists())


# ----- the permission to see the screen

@needs_gnome
class Sharing(Folder):
    def setUp(self):
        super().setUp()
        self.bus = Bus()
        self.enterContext(mock.patch.object(Gio, "bus_get_sync", lambda *_: self.bus))
        self.token = share.Token(self.folder / "config/share-token")
        self.token.write("old")
        self.got = []

    def request(self):
        return next(path for signal, path, _ in reversed(self.bus.listeners.values()) if signal == "Response")

    def go_on_until_the_question(self, one):
        self.bus.answer("Response", self.request(), 0, {"session_handle": GLib.Variant("s", "/the/session")})
        self.bus.answer("Response", self.request(), 0, {})
        self.assertEqual(self.bus.methods()[-1], "Start")
        return one

    def share(self):
        return self.go_on_until_the_question(share.Share(self.token, False, lambda *a: self.got.append(a), lambda *a: self.got.append(a),
                                                         lambda: self.got.append("ended")))

    def test_closing_ends_it_for_gnome_too(self):
        one = self.share()
        self.bus.answer("Response", self.request(), 0, {"restore_token": GLib.Variant("s", "new")})
        self.assertEqual(self.token.read(), "new")
        one.close()
        self.assertIn(("Close", "/the/session", None), self.bus.calls)

    def test_what_gnome_says_after_its_own_crash(self):
        for said, told in (("Unavailable cursor mode 2", "sign out and in"), ("Something else", "Something else")):
            one, self.got = self.share(), []
            error = GLib.Error.new_literal(Gio.dbus_error_quark(), said, Gio.DBusError.FAILED)
            one._called(SimpleNamespace(call_finish=mock.Mock(side_effect=error)), None)
            self.assertEqual(self.got[0][0], "error")
            self.assertIn(told, self.got[0][1])

    def test_a_full_disk_does_not_stop_a_recording(self):
        self.share()
        with mock.patch.object(share.Token, "write", side_effect=OSError(28, "No space left on device")):
            self.bus.answer("Response", self.request(), 0, {"restore_token": GLib.Variant("s", "new")})
        self.assertEqual(self.bus.methods()[-1], "OpenPipeWireRemote")

    def silent(self):
        with mock.patch.object(stream, "warm_up", lambda: object()):
            one = stream.StreamCapture(DESK, self.token, False, None, lambda value: self.got.append(value), lambda *a: self.got.append((time.monotonic(), a)))
            turn(1, lambda: one.share)
        return self.go_on_until_the_question(one)

    def test_a_silent_shot_when_gnome_asks_again(self):
        """Its question is on the screen then, and must be gone before the picture is taken the usual way."""
        with mock.patch.object(stream, "PATIENCE", 0.1):
            one, question = self.silent(), self.request()
            turn(1, lambda: "Close" in self.bus.methods())
            closed = time.monotonic()
            self.assertIn(("Close", question, None), self.bus.calls)
            self.assertIn(("Close", "/the/session", None), self.bus.calls)
            self.assertEqual(self.token.read(), "", "GNOME would show its question every time")
            turn(2, lambda: self.got)
        when, (kind, _text) = self.got[0]
        self.assertEqual(kind, "revoked")
        self.assertGreater(when - closed, 0.5)
        self.assertTrue(one.closed)

    def test_a_slow_picture_does_not_cost_the_permission(self):
        with mock.patch.object(stream, "PATIENCE", 0.1):
            self.silent()
            self.bus.answer("Response", self.request(), 0, {"restore_token": GLib.Variant("s", "new")})
            turn(1, lambda: self.got)
        self.assertEqual((self.got[0][1][0], self.token.read()), ("unavailable", "new"))


# ----- recordings

@needs_gnome
class Recordings(Folder):
    def setUp(self):
        super().setUp()
        self.videos = self.folder / "Recordings"
        self.videos.mkdir()
        self.told, self.withdrawn = [], []
        self.app = SimpleNamespace(
            settings=options.Settings(record_countdown=0), window=None, menu_open=False, fill_tray=lambda: None, window_back=lambda: None,
            show_busy=lambda: None, monitors=SimpleNamespace(layout=DESK), record_folder=lambda: self.videos,
            tell=lambda key, title, text="", buttons=(), *rest: self.told.append((key, title, buttons)),
            withdraw_notification=self.withdrawn.append)
        self.enterContext(mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.folder / "config")}))
        self.recorder = recorder.Recorder(self.app)
        self.note = self.recorder.note
        self.raw = self.videos / f"{NAME}.mkv"

    def running(self):
        one, calls = self.recorder, []
        one.plan, one.recorded, one.folder = rules.plan(DESK, DESK.whole(DESK.monitors)), DESK.monitors, self.videos
        one.share = SimpleNamespace(close=lambda: calls.append("share closed"))
        one.video = SimpleNamespace(finish=lambda done: calls.append("finished"), close=lambda: calls.append("video closed"), frames=1)
        for state in (State.ASKING, State.RECORDING):
            one.progress.go(state)
        return calls

    def test_an_unplugged_monitor_stops_it(self):
        calls = self.running()
        self.recorder.monitors_changed(DESK)
        self.assertEqual(calls, [])
        self.recorder.monitors_changed(Layout([WIDE]))
        self.assertEqual((calls, self.recorder.progress.state), (["finished"], State.FINISHING))
        self.assertIn("disconnected", self.recorder.reason)

    def test_a_moved_monitor_stops_it(self):
        calls = self.running()
        self.recorder.monitors_changed(Layout([WIDE, Monitor("HDMI-2", Rect(320, 50, 100, 200), 1, "AAA", "Tall")]))
        self.assertEqual(calls, ["finished"])

    def test_the_sharing_ends_with_the_recording(self):
        calls = self.running()
        self.recorder.raw = self.raw
        with mock.patch.object(self.recorder, "_convert"):
            self.recorder.stop()
            self.recorder._closed()
        self.assertEqual(calls, ["finished", "share closed"])
        self.assertIsNone(self.recorder.share)

    def test_the_sharing_ends_when_it_is_given_up(self):
        calls = self.running()
        self.recorder._give_up()
        self.assertEqual(sorted(calls), ["share closed", "video closed"])

    def start(self, **how):
        with mock.patch.object(rules, "room_to_start", lambda free: True), mock.patch.object(recorder.threading, "Thread"):
            self.recorder.start(DESK, DESK.whole([WIDE]), 0, **how)
        counts = []
        with mock.patch.object(recorder, "Countdown", lambda _app, seconds, _done: counts.append(seconds) or SimpleNamespace(close=lambda: None)), \
                mock.patch.object(self.recorder, "_find_encoder"):
            self.recorder._shared([(1, {"position": (0, 0)})], os.open(os.devnull, os.O_RDONLY))
        return counts

    def test_nobody_is_recorded_without_noticing(self):
        """Every program of the session can ask for a recording over D-Bus."""
        self.assertEqual(self.start(outside=True), [3])
        key, _title, buttons = self.told[-1]
        self.assertEqual((key, buttons), ("starting", [("Cancel", "app.stop", None)]))
        self.recorder.stop()
        self.assertEqual((self.recorder.progress.state, self.withdrawn), (State.IDLE, ["starting"]))

    def test_the_message_about_it_is_not_in_the_recording(self):
        self.start(outside=True)
        with mock.patch.object(recorder.GLib, "timeout_add") as later:
            self.recorder._counted()
        self.assertEqual(self.withdrawn, ["starting"])
        self.assertGreaterEqual(later.call_args[0][0], 600)

    def test_from_our_own_windows_as_it_is_set(self):
        self.assertEqual((self.start(), self.told), ([], []))

    def test_what_comes_over_dbus_counts_as_outside(self):
        asked = []
        fake = SimpleNamespace(leaving=0.0, recorder=SimpleNamespace(busy=False, start=lambda *a: asked.append(a)), overlay=None, capture=None,
                               monitors=SimpleNamespace(layout=DESK), settings=options.Settings(record_countdown=0))
        for outside in (False, True):
            app.App.record(fake, "all", outside)
        self.assertEqual([one[2:] for one in asked], [(0, False), (0, True)])

    # ----- the note about a recording that was cut short

    def finish(self, note):
        self.note.parent.mkdir(parents=True, exist_ok=True)
        self.note.write_text(json.dumps(note))
        with mock.patch.object(self.recorder, "_convert") as convert:
            self.recorder.finish_leftovers()
        return [call.args[0] for call in convert.call_args_list]

    def test_it_is_finished(self):
        half = self.raw.with_suffix(".mp4")
        self.raw.write_bytes(b"raw"), half.write_bytes(b"half")
        self.assertEqual(self.finish({"raw": str(self.raw), "mp4": str(half)}), [self.raw])
        self.assertFalse(half.exists())

    def test_a_wrong_note_deletes_nothing(self):
        letter, empty = self.folder / "letter.odt", self.folder / "empty.mkv"
        other = self.videos / "Recording 2026-12-28 11-00-00.mp4"
        letter.write_bytes(b"dear"), empty.touch(), other.write_bytes(b"another one"), self.raw.write_bytes(b"raw")
        outside = self.folder / f"{NAME}.mkv"
        outside.touch()
        for note in ({"raw": str(letter)}, {"raw": str(empty)}, {"raw": str(outside)}, {"raw": f"{self.videos}/../{NAME}.mkv"},
                     {"raw": "x\0y.mkv"}, {"raw": "\ud800"}, {"raw": 7}, {"raw": f"{NAME}.mkv"}, [], "x"):
            self.assertEqual(self.finish(note), [], note)
            self.assertFalse(self.note.exists())
        self.assertEqual(self.finish({"raw": str(self.raw), "mp4": str(letter)}), [self.raw])
        self.assertEqual(self.finish({"raw": str(self.raw), "mp4": str(other)}), [self.raw])
        for path in (letter, empty, outside, other, self.raw):
            self.assertTrue(path.exists(), path)

    def test_a_link_with_such_a_name_is_left_alone(self):
        letter = self.folder / "letter.odt"
        letter.write_bytes(b"dear")
        self.raw.symlink_to(letter)
        self.assertEqual(self.finish({"raw": str(self.raw)}), [])
        self.assertTrue(self.raw.is_symlink())

    def test_the_note_stays_while_its_disk_is_missing(self):
        self.videos.rmdir()
        self.assertEqual(self.finish({"raw": str(self.raw)}), [])
        self.assertTrue(self.note.exists())

    def test_the_raw_file_was_deleted_in_the_meantime(self):
        options.write_json(self.note, {"raw": str(self.raw)})
        self.recorder._convert(self.raw, "")
        turn(3, lambda: self.told)
        self.assertEqual(self.told[0][1], "The recording is not there any more")
        self.assertFalse(self.note.exists())
        self.assertEqual(self.recorder.converting, set())
        self.assertEqual(list(self.videos.iterdir()), [])


# ----- marking up

@needs_gnome
class Editor(unittest.TestCase):
    """The editor without its window: only what decides what comes out."""

    class Bare:
        for name in ("finish", "picture", "job", "_work", "_file", "saved", "_text_done", "do_save", "do_copy", "chosen", "busy", "_closing"):
            if app is not None:
                locals()[name] = editor.Editor.__dict__[name]

        def __init__(self, image, folder):
            self.image, self.size, self.base = image, image.size, render.surface_from(image)
            self.history, self.live, self.changing, self.selected, self.clicked = History(True), None, None, None, None
            self.popover, self.original, self.leaving, self.asking = SimpleNamespace(popdown=lambda: None), None, False, False
            self.files, self.jobs, self.asked, self.said, self.closed, self.written = {}, [], [], [], 0, []
            self.canvas = SimpleNamespace(grab_focus=lambda: None)
            self.offer_removal = lambda: self.asked.append(True)
            self.redo_picture = self.after_change = self.drawn = self.select = lambda *_a, **_k: None
            self._let_go = lambda: False
            self.folder, self.answers = folder, []
            self.app = SimpleNamespace(working=0, save_marked=self.write, show_file=lambda path: None, folder=lambda: folder,
                                       clipboard=SimpleNamespace(put_texture=lambda _texture, done: self.answers.append(done)))
            self.app.in_background = lambda work, done: app.App.in_background(self.app, work, done)

        def write(self, image, _original):
            time.sleep(0.05)
            self.written.append(image)
            return naming.write_new(self.folder, "Shot", pixels.png(image))

        def say(self, text, *_more):
            self.said.append(text)

        def close(self):
            if not self._closing():
                self.closed += 1

        def settle(self):
            turn(3, lambda: not self.jobs and not self.app.working)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.image = Image.new("RGBA", (200, 100), "white")
        self.image.paste("black", (50, 20, 90, 40))  # the secret
        self.editor = self.Bare(self.image, self.folder)
        self.mark = Mark(HIDE, ((40, 10), (100, 50)), "#ff0000", 4, seed=3)

    def secret(self, image):
        return image.crop((50, 20, 90, 40)).tobytes() == self.image.crop((50, 20, 90, 40)).tobytes()

    def test_what_comes_out_is_made_from_the_marks(self):
        self.editor.history.add(self.mark)
        out = self.editor.picture(self.editor.history.now)
        self.assertFalse(self.secret(out))
        self.assertEqual(out.getpixel((150, 80)), (255, 255, 255, 255))

    def test_saved_while_a_mark_is_being_drawn(self):
        self.editor.live = self.mark
        self.editor.do_save()
        self.editor.settle()
        self.assertFalse(self.secret(self.editor.written[0]))
        self.assertEqual(self.editor.history.now.marks, (self.mark,))

    def test_saved_while_a_mark_is_being_pulled(self):
        self.editor.history.add(Mark(HIDE, ((120, 60), (180, 90)), "#ff0000", 4, seed=3))
        self.editor.selected, self.editor.changing, self.editor.live = 0, "move", self.mark
        self.editor.do_save()
        self.editor.settle()
        self.assertFalse(self.secret(self.editor.written[0]))
        self.assertEqual(self.editor.history.now.marks, (self.mark,))

    def test_the_first_picture_still_shows_what_was_hidden(self):
        self.editor.original = self.folder / "first.png"
        self.editor.original.touch()
        self.editor.saved(self.folder / "first marked.png", self.editor.history.now)
        self.assertEqual(self.editor.asked, [], "nothing was hidden")
        self.editor.history.add(self.mark)
        self.editor.saved(self.folder / "first marked.png", self.editor.history.now)
        self.assertEqual(self.editor.asked, [True])

    def test_saving_twice_makes_one_file(self):
        self.editor.history.add(self.mark)
        self.editor.do_save()
        self.editor.do_save()  # at once, while the first one is still being written
        self.editor.settle()
        self.editor.do_save()
        self.editor.settle()
        self.assertEqual(len(list(self.folder.iterdir())), 1)
        self.assertIn("Nothing has changed", self.editor.said[-1])
        self.editor.history.add(Mark(HIDE, ((120, 60), (180, 90)), "#ff0000", 4, seed=3))
        self.editor.do_save()
        self.editor.settle()
        self.assertEqual(len(list(self.folder.iterdir())), 2, "but a change does")
        self.editor.history.undo()
        self.editor.do_save()
        self.editor.settle()
        self.assertEqual(len(list(self.folder.iterdir())), 2, "and this one is on the disk already")

    def test_the_window_stays_until_the_file_is_there(self):
        self.editor.history.add(self.mark)
        self.editor.do_save()
        self.editor.close()
        self.assertEqual((self.editor.closed, self.editor.written), (0, []))
        self.editor.settle()
        self.assertEqual((self.editor.closed, len(self.editor.written)), (1, 1))

    def test_drawn_while_it_was_saved(self):
        self.editor.history.add(self.mark)
        self.editor.do_save()
        self.editor.history.add(Mark(HIDE, ((120, 60), (180, 90)), "#ff0000", 4, seed=3))
        self.editor.settle()
        self.assertTrue(self.editor.history.unsaved, "that one is not in the file")

    def test_not_saved(self):
        self.editor.history.add(self.mark)
        self.editor.app.save_marked = mock.Mock(side_effect=OSError(28, "No space left on device"))
        self.editor.do_save()
        self.editor.close()
        self.editor.settle()
        self.assertEqual((self.editor.closed, self.editor.said), (0, ["Not saved: No space left on device"]))
        self.assertTrue(self.editor.history.unsaved)

    def test_copied_is_said_when_it_is_true(self):
        for answer, told in ((True, "Copied"), (False, "It could not be copied")):
            self.editor.history.add(self.mark)
            self.editor.history.kept = None
            self.editor.do_copy()
            self.editor.settle()
            self.assertEqual((self.editor.said, self.editor.history.unsaved), ([], True))
            self.editor.answers.pop()(answer)
            self.assertEqual((self.editor.said.pop(), self.editor.history.unsaved), (told, not answer))

    def test_an_answer_after_the_window_is_closed(self):
        self.assertIs(editor.Editor.say(SimpleNamespace(ties=SimpleNamespace(over=True)), "Copied"), False)

    @linux_only
    def test_the_program_waits_for_the_file(self):
        fake = SimpleNamespace(leaving=0.0, capture=None, tray=None, quits=[], _stop_waiting=lambda: None, working=1,
                               recorder=SimpleNamespace(stop=lambda: None, progress=SimpleNamespace(state=State.IDLE)))
        fake.quit = lambda: fake.quits.append(True)
        app.App.leave(fake)
        turn(0.3)
        self.assertEqual(fake.quits, [])
        fake.working = 0
        turn(1, lambda: fake.quits)
        self.assertEqual(fake.quits, [True])


@needs_gnome
class AShot(unittest.TestCase):
    def test_what_the_message_says(self):
        for copied, saved, title in ((True, True, "copied and saved"), (True, False, "copied, not saved"), (False, True, "saved, not copied"),
                                     (False, False, "not copied and not saved"), (None, False, "not saved"), (None, True, "saved"),
                                     (True, None, "copied"), (None, None, "taken")):
            self.assertEqual(app.shot_title(copied, saved), f"Screenshot {title}")

    def test_the_picture_does_not_stay_for_ever(self):
        gone = []
        fake = SimpleNamespace(keeping=0, last=None, tidy_up=lambda: None, withdraw_notification=gone.append, settings=options.Settings(after="mark-up"),
                               window_back=lambda: None, _editor=lambda *_a, **_k: None)
        fake._let_go = lambda: app.App._let_go(fake)
        fake._keep = lambda *what: app.App._keep(fake, *what)
        app.App._deliver(fake, Image.new("RGBA", (9, 9)))
        self.assertEqual(fake.last, (None, None), "the editor has it")
        with mock.patch.object(app, "KEEP_PICTURE", 0):
            for path, message in ((Path("/x.png"), []), (None, ["shot"])):
                fake._keep(Image.new("RGBA", (9, 9)), path)
                turn(1, lambda: not fake.keeping)
                self.assertEqual((fake.last, gone), ((None, path), message))

    def test_the_key_is_named_only_when_there_is_one(self):
        for key, text in (("Print", "Press Print Screen to take it now."), ("", "")):
            told = []
            fake = SimpleNamespace(leaving=0, overlay=None, capture=None, wait=0, settings=SimpleNamespace(delay=3), _almost=lambda: False,
                                   shortcut=SimpleNamespace(current=lambda: key), tell=lambda _k, _t, text, *_: told.append(text))
            app.App.take(fake, "all")
            GLib.source_remove(fake.wait)
            self.assertEqual(told, [text])


# ----- the main window

@needs_gnome
class Thumbnails(unittest.TestCase):
    def test_one_after_another(self):
        now, most, done = [0], [0], []
        guard = threading.Lock()

        def thumbnail(*_):
            with guard:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.02)
            with guard:
                now[0] -= 1
            return None, 0
        items = [recents.Recent(Path(f"/x/{n}.png"), n, False) for n in range(8)]
        fake = SimpleNamespace(thumbs={}, wanted=[], making=False, lock=threading.Lock(), recent_shown=[(i.path, i.changed) for i in items],
                               app=SimpleNamespace(thumbnail=thumbnail))
        fake._make_thumbnails = lambda: window.MainWindow._make_thumbnails(fake)
        for item in items:
            window.MainWindow._thumbnail(fake, item, SimpleNamespace(set_paintable=done.append), None)
        turn(3, lambda: len(fake.thumbs) == 8)
        self.assertEqual((len(fake.thumbs), most[0]), (8, 1))


# ----- small files

class SmallFiles(Folder):
    def test_a_link_to_nothing_does_not_hide_the_others(self):
        (self.folder / "Screenshot 2026-12-28 09-00-00.png").symlink_to(self.folder / "nowhere")
        for second in range(1, 6):
            (self.folder / f"Screenshot 2026-12-28 09-00-0{second}.png").write_bytes(b"x")
        self.assertEqual(len(recents.newest([self.folder])), 5)

    def test_save_as_follows_no_link_that_was_put_there(self):
        target, victim = self.folder / "a.png", self.folder / "victim"
        for name in (".a.png.part", ".a.png (2).part"):
            (self.folder / name).symlink_to(victim)
        naming.replace_file(target, b"new")
        self.assertEqual((target.read_bytes(), target.is_symlink(), victim.exists()), (b"new", False, False))

    def test_settings_that_nobody_can_use(self):
        file = self.folder / "settings.json"
        for bad in ("/home/x\0y", "/home/\ud800", "relative", "/a\nb", 5, None, "/" + "x" * 5000):
            file.write_text(json.dumps({"folder": bad, "record_folder": bad, "default_monitor": bad if bad != "relative" else 1,
                                        "monitors": {"A|B|1": {"name": bad}, "\ud800": {"included": False}}, "after": "save"}))
            found = options.load(self.folder)
            self.assertEqual((found.folder, found.record_folder, found.default_monitor, found.after), ("", "", "", "save"), bad)
            for text in (*found.monitors, *(value["name"] for value in found.monitors.values())):
                text.encode()
        file.write_text("[" * 100000)
        self.assertEqual(options.load(self.folder), options.Settings())
        file.write_text(json.dumps({"folder": f"{TOP}home/ö ü/Bilder"}))
        self.assertEqual(options.load(self.folder).folder, f"{TOP}home/ö ü/Bilder")


# ----- installing and removing. Everything in a made-up home, and with a made-up D-Bus

@linux_only  # install.sh, uninstall.sh and the package's scripts
class Scripts(Folder):
    def setUp(self):
        super().setUp()
        self.home = self.folder / "o'neil \"x\" $HOME `id` 100%"
        self.home.mkdir()
        self.tools = self.folder / "tools"
        self.tools.mkdir()

    def env(self, **more):
        return {"HOME": str(self.home), "PATH": f"{self.tools}:/usr/bin:/bin", "LANG": "C.UTF-8", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere", **more}

    def tool(self, name, text):
        (self.tools / name).write_text("#!/bin/sh\n" + text)
        (self.tools / name).chmod(0o755)

    def bus(self, recording):
        """A D-Bus on which the program runs, and records or not."""
        self.tool("gdbus", f'case "$*" in *NameHasOwner*) echo "(true,)" ;; *Describe*recording*) echo "((true, \'\', [<{str(recording).lower()}>]),)" ;; esac')

    def install(self, where=None):
        return subprocess.run([str(ROOT / "install.sh")], capture_output=True, text=True, env=self.env(), cwd=where or self.folder)

    def test_a_home_with_quote_marks(self):
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        program = self.home / ".local/bin/screenshutter"
        self.assertIn("ScreenShutter", subprocess.run([str(program), "--version"], capture_output=True, text=True, env=self.env()).stdout)
        if app is None:
            return
        start = str(self.home / ".local/share/screenshutter/lib/start.py")
        service = (self.home / ".local/share/dbus-1/services/local.screenshutter.ScreenShutter.service").read_text()
        line = next(text for text in service.splitlines() if text.startswith("Exec="))[5:]
        self.assertEqual(GLib.shell_parse_argv(line)[1], ["/usr/bin/python3", "-I", start, "--service"])
        desktop = GLib.KeyFile()
        desktop.load_from_file(str(self.home / ".local/share/applications/local.screenshutter.ScreenShutter.desktop"), 0)
        self.assertEqual(GLib.shell_parse_argv(desktop.get_string("Desktop Action ruler", "Exec").replace("%%", "%"))[1], [str(program), "ruler"])

    def test_python_files_in_the_current_folder_are_not_run(self):
        trap, marker = self.folder / "Downloads", self.folder / "it ran"
        trap.mkdir()
        for name in ("gi", "PIL", "cairo", "compileall", "json", "os", "screenshutter"):
            (trap / f"{name}.py").write_text(f"open({str(marker)!r}, 'w')\n")
        done = self.install(trap)
        subprocess.run([str(self.home / ".local/bin/screenshutter"), "--help"], capture_output=True, env=self.env(), cwd=trap)
        self.assertFalse(marker.exists())
        self.assertEqual(done.returncode, 0, done.stderr)

    def uninstall(self):
        return subprocess.run([str(ROOT / "uninstall.sh")], capture_output=True, text=True, env=self.env())

    def test_not_removed_while_it_records(self):
        self.install()
        program = self.home / ".local/bin/screenshutter"
        self.bus(True)
        self.assertEqual(self.uninstall().returncode, 1)
        self.assertTrue(program.exists())
        self.assertEqual(self.install().returncode, 1, "and no other version over it")

    def test_an_old_note_does_not_stop_it(self):
        """After a power cut the note stays, and then the program was never started again."""
        self.install()
        note = self.home / ".local/state/screenshutter/recording.json"
        note.parent.mkdir(parents=True)
        note.write_text("{}")
        done = self.uninstall()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse((self.home / ".local/bin/screenshutter").exists() or note.exists())

    def prerm(self, word, answer):
        """The script of the package, with one person signed in, called tester. `answer`: of `screenshutter quit`."""
        (self.folder / "run/1000").mkdir(parents=True, exist_ok=True)
        place = str(self.folder / "run/1000/bus")
        if not os.path.exists(place):
            with socket.socket(socket.AF_UNIX) as made:
                made.bind(place)
        log = self.folder / "asked"
        self.tool("getent", f"echo 'tester:x:1000:1000::{self.folder}/nobody:/bin/sh'")
        self.tool("runuser", f'''echo "$*" >> '{log}'
            case "$*" in *NameHasOwner*) echo "(true,)" ;; *Describe*) echo "((true, '', [<{'true' if answer == 'records' else 'false'}>]),)" ;;
            *"screenshutter quit"*) exit {1 if answer == 'unsaved' else 0} ;; *"key off"*) exit 0 ;; *) exit 1 ;; esac''')
        self.tool("py3clean", "exit 0")
        log.unlink(missing_ok=True)
        text = (ROOT / "packaging/prerm").read_text().replace("/run/user/", f"{self.folder}/run/")
        done = subprocess.run(["sh", "-c", text, "prerm", word, "1.2.0"], capture_output=True, text=True, env=self.env())
        return done.returncode, log.read_text() if log.exists() else ""

    def test_the_package_asks_everybody_who_is_signed_in(self):
        for word in ("remove", "upgrade", "deconfigure", "failed-upgrade"):
            code, asked = self.prerm(word, "yes")
            self.assertEqual((code, "-u tester" in asked and "screenshutter quit" in asked), (0, True), word)
            for answer in ("records", "unsaved"):
                self.assertEqual(self.prerm(word, answer)[0], 1, (word, answer))
        self.assertIn("env -i", asked)

    def test_the_package_gives_nothing_of_the_administrator_away(self):
        self.prerm("remove", "yes")
        log = self.folder / "asked"
        log.unlink()
        text = (ROOT / "packaging/postinst").read_text().replace("/run/user/", f"{self.folder}/run/").replace("/usr/share/screenshutter", "/nowhere")
        subprocess.run(["sh", "-c", text, "postinst", "configure"], env=self.env(), check=True)
        self.assertRegex(log.read_text(), r"-u tester -- env -i HOME=\S+ USER=tester")


if __name__ == "__main__":
    unittest.main()
