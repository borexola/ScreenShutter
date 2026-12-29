"""The video itself: which encoder is used, the pipeline that records, making the MP4 out of the raw file, and the
first picture of a video. Uses GStreamer."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

from .recents import video_kind
from .recording import Pauses, Plan
from .system import WINDOWS

if WINDOWS:
    from .windows import screen

# What each piece comes from, for telling the owner when it is missing.
PACKAGES = {"pipewiresrc": "gstreamer1.0-pipewire", "compositor": "gstreamer1.0-plugins-base",
            "videoconvert": "gstreamer1.0-plugins-base", "videoscale": "gstreamer1.0-plugins-base",
            "videocrop": "gstreamer1.0-plugins-good", "imagefreeze": "gstreamer1.0-plugins-good",
            "matroskamux": "gstreamer1.0-plugins-good", "mp4mux": "gstreamer1.0-plugins-good", "h264parse": "gstreamer1.0-plugins-bad"}
SOUND_PACKAGES = {"pulsesrc": "gstreamer1.0-plugins-good", "audiomixer": "gstreamer1.0-plugins-base",
                  "aacparse": "gstreamer1.0-plugins-good"}

OPENH264_PIXELS = 9_437_184  # that is as large as it can
PARTS = {"mp4": "qtdemux", "mkv": "matroskademux"}  # what takes a file of this kind apart
PICTURE, SOUND = "video/x-h264;video/x-h265", "audio/mpeg"  # what can be in a recording
COLOURS = "video/x-raw,format=(string){NV12,I420}"  # the graphics cards take the first, openh264 only the second


def encoders(size, fps: int) -> list[tuple[str, str, str]]:
    """(element, description with settings, codec), best first: the graphics card (NVIDIA, then Intel and AMD), then
    openh264, which anybody may use. x264 has a licence that would count for the whole program, so it does not come with
    it; when somebody has it installed, it does what is left. A graphics card does H.264 only up to 4096 pixels, so a
    picture of several monitors side by side is made in H.265 there."""
    key = fps * 2  # a full picture every 2 seconds, for quick seeking and little loss after a crash
    card = f"preset=p4 tune=high-quality rc-mode=vbr const-quality=22 bitrate=0 gop-size={key}"
    other = f"rate-control=cqp qpi=21 qpp=23 key-int-max={key} b-frames=0"
    speed = "ultrafast" if size[0] * size[1] * fps > 250_000_000 else "veryfast"
    # No pictures out of order (bframes): Matroska does not keep what the MP4 needs to sort them again.
    if max(size) <= 4096:
        found = [("nvh264enc", f"nvh264enc {card}", "h264"), ("vah264enc", f"vah264enc {other}", "h264"),
                 ("vah264lpenc", f"vah264lpenc {other}", "h264")]
    else:
        found = [("nvh265enc", f"nvh265enc {card}", "h265"), ("vah265enc", f"vah265enc {other}", "h265"),
                 ("vah265lpenc", f"vah265lpenc {other}", "h265")]
    if WINDOWS:
        found += screen.card_encoders(size, fps)
    x264 = ("x264enc", f"x264enc pass=quant quantizer=21 speed-preset={speed} bframes=0 key-int-max={key}", "h264")
    free = ("videoconvert ! " if WINDOWS else "") + f"openh264enc bitrate=30000000 max-bitrate=60000000 complexity=low gop-size={key}"
    pixels = size[0] * size[1]
    if pixels <= OPENH264_PIXELS:
        return [*found, ("openh264enc", free, "h264"), x264]
    factor = (OPENH264_PIXELS / pixels) ** 0.5
    width, height = (int(side * factor) // 2 * 2 for side in size)
    smaller = f"videoscale n-threads=4 ! video/x-raw,width={width},height={height},pixel-aspect-ratio=1/1 ! {free}"
    return [*found, x264, ("openh264enc", smaller, "h264")]


def missing_packages(sound: bool) -> list[str]:
    Gst.init(None)
    needed = {**PACKAGES, **(SOUND_PACKAGES if sound else {})}
    if WINDOWS:  # all of it comes with the program
        needed = {name: name for name in needed if name not in ("pipewiresrc", "pulsesrc")} \
            | {name: name for name in screen.NEEDED + (screen.NEEDED_FOR_SOUND if sound else ())}
    gone = {package for name, package in needed.items() if Gst.ElementFactory.find(name) is None}
    if not any(Gst.ElementFactory.find(name) for name, _, _ in encoders((1920, 1080), 30)):
        gone.add("gstreamer1.0-plugins-bad")
    if sound and aac() is None:
        gone.add("gstreamer1.0-libav")
    return sorted(gone)


def aac() -> str | None:
    return next((text for name, text in (*(screen.SOUND_ENCODERS if WINDOWS else ()), ("voaacenc", "voaacenc bitrate=192000"),
                                         ("avenc_aac", "avenc_aac bitrate=192000"))
                 if Gst.ElementFactory.find(name)), None)


def run(description: str, seconds: float) -> str:
    """Runs a pipeline to its end. Returns '' or what went wrong."""
    try:
        pipeline = Gst.parse_launch(description)
    except GLib.Error as error:
        return error.message
    try:
        pipeline.set_state(Gst.State.PLAYING)
        message = pipeline.get_bus().timed_pop_filtered(
            int(seconds * Gst.SECOND) if seconds else Gst.CLOCK_TIME_NONE, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        if message is None:
            return "it took too long"
        return message.parse_error()[0].message if message.type == Gst.MessageType.ERROR else ""
    finally:
        pipeline.set_state(Gst.State.NULL)


def pace(size, fps: int, text: str, codec: str) -> float:
    """How many pictures a second an encoder makes of this size; 0 when it does not work."""
    caps = f"{COLOURS},width={size[0]},height={size[1]},framerate={fps}/1"
    count, times = 20, []
    try:
        pipeline = Gst.parse_launch(f"videotestsrc num-buffers=1 ! {caps} ! imagefreeze num-buffers={count} "
                                    f"! queue name=start ! {text} ! {codec}parse ! fakesink name=end sync=false")
    except GLib.Error:
        return 0
    try:
        # From the first one going in: some hand over all of them together at the end.
        pipeline.get_by_name("start").get_static_pad("src").add_probe(
            Gst.PadProbeType.BUFFER, lambda *_: (times.append(time.monotonic()), Gst.PadProbeReturn.OK)[1])
        pipeline.set_state(Gst.State.PLAYING)
        message = pipeline.get_bus().timed_pop_filtered(8 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        if message is None or message.type == Gst.MessageType.ERROR or not times:
            return 0
        return count / max(time.monotonic() - times[0], 0.001)
    finally:
        pipeline.set_state(Gst.State.NULL)


paces: dict = {}  # what was measured since the program started


def choose(candidates, fps: int, works, measure):
    """The first of the candidates that works and keeps up. NVIDIA's always does. The small graphics part of a
    processor can be slower than the processor itself, so the others are measured. When none keeps up, the fastest is
    taken, but one that makes the picture smaller only when nothing else works."""
    slow, smaller = [], []
    for one in candidates:
        if "videoscale" in one[1]:
            smaller.append(one)
        elif one[0].startswith("nv"):
            if works(one):
                return one
        else:
            speed = measure(one)
            if speed >= fps * 1.2:
                return one
            if speed:
                slow.append((speed, one))
    if slow:
        return max(slow, key=lambda pair: pair[0])[1]
    return next((one for one in smaller if works(one)), None)


def pick_encoder(size, fps, skip=()) -> tuple[str, str, str] | None:
    """The best one that really works right now, tried on a few pictures of the real size: a graphics card can be
    there and still refuse (driver changed, too many recordings, size)."""
    Gst.init(None)

    def works(one):
        caps = f"{COLOURS},width={size[0]},height={size[1]},framerate={fps}/1"
        return not run(f"videotestsrc num-buffers=3 ! {caps} ! {one[1]} ! {one[2]}parse ! fakesink", 8)

    def measure(one):
        key = (one[0], tuple(size), fps)
        if not paces.get(key):
            paces[key] = pace(size, fps, one[1], one[2])
        return paces[key]
    return choose([one for one in encoders(size, fps) if one[0] not in skip and Gst.ElementFactory.find(one[0])],
                  fps, works, measure)


class Video:
    """One running recording. It starts closed: nothing is written until `open()`. `problem(text, source)` is called
    on the main thread when something breaks while it runs; `source` is the name of the monitor's socket, or ''."""

    def __init__(self, plan: Plan, nodes: dict, fd: int, fps: int, encoder, path: Path, computer: bool,
                 microphone: bool, problem, pointer: bool = True):
        Gst.init(None)
        self.plan, self.problem, self.path = plan, problem, path
        self.pauses = Pauses(fps)
        self.pauses.pause(0)
        self.lock = threading.Lock()
        self.waiting = {item.monitor.connector for item in plan.inputs}
        self.opened = self.ending = self.failed = False
        self.ended: set = set()
        self.end = None
        self.frames = 0
        width, height = plan.size
        # Not ignore-inactive-pads: with it the mixers end the stream when their clock runs before the first picture.
        parts = ["compositor name=mix background=black "
                 + " ".join(f"sink_{i}::xpos={item.at[0]} sink_{i}::ypos={item.at[1]}" for i, item in enumerate(plan.inputs))
                 + f" ! video/x-raw,format=BGRx,width={width},height={height},framerate={fps}/1 "
                 # An encoder that is too slow makes us skip pictures here; the rest stays on time and nothing is cut off.
                 "! queue name=picture leaky=downstream max-size-buffers=12 max-size-bytes=0 max-size-time=0 "
                 "! videoconvert n-threads=4 chroma-resampler=linear dither=none "
                 f"! {COLOURS},colorimetry=bt709 "
                 f"! {encoder[1]} ! {encoder[2]}parse config-interval=-1 ! queue max-size-bytes=0 max-size-buffers=0 "
                 "! matroskamux name=mux writing-app=ScreenShutter min-index-interval=1000000000 ! filesink name=file buffer-mode=unbuffered"]
        for i, item in enumerate(plan.inputs):
            left, top, right, bottom = item.crop
            node = nodes[item.monitor.connector]
            parts.append((screen.picture(i, fd, node, pointer, fps) if WINDOWS else
                          f"pipewiresrc name=screen{i} fd={fd} path={node} do-timestamp=true keepalive-time=1000 ! video/x-raw")
                + " ! videoconvert ! videoscale ! "
                f"video/x-raw,format=BGRx,width={item.size[0]},height={item.size[1]},pixel-aspect-ratio=1/1 "
                f"! videocrop left={left} top={top} right={item.size[0] - right} bottom={item.size[1] - bottom} "
                f"! queue max-size-buffers=3 leaky=downstream ! mix.sink_{i}")
        if WINDOWS:  # a PC without a speaker or a microphone still records the picture
            speaker_there, microphone_there = screen.sound_devices()
            computer, microphone = computer and speaker_there, microphone and microphone_there
        self.sound = computer or microphone
        if self.sound:
            form = "audio/x-raw,format=F32LE,rate=48000,channels=2"
            parts.append(f"audiomixer name=sound ! {form} ! queue ! audioconvert ! {aac()} "
                         "! aacparse ! queue max-size-bytes=0 max-size-buffers=0 ! mux.")
            # Silence keeps the sound going while nothing plays.
            parts.append(f"audiotestsrc is-live=true wave=silence ! {form} ! queue ! sound.")
            for wanted, device in ((computer, "@DEFAULT_MONITOR@"), (microphone, "@DEFAULT_SOURCE@")):
                if wanted:
                    name = "sound" + device.strip("@").lower()
                    parts.append((screen.sound(name, device == "@DEFAULT_SOURCE@") if WINDOWS else
                                  f"pulsesrc name={name} device={device} client-name=ScreenShutter provide-clock=false ")
                                 + f" ! audioconvert ! audioresample ! {form} ! queue ! sound.")
        self.pipeline = Gst.parse_launch("  ".join(parts))
        # The clock of the computer, not the one of a sound device: that one stands still while the device sleeps.
        self.pipeline.use_clock(Gst.SystemClock.obtain())
        self.pipeline.get_by_name("file").set_property("location", str(path))
        for i, item in enumerate(plan.inputs):
            pad = self.pipeline.get_by_name(f"screen{i}").get_static_pad("src")
            pad.add_probe(Gst.PadProbeType.BUFFER, self._first_picture, item.monitor.connector)
        for name in ("mix", "sound") if self.sound else ("mix",):
            self.pipeline.get_by_name(name).get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, self._gate, name)
        self.bus = self.pipeline.get_bus()
        self.bus.add_signal_watch()
        self.signal = self.bus.connect("message", self._message)
        self.finished = None

    def start(self):
        self.pipeline.set_state(Gst.State.PLAYING)

    # ----- called from GStreamer's own threads

    def _first_picture(self, _pad, _info, connector):
        with self.lock:
            self.waiting.discard(connector)
        return Gst.PadProbeReturn.REMOVE

    def _gate(self, pad, info, name):
        """Lets a picture or a piece of sound through with its place in the recording, or drops it."""
        with self.lock:
            buffer = info.get_buffer()
            over = self.ending and (self.end is None or buffer.pts >= self.end)
            if over:
                first = name not in self.ended
                self.ended.add(name)
            else:
                place = self.pauses.place(buffer.pts)
        if over:
            if first:
                pad.push_event(Gst.Event.new_eos())
            return Gst.PadProbeReturn.DROP
        if place is None:
            return Gst.PadProbeReturn.DROP
        buffer.pts = place
        buffer.dts = Gst.CLOCK_TIME_NONE
        if name == "mix":
            self.frames += 1
        return Gst.PadProbeReturn.OK

    # ----- called by the recorder

    def _now(self) -> int:
        clock = self.pipeline.get_clock()
        return max(0, clock.get_time() - self.pipeline.get_base_time()) if clock else 0

    @property
    def ready(self) -> bool:
        """Every monitor has delivered its first picture."""
        with self.lock:
            return not self.waiting

    def go_on(self):
        with self.lock:
            self.pauses.resume(self._now())

    def pause(self):
        with self.lock:
            self.pauses.pause(self._now())

    def finish(self, finished):
        """Closes the file properly, then calls finished(). A stuck pipeline is ended after a while; what is in the
        file by then can be played."""
        self.finished = finished
        with self.lock:  # what was on the screen up to now still goes in, even when it comes a little late
            self.end = None if self.pauses.paused else self._now()
            self.ending = True
        GLib.timeout_add_seconds(15, self._done)
        if self.failed:
            GLib.timeout_add_seconds(2, self._done)

    def _done(self):
        finished, self.finished = self.finished, None
        if finished is not None:
            self.close()
            finished()
        return GLib.SOURCE_REMOVE

    def _message(self, _bus, message):
        if message.type == Gst.MessageType.EOS:
            self._done()
        elif message.type == Gst.MessageType.ERROR and not self.failed:
            self.failed = True
            error, _details = message.parse_error()
            source, item = message.src, ""
            for i, wanted in enumerate(self.plan.inputs):
                if source is not None and source.get_name() == f"screen{i}":
                    item = wanted.monitor.connector
            self.problem(error.message, item)

    def close(self):
        """The pipeline knows the bus, the bus knows us, and we know both: nobody would ever clean that up, with the
        encoder on the graphics card and all its files still open. So all of it is let go of here."""
        if self.pipeline is None:
            return
        self.bus.remove_signal_watch()
        self.bus.disconnect(self.signal)
        self.pipeline.set_state(Gst.State.NULL)
        self.pipeline = self.bus = None


