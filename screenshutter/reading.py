"""Reads the text in a picture, on this computer only, with the Tesseract library. Nothing is written anywhere.

No GTK in here. `read()` takes a second or so, so it belongs in a thread."""
from __future__ import annotations

import ctypes
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import median, median_low

from PIL import Image, ImageChops, ImageFilter, ImageOps

DATA = Path(__file__).with_name("data") / "tessdata"
LANGUAGE = "eng"
LIBRARIES = {"win32": ("libtesseract-5.5.dll", "libtesseract-5.dll", "tesseract55.dll", "tesseract54.dll")}.get(
    sys.platform, ("libtesseract.so.5",))
STEP, AROUND = 4, 7  # for finding the background: one point per STEP pixels, and how many of them decide together
LARGEST = 28_000_000  # pixels given to Tesseract; a whole monitor is enlarged less than a small area
STRAIGHT = str.maketrans("‘’“”", "''\"\"")  # which of them it was is a guess, and a command needs the straight ones
SURE, SURE_LINE = 25, 55  # out of 100, for a word and for a whole line. Below that it is a picture, not letters


class Unavailable(Exception):
    """This computer cannot do it. The text is for the owner."""


@dataclass(frozen=True)
class Word:
    block: int  # one column or paragraph on the screen
    line: tuple
    left: int
    top: int
    right: int
    bottom: int
    text: str
    sure: float = 100.0

    @property
    def height(self):
        return self.bottom - self.top


# ----- the picture: dark letters on white, large enough

def prepare(image: Image.Image) -> Image.Image:
    """What differs from the background around it becomes black, everything else white. So it does not matter whether a
    part of the picture is light, dark or coloured."""
    if image.mode == "RGBA":
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        image = flat
    image = image.convert("RGB")
    ground = image.reduce(STEP).filter(ImageFilter.MedianFilter(AROUND))

    def whole(small):
        return small.resize((small.width * STEP, small.height * STEP), Image.Resampling.NEAREST).crop((0, 0, *image.size))
    # Where two backgrounds meet, at the edge of a button or a speech bubble, everything between the two is background.
    darkest, lightest = whole(ground.filter(ImageFilter.MinFilter(3))), whole(ground.filter(ImageFilter.MaxFilter(3)))
    red, green, blue = ImageChops.lighter(ImageChops.subtract(image, lightest), ImageChops.subtract(darkest, image)).split()
    ink = ImageOps.invert(ImageOps.autocontrast(ImageChops.lighter(ImageChops.lighter(red, green), blue)))
    larger = max(1.0, min(3.0, (LARGEST / (image.width * image.height)) ** 0.5))
    size = max(1, round(image.width * larger)), max(1, round(image.height * larger))
    # An empty edge: letters that touch the end of the picture are not recognised.
    return ImageOps.expand(ink.resize(size, Image.Resampling.BICUBIC), 30, 255)


# ----- Tesseract

def _library():
    for name in LIBRARIES:
        try:
            library = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        raise Unavailable("A part for reading text is missing. Please install ScreenShutter again." if sys.platform == "win32"
                          else "Reading text needs the package libtesseract5, which is not installed.")
    if not (DATA / f"{LANGUAGE}.traineddata").is_file():
        raise Unavailable("The language data that belongs to ScreenShutter is missing. Please install it again.")
    handle, text, number = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
    for name, result, arguments in (
            ("BaseAPICreate", handle, []), ("BaseAPIDelete", None, [handle]), ("BaseAPIEnd", None, [handle]),
            ("BaseAPIInit3", number, [handle, text, text]), ("BaseAPISetVariable", number, [handle, text, text]),
            ("BaseAPISetPageSegMode", None, [handle, number]),
            ("BaseAPISetImage", None, [handle, text, number, number, number, number]),
            ("BaseAPISetSourceResolution", None, [handle, number]),
            ("BaseAPIGetTsvText", handle, [handle, number]), ("DeleteText", None, [handle])):
        function = getattr(library, "Tess" + name)
        function.restype, function.argtypes = result, arguments
    return library


def problem() -> str:
    """'' when text can be read here, otherwise why not."""
    try:
        _library()
    except Unavailable as error:
        return str(error)
    return ""


def words(picture: Image.Image) -> list[Word]:
    """Everything Tesseract finds in a prepared picture."""
    library = _library()
    engine = library.TessBaseAPICreate()
    try:
        if library.TessBaseAPIInit3(engine, str(DATA).encode(), LANGUAGE.encode()):
            raise Unavailable("The language data that belongs to ScreenShutter cannot be read. Please install it again.")
        library.TessBaseAPISetVariable(engine, b"debug_file", b"NUL" if sys.platform == "win32" else b"/dev/null")
        library.TessBaseAPISetPageSegMode(engine, 3)  # it finds columns and paragraphs by itself
        library.TessBaseAPISetImage(engine, picture.tobytes(), picture.width, picture.height, 1, picture.width)
        library.TessBaseAPISetSourceResolution(engine, 288)
        found = library.TessBaseAPIGetTsvText(engine, 0)
        if not found:
            return []
        try:
            table = ctypes.string_at(found).decode("utf-8", "replace")
        finally:
            library.TessDeleteText(found)
    finally:
        library.TessBaseAPIEnd(engine)
        library.TessBaseAPIDelete(engine)
    result = []
    for row in table.splitlines():
        cells = row.split("\t", 11)
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip() and float(cells[10]) >= SURE:
            block, paragraph, line = map(int, cells[2:5])
            left, top, width, height = map(int, cells[6:10])
            result.append(Word(block, (block, paragraph, line), left, top, left + width, top + height, cells[11].strip(),
                               float(cells[10])))
    return result


