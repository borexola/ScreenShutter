"""Where a recording gets its picture and sound from on Windows, and which encoders there are."""
from __future__ import annotations

import ctypes
import uuid

from gi.repository import GLib

from . import monitors as desktop


class Token:
    """On Linux GNOME's permission. Windows asks nothing, so it is always there."""

    def __init__(self, _path):
        pass

    def read(self) -> str:
        return "none needed"

    def forget(self):
        pass


class Share:
    """The monitors in the form that recorder.py knows: (handle, {"position": ...}) for each of them."""

    def __init__(self, _token, _pointer, ready, failed, _ended):
        self.closed = False

        def answer():
            streams = [(handle, {"position": (int(monitor.rect.x), int(monitor.rect.y))})
                       for monitor, handle, _dots in desktop.read()]
            if not self.closed:
                ready(streams, -1) if streams else failed("error", "Windows shows no monitor.")
            return GLib.SOURCE_REMOVE
        GLib.idle_add(answer)

    def close(self):
        self.closed = True


def picture(number: int, _fd: int, node: int, pointer: bool, fps: int) -> str:
    """One monitor. Its pictures are made on the graphics card and fetched from there."""
    return (f"d3d11screencapturesrc name=screen{number} monitor-handle={node} show-cursor={str(pointer).lower()} "
            f"! video/x-raw(memory:D3D11Memory),framerate={fps}/1 ! d3d11download ! video/x-raw,format=BGRA")


def sound(name: str, microphone: bool) -> str:
    """What the computer plays, or the microphone: always the device that Windows uses now."""
    return f"wasapi2src name={name} loopback={str(not microphone).lower()} provide-clock=false low-latency=false"


def sound_devices() -> tuple[bool, bool]:
    """(something to play sound with, something to record it with). Without one GStreamer would end the recording."""
    return _has_device(0), _has_device(1)


def _has_device(direction: int) -> bool:
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx(None, 0)
    found = ctypes.c_void_p()
    kind, wanted = (uuid.UUID(text).bytes_le for text in ("bcde0395-e52f-467c-8e3d-c4579291692e", "a95664d2-9614-4f35-a746-de8db63617e6"))
    if ole32.CoCreateInstance(kind, None, 1, wanted, ctypes.byref(found)):
        return False
    methods = ctypes.cast(ctypes.cast(found, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    device = ctypes.c_void_p()
    get_default = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    there = get_default(methods[4])(found, direction, 0, ctypes.byref(device)) == 0 and bool(device)
    if device:
        table = ctypes.cast(ctypes.cast(device, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        release(table[2])(device)
    release(methods[2])(found)
    return there


def card_encoders(size, fps: int) -> list[tuple[str, str, str]]:
    """The ones besides NVIDIA's: AMD's, Intel's, and through Windows whatever else the card brings."""
    key = fps * 2
    small = max(size) <= 4096
    codec = "h264" if small else "h265"
    return [(f"amf{codec}enc", f"amf{codec}enc rate-control=cqp qp-i=21 qp-p=22 gop-size={key}", codec),
            (f"qsv{codec}enc", f"qsv{codec}enc rate-control=cqp qp-i=21 qp-p=22 gop-size={key} b-frames=0", codec),
            # Windows' own: through the graphics card when it can, otherwise on the processor.
            (f"mf{codec}enc", f"mf{codec}enc rc-mode=qvbr qp-i=18 qp-p=20 gop-size={key}", codec),
            (f"mf{codec}enc", f"mf{codec}enc rc-mode=uvbr bitrate=20000 gop-size={key}", codec)]  # not every card has the first


SOUND_ENCODERS = (("mfaacenc", "mfaacenc bitrate=192000"),)
NEEDED = ("d3d11screencapturesrc", "d3d11download")
NEEDED_FOR_SOUND = ("wasapi2src",)
