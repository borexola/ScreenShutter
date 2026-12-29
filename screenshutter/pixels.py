"""Work on the pixels themselves: cutting a shot out of the desktop picture, writing PNG, and hiding something for
good. Uses Pillow only."""
from __future__ import annotations

import io
import math
import os
import random
import stat

from PIL import Image, ImageOps

from .geometry import Shot

COLOUR_STEP = 32
KINDS = ("PNG", "JPEG", "WEBP")  # Pillow knows 40 more, and starts other programs for some of them
MOST_PIXELS = 4 * 7680 * 4320  # four 8K monitors. A file of 20 KB can say that it is much larger, and fill the memory
MOST_BYTES = 512 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = None  # Pillow's own limit only gives a warning at first; `_look` has ours


def read(path) -> bytes:
    """A picture file. OSError, or ValueError for something that only looks like one: a pipe would never end."""
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise ValueError("It is not a file.")
    handle = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(handle, "rb") as file:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            raise ValueError("It is not a file.")
        data = file.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        raise ValueError("The file is too large.")
    return data


def _look(data: bytes, use, most: int = MOST_PIXELS):
    """`use(image)` with the picture, of which only the size is known until something in it is needed. ValueError when it
    is damaged or not a picture. Pillow has a different error for every kind of damage."""
    try:
        with Image.open(io.BytesIO(data), formats=KINDS) as image:
            large = image.width * image.height > most
            if not large:
                return use(image)
    except MemoryError:
        raise
    except Exception as error:
        raise ValueError("It is damaged, or not a picture.") from error
    raise ValueError("The picture is too large.")


def load_bytes(data: bytes, most: int = MOST_PIXELS) -> Image.Image:
    return _look(data, lambda image: image.convert("RGBA"), most)


def thumbnail(data: bytes, size) -> Image.Image:
    """Only the small one is kept, and a JPEG is not even unpacked in its full size."""
    def small(image):
        image.draft("RGB", (size[0] * 2, size[1] * 2))
        if image.mode not in ("RGB", "RGBA", "L"):
            image = image.convert("RGBA")
        return fitted(image, size)
    return _look(data, small)


def fitted(image: Image.Image, size) -> Image.Image:
    return ImageOps.fit(image, size, method=Image.Resampling.BICUBIC, centering=(0.5, 0.3), bleed=0)


def cut(picture: Image.Image, shot: Shot) -> Image.Image:
    """The shot, pixel for pixel. Places where there is no monitor stay transparent."""
    if len(shot.pieces) == 1 and shot.pieces[0].at == (0, 0):
        piece = shot.pieces[0]
        if _is_original_size(piece) and (piece.crop[2] - piece.crop[0], piece.crop[3] - piece.crop[1]) == shot.size:
            left, top = piece.source[:2]
            return picture.crop((left + piece.crop[0], top + piece.crop[1], left + piece.crop[2], top + piece.crop[3]))
    result = Image.new("RGBA", shot.size, (0, 0, 0, 0))
    for piece in shot.pieces:
        part = picture.crop(piece.source)
        if not _is_original_size(piece):
            part = part.resize(piece.size, Image.Resampling.BOX)
        result.paste(part.crop(piece.crop), piece.at)
    return result


def _is_original_size(piece) -> bool:
    return (piece.source[2] - piece.source[0], piece.source[3] - piece.source[1]) == piece.size


def png(image: Image.Image) -> bytes:
    if image.getextrema()[3] == (255, 255):
        image = image.convert("RGB")  # nothing transparent: smaller, and every program can read it
    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=4)
    return buffer.getvalue()


FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
LONGEST = {"JPEG": 65500, "WEBP": 16383}  # what these formats can do


def encode(image: Image.Image, ending: str) -> bytes:
    """For Save as. JPEG has no transparency, so empty places become white there. ValueError when it is too large."""
    kind = FORMATS[ending.lower()]
    if max(image.size) > LONGEST.get(kind, math.inf):
        raise ValueError(f"{'WebP' if kind == 'WEBP' else kind} goes only up to {LONGEST[kind]} pixels a side. Choose PNG")
    if kind == "PNG":
        return png(image)
    buffer = io.BytesIO()
    if kind == "JPEG":
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        flat.save(buffer, "JPEG", quality=94, subsampling=0)
    else:
        image.save(buffer, "WEBP", quality=94, method=4)
    return buffer.getvalue()


def average(image: Image.Image) -> tuple[int, int, int]:
    """One rough colour for a whole region."""
    pixel = image.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    return tuple(min(255, round(channel / COLOUR_STEP) * COLOUR_STEP) for channel in pixel)


def made_up_blocks(size, colour, seed: int) -> Image.Image:
    """Blocks for covering something up. A real blur or pixelation can be calculated back to the text under it,
    so nothing of the picture is used here except one rough colour: the pattern itself is random."""
    width, height = size
    block = max(6, min(26, min(width, height) // 3))
    across, down = math.ceil(width / block), math.ceil(height / block)
    chance = random.Random(seed)
    middle = [min(215, max(40, channel)) for channel in colour]
    small = Image.new("RGBA", (across, down))
    small.putdata([tuple(channel + shift for channel in middle) + (255,)
                   for shift in (chance.randint(-34, 34) for _ in range(across * down))])
    return small.resize((across * block, down * block), Image.Resampling.NEAREST).crop((0, 0, width, height))