# ----- from words to text

def arrange(found: list[Word]) -> str:
    """The lines as they are on the screen, an empty one where there is a gap, and the cells of a table side by side with
    a tab between them, which is what a spreadsheet wants."""
    lines: dict = {}
    for word in found:
        lines.setdefault(word.line, []).append(word)
    blocks: dict = {}
    for line in lines.values():
        line = _without_edges(sorted(line, key=lambda word: word.left))
        if line and sum(word.sure for word in line) / len(line) >= SURE_LINE:
            blocks.setdefault(line[0].block, []).append(line)
    parts = _side_by_side(_columns(list(blocks.values())))
    return _text([row for rows in parts for row in rows]).translate(STRAIGHT) if parts else ""


def _without_edges(line):
    """The round end of a speech bubble is taken for a bracket, one that is far too tall."""
    usual = median(word.height for word in line)
    return [word for word in line if not (len(word.text) == 1 and not word.text.isalnum() and len(line) > 1
                                          and word.height > 1.7 * usual)]


def _edges(row):
    return min(w.top for w in row), max(w.bottom for w in row)


def _level(one, other) -> bool:
    """Whether two pieces of a line stand at the same height."""
    (a, b), (c, d) = _edges(one), _edges(other)
    return min(b, d) - max(a, c) > 0.5 * min(b - a, d - c)


def _columns(blocks):
    """In a list with much room between its rows every cell is a block. Short ones that follow each other downwards and
    begin at the same place are one column."""
    result = []
    for block in blocks:
        last = result[-1] if result else None
        if last is not None and len(block) == 1 and len(block[0]) <= 4 and len(last[-1]) <= 4:
            row, before = block[0], last[-1]
            height = median(word.height for word in row + before)
            if abs(row[0].left - before[0].left) < height and _edges(row)[0] >= _edges(before)[1]:
                last.append(row)
                continue
        result.append([*block])
    return result


def _side_by_side(blocks):
    """Tesseract reads the columns of a table one after the other. Columns that have their lines at the same heights and
    only a few words in each belong together; the columns of a newspaper have long lines and stay apart."""
    short = [block for block in blocks if sum(map(len, block)) / len(block) <= 4.5]
    rest = [block for block in blocks if not any(block is other for other in short)]
    tables = []
    for block in short:
        table = next((t for t in tables if _matches(t, block)), None)
        if table is None:
            tables.append([*block])
            continue
        for line in block:
            row = next((r for r in table if _level(r, line)), None)
            if row is None:
                table.append(line)
            else:
                row.extend(line)
    for table in tables:
        table.sort(key=lambda row: _edges(row)[0])
        for row in table:
            row.sort(key=lambda word: word.left)
    return sorted(tables + rest, key=lambda rows: (blocks.index(rows) if rows in blocks else _first(blocks, rows)))


def _first(blocks, table):
    inside = {id(word) for row in table for word in row}
    return min(i for i, block in enumerate(blocks) if any(id(word) in inside for row in block for word in row))


def _matches(table, block) -> bool:
    """Whether the lines of a block stand beside those of the table. A heading above them may be as wide as it likes."""
    def beside(row, line):
        return max(w.right for w in row) <= min(w.left for w in line) or max(w.right for w in line) <= min(w.left for w in row)
    pairs = [(row, line) for line in block for row in table if _level(row, line)]
    if not all(beside(row, line) for row, line in pairs):
        return False
    level = len({id(line) for _row, line in pairs})
    return level >= max(1, 0.7 * len(block)) and (len(block) > 1 or len(table) > 1)


def _text(rows) -> str:
    height = median(word.height for row in rows for word in row)
    gaps = [_edges(row)[0] - _edges(before)[1] for before, row in zip(rows, rows[1:])]
    usual = median_low([gap for gap in gaps if gap > -height] or [0])  # lines that are all far apart are still one list
    result = []
    for number, row in enumerate(rows):
        gap = gaps[number - 1] if number else 0
        if gap > max(0.9 * height, 1.7 * usual) or gap < -height:  # below zero: the next column
            result.append("")
        text = row[0].text
        for last, word in zip(row, row[1:]):
            text += ("\t" if word.left - last.right > 2.2 * height else " ") + word.text
        result.append(text)
    return "\n".join(result)


def read(image: Image.Image) -> str:
    """The text in a picture, '' when there is none."""
    return arrange(words(prepare(image)))


def preview(text: str, longest: int = 90) -> str:
    """The beginning of it, on one line."""
    line = re.sub(r"\s+", " ", text).strip()
    return line if len(line) <= longest else line[:longest - 1].rstrip() + "…"