# ----- files

# GStreamer looks into a file to find out what it is, and it takes a list of addresses for a video too, which it then
# fetches. So it never gets to choose here: the file has to begin like an MP4 or an MKV, it is taken apart by the one
# part for that kind, and only what recordings have inside goes on to a decoder. Nothing in here can reach a network.

def taken_apart(path: Path) -> str:
    """The beginning of a pipeline for a recording: its picture. ValueError when it is no such file."""
    kind = video_kind(path)
    if not kind:
        raise ValueError("It is not an MP4 or MKV video.")
    return f'filesrc name=file ! {PARTS[kind]} name=parts  parts.video_0 ! queue ! capsfilter caps="{PICTURE}" ! '


def length(path: Path) -> float:
    """Seconds, 0 when it cannot be told."""
    return first_frame(path, picture=False)[1]


def codec_of(path: Path) -> tuple[str, bool]:
    """('h264' or 'h265', has sound) of one of our own raw files."""
    Gst.init(None)
    pipeline = Gst.parse_launch("filesrc name=file ! matroskademux name=parts")
    pipeline.get_by_name("file").set_property("location", str(path))
    found = {}
    complete = threading.Event()
    parts = pipeline.get_by_name("parts")

    def added(_element, pad):
        found[pad.get_name()] = (pad.get_current_caps() or pad.query_caps(None)).to_string()
        sink = Gst.ElementFactory.make("fakesink")
        sink.set_property("async", False)
        pipeline.add(sink)
        sink.sync_state_with_parent()
        pad.link(sink.get_static_pad("sink"))
    signals = parts.connect("pad-added", added), parts.connect("no-more-pads", lambda *_: complete.set())
    pipeline.set_state(Gst.State.PAUSED)
    complete.wait(10)
    pipeline.set_state(Gst.State.NULL)
    for signal in signals:  # `added` knows the pipeline, which would keep both of them for ever
        parts.disconnect(signal)
    video = next((text for name, text in found.items() if name.startswith("video")), "")
    return "h265" if "h265" in video else "h264" if "h264" in video else "", any(n.startswith("audio") for n in found)


