"""Finds QR codes in a picture, on this computer only, with the ZBar library. No GTK in here. What a code says is only
returned: nothing is ever opened by itself."""
from __future__ import annotations

import ctypes
import ipaddress
import re
import sys
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageOps

LIBRARIES = {"win32": ("libzbar-64.dll", "libzbar-0.dll")}.get(sys.platform, ("libzbar.so.0",))
QR, ENABLE = 64, 0
Y800 = int.from_bytes(b"Y800", "little")


def host(name: str) -> str:
    """The name of a website the way it is looked up, or '' when browsers could take it for something else. Letters that
    are not plain English ones become xn--…, because some of them look the same."""
    if "%" in name or name != unicodedata.normalize("NFKC", name):
        return ""
    if ":" in name:
        try:
            return f"[{ipaddress.IPv6Address(name)}]"
        except ValueError:
            return ""
    if any(not (c.isalnum() or c in "-._" or unicodedata.category(c)[0] == "M") or c in "ßς" for c in name):
        return ""  # the last two are other names in newer rules than in older ones
    try:
        plain = name if name.isascii() else name.encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    if not re.fullmatch(r"[a-z0-9_-]{1,63}(\.[a-z0-9_-]{1,63})*\.?", plain) or len(plain) > 253:
        return ""
    if re.fullmatch(r"\d+|0x[0-9a-f]*", plain.rstrip(".").rpartition(".")[2]):  # 3232235777 is an address as well
        try:
            return str(ipaddress.IPv4Address(plain))
        except ValueError:
            return ""
    return plain


@dataclass(frozen=True)
class Code:
    text: str
    box: tuple[int, int, int, int]  # where it is in the picture

    @property
    def address(self) -> str:
        """The web address in it, or '' when it is something else, or when it is not certain where it leads: browsers
        read some of them differently, and what stands before an @ is only there to deceive."""
        text = self.text.strip()
        if any(c == "\\" or c.isspace() or unicodedata.category(c).startswith("C") for c in text):
            return ""
        try:
            parts = urlsplit(text)
            where = host(parts.hostname or "")
            if parts.scheme not in ("http", "https") or not where or "@" in parts.netloc or parts.port == 0:
                return ""
            return parts._replace(netloc=where + (f":{parts.port}" if parts.port else "")).geturl()
        except ValueError:
            return ""

    @property
    def site(self) -> str:
        """Where the address leads."""
        return host(urlsplit(self.address).hostname) if self.address else ""

    @property
    def doubtful(self) -> bool:
        """It wants to be a web address."""
        return not self.address and re.match(r"\s*https?:", self.text, re.IGNORECASE) is not None

    @property
    def shown(self) -> str:
        """For the screen. Signs that cannot be seen, or that turn the direction of the text around, become visible."""
        return "".join("�" if unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs") and c not in "\n\t" else c for c in self.text)


def _library():
    for name in LIBRARIES:
        try:
            library = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        return None
    handle, number, size = ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong
    for name, result, arguments in (
            ("image_scanner_create", handle, []), ("image_scanner_destroy", None, [handle]),
            ("image_scanner_set_config", number, [handle, number, number, number]),
            ("scan_image", number, [handle, handle]), ("image_create", handle, []), ("image_destroy", None, [handle]),
            ("image_set_format", None, [handle, size]), ("image_set_size", None, [handle, ctypes.c_uint, ctypes.c_uint]),
            ("image_set_data", None, [handle, ctypes.c_char_p, size, handle]), ("image_first_symbol", handle, [handle]),
            ("symbol_next", handle, [handle]), ("symbol_get_data", handle, [handle]),
            ("symbol_get_data_length", ctypes.c_uint, [handle]), ("symbol_get_loc_size", ctypes.c_uint, [handle]),
            ("symbol_get_loc_x", number, [handle, ctypes.c_uint]), ("symbol_get_loc_y", number, [handle, ctypes.c_uint])):
        function = getattr(library, "zbar_" + name)
        function.restype, function.argtypes = result, arguments
    return library


def available() -> bool:
    return _library() is not None


def _scan(library, grey: Image.Image) -> list[Code]:
    data, found = grey.tobytes(), []
    scanner, image = library.zbar_image_scanner_create(), library.zbar_image_create()
    try:
        library.zbar_image_scanner_set_config(scanner, 0, ENABLE, 0)
        library.zbar_image_scanner_set_config(scanner, QR, ENABLE, 1)
        library.zbar_image_set_format(image, Y800)
        library.zbar_image_set_size(image, grey.width, grey.height)
        library.zbar_image_set_data(image, data, len(data), None)
        library.zbar_scan_image(scanner, image)
        symbol = library.zbar_image_first_symbol(image)
        while symbol:
            text = ctypes.string_at(library.zbar_symbol_get_data(symbol), library.zbar_symbol_get_data_length(symbol))
            corners = [(library.zbar_symbol_get_loc_x(symbol, i), library.zbar_symbol_get_loc_y(symbol, i))
                       for i in range(library.zbar_symbol_get_loc_size(symbol))] or [(0, 0)]
            across, down = zip(*corners)
            found.append(Code(text.decode("utf-8", "replace"), (min(across), min(down), max(across), max(down))))
            symbol = library.zbar_symbol_next(symbol)
    finally:
        library.zbar_image_destroy(image)
        library.zbar_image_scanner_destroy(scanner)
    return found


def find(image: Image.Image) -> list[Code]:
    """The codes in a picture, from top to bottom, each one once."""
    library = _library()
    if library is None:
        return []
    if image.mode == "RGBA":
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        image = flat
    grey, edge = image.convert("L"), 24
    larger = 2 if grey.width * grey.height < 6_000_000 else 1
    found = {}
    for one in (grey, ImageOps.invert(grey)):  # white on black as well
        # A code that fills the picture has no empty edge around it, and it needs one.
        one = ImageOps.expand(one, edge, 255)
        if larger > 1:
            one = one.resize((one.width * larger, one.height * larger), Image.Resampling.NEAREST)
        for code in _scan(library, one):
            found.setdefault(code.text, Code(code.text, tuple(value // larger - edge for value in code.box)))
        if found:
            break
    return sorted(found.values(), key=lambda code: (code.box[1], code.box[0]))


def without(image: Image.Image, codes: list[Code]) -> Image.Image:
    """The picture with the codes painted over, or their dots would be read as letters."""
    if not codes:
        return image
    image = image.convert("RGB")
    draw = ImageDraw.Draw(image)
    for left, top, right, bottom in (code.box for code in codes):
        room = max(4, (right - left) // 12)
        box = left - room, top - room, right + room, bottom + room
        draw.rectangle(box, fill=image.getpixel((max(0, min(image.width - 1, left - room // 2)), max(0, min(image.height - 1, top - room // 2)))))
    return image