def to_mp4(raw: Path, target: Path) -> str:
    """The same picture and sound in an MP4, nothing is encoded again. Returns '' or what went wrong."""
    codec, sound = codec_of(raw)
    if not codec:
        return "the raw file has no picture in it"
    Gst.init(None)
    pipeline = Gst.parse_launch(
        f"filesrc name=raw ! matroskademux name=parts  parts.video_0 ! queue max-size-bytes=0 max-size-buffers=0 "
        f"max-size-time=5000000000 ! {codec}parse ! mp4mux name=mux ! filesink name=file "
        + ("parts.audio_0 ! queue max-size-bytes=0 max-size-buffers=0 max-size-time=5000000000 ! aacparse ! mux." if sound else ""))
    pipeline.get_by_name("raw").set_property("location", str(raw))
    pipeline.get_by_name("file").set_property("location", str(target))
    try:
        pipeline.set_state(Gst.State.PLAYING)
        message = pipeline.get_bus().timed_pop_filtered(Gst.CLOCK_TIME_NONE, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        if message.type == Gst.MessageType.ERROR:
            return message.parse_error()[0].message
    finally:
        pipeline.set_state(Gst.State.NULL)
    return "" if length(target) > 0 else "the MP4 could not be read back"


class Player:
    """Plays a recording into something GTK can draw. LookupError when a part for that is not installed, ValueError when
    it is no recording.
    `ready(size)` when the first picture is there, `changed()` when it plays or stops, `failed(text)` when it breaks."""

    def __init__(self, path: Path, ready, changed, failed):
        Gst.init(None)
        if not all(map(Gst.ElementFactory.find, ("gtk4paintablesink", "capssetter"))):
            raise LookupError("gstreamer1.0-gtk4")
        begin = taken_apart(path)
        self.ready, self.changed, self.failed = ready, changed, failed
        self.playing = self.ended = self.started = self.seeking = False
        self.wanted = None  # where to go once the last jump has arrived
        # Plain memory and the processor: a graphics card that is busy with a game is left alone.
        # The colours are those of the screen (sRGB); GTK would take the usual mark of a video, BT.709, at its word and
        # make dark ones lighter.
        self.pipeline = Gst.parse_launch(begin + "decodebin force-sw-decoders=true ! videoconvert ! capssetter "
                                         "caps=video/x-raw,colorimetry=2:3:7:1 ! capsfilter caps=video/x-raw "
                                         "! gtk4paintablesink name=screen")
        self.pipeline.get_by_name("file").set_property("location", str(path))
        self.parts = self.pipeline.get_by_name("parts")
        self.added = self.parts.connect("pad-added", self._sound)
        self.screen = self.pipeline.get_by_name("screen")
        self.paintable = self.screen.get_property("paintable")
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        self.signal = bus.connect("message", self._message)
        self.pipeline.set_state(Gst.State.PAUSED)

    def _sound(self, _parts, pad):
        """Not every recording has sound, and not every computer can play it; the picture comes without it as well."""
        caps = pad.get_current_caps()
        decoders = Gst.ElementFactory.list_get_elements(Gst.ELEMENT_FACTORY_TYPE_DECODER, Gst.Rank.MARGINAL)
        if caps is None or not caps.can_intersect(Gst.Caps.from_string(SOUND)) \
                or not Gst.ElementFactory.list_filter(decoders, caps, Gst.PadDirection.SINK, False):
            return
        sound = Gst.parse_bin_from_description(f"queue ! capsfilter caps={SOUND} ! decodebin ! audioconvert ! audioresample "
                                               "! autoaudiosink", True)
        self.pipeline.add(sound)
        sound.sync_state_with_parent()
        pad.link(sound.get_static_pad("sink"))

    def _message(self, _bus, message):
        if message.type == Gst.MessageType.ERROR:
            self.playing = False
            self.failed(message.parse_error()[0].message)
        elif message.type == Gst.MessageType.EOS:
            self.playing, self.ended = False, True
            self.pipeline.set_state(Gst.State.PAUSED)
            self.changed()
        elif message.type == Gst.MessageType.ASYNC_DONE:
            self.seeking = False
            if not self.started:
                caps = self.screen.get_static_pad("sink").get_current_caps()
                if caps is None:
                    self.failed("there is no picture in it")
                    return
                self.started = True
                self.ready((caps.get_structure(0).get_value("width"), caps.get_structure(0).get_value("height")))
            elif self.wanted is not None:
                self.seek(self.wanted)
            elif not self.playing:
                self.changed()

    def where(self) -> tuple[float, float]:
        """(now, length) in seconds."""
        known, length = self.pipeline.query_duration(Gst.Format.TIME)
        length = length / Gst.SECOND if known and length > 0 else 0.0
        if self.wanted is not None:
            return min(self.wanted, length), length
        known, now = self.pipeline.query_position(Gst.Format.TIME)
        return length if self.ended else min(max(0, now) / Gst.SECOND, length) if known else 0.0, length

    def toggle(self):
        if self.ended and not self.playing:
            self.seek(0)
        self.playing = not self.playing
        self.pipeline.set_state(Gst.State.PLAYING if self.playing else Gst.State.PAUSED)
        self.changed()

    def seek(self, seconds: float):
        """One jump at a time, and always to the last place that was asked for, so that dragging stays smooth."""
        self.ended = False
        if self.seeking:
            self.wanted = seconds
            return
        self.wanted = None
        self.seeking = self.pipeline.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                                                 int(seconds * Gst.SECOND))

    def close(self):
        self.playing = False
        bus = self.pipeline.get_bus()
        bus.disconnect(self.signal)
        bus.remove_signal_watch()
        self.parts.disconnect(self.added)
        self.pipeline.set_state(Gst.State.NULL)


def first_frame(path: Path, picture=True):
    """(picture or None, seconds)."""
    Gst.init(None)
    try:
        begin = taken_apart(path)
    except ValueError:
        return None, 0.0
    # On the processor, or a small picture in the window would take hundreds of MB on the graphics card. Only when it
    # has nothing for this kind of video, whatever there is.
    found = _first_frame(path, picture, begin + "decodebin force-sw-decoders=true")
    return found if found[1] else _first_frame(path, picture, begin + "decodebin")


def _one_thread(_bin, _parent, element):
    """One frame needs one thread. By default a decoder starts one per core, each with its own frames: hundreds of MB."""
    if element.find_property("max-threads") is not None:
        element.set_property("max-threads", 1)


def _first_frame(path, picture, begin):
    from PIL import Image
    pipeline = Gst.parse_launch(f"{begin} ! videoconvert ! videoscale "
                                "! video/x-raw,format=RGB,pixel-aspect-ratio=1/1 ! appsink name=out sync=false max-buffers=1")
    pipeline.get_by_name("file").set_property("location", str(path))
    pipeline.connect("deep-element-added", _one_thread)
    try:
        pipeline.set_state(Gst.State.PAUSED)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            message = pipeline.get_bus().timed_pop_filtered(Gst.SECOND, Gst.MessageType.ASYNC_DONE | Gst.MessageType.ERROR)
            if message is not None:
                break
        if message is None or message.type == Gst.MessageType.ERROR:
            return None, 0.0
        known, duration = pipeline.query_duration(Gst.Format.TIME)
        seconds = duration / Gst.SECOND if known and duration > 0 else 0.0
        if not picture:
            return None, seconds or 0.001
        sample = pipeline.get_by_name("out").emit("pull-preroll")
        caps, buffer = sample.get_caps().get_structure(0), sample.get_buffer()
        width, height = caps.get_value("width"), caps.get_value("height")
        done, info = buffer.map(Gst.MapFlags.READ)
        try:
            stride = (width * 3 + 3) // 4 * 4
            return Image.frombytes("RGB", (width, height), bytes(info.data), "raw", "RGB", stride), seconds
        finally:
            buffer.unmap(info)
    finally:
        pipeline.set_state(Gst.State.NULL)
