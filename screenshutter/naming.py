"""File names. An existing file is never overwritten."""
from __future__ import annotations

import re
import secrets
from datetime import datetime
from pathlib import Path

MARKED = " marked"


def stem(now: datetime, what: str = "Screenshot") -> str:
    return now.strftime(what + " %Y-%m-%d %H-%M-%S")  # no colons: Windows and many shares refuse them


def marked_stem(path: Path) -> str:
    """The name for a marked-up version of a picture that was already saved."""
    base = re.sub(r"( marked)?( \(\d+\))?$", "", path.stem)
    return base + MARKED


def candidates(folder: Path, name: str, ending: str = ".png"):
    yield folder / f"{name}{ending}"
    number = 2
    while True:
        yield folder / f"{name} ({number}){ending}"
        number += 1


def reserve(folder: Path, name: str, *endings: str) -> Path:
    """Creates an empty file under the first name that is free with all of the endings, and returns its path (with
    the first ending). For a recording: the raw file now, the MP4 later under the same name."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in candidates(folder, name, endings[0]):
        if any(path.with_name(path.name.removesuffix(endings[0]) + other).exists() for other in endings[1:]):
            continue
        try:
            path.open("xb").close()
            return path
        except FileExistsError:
            continue
    raise AssertionError("unreachable")


def write_new(folder: Path, name: str, data: bytes) -> Path:
    """Save under the first free name. The file is created in a way that fails when it already exists, so two
    shots in the same second, or another program, cannot replace each other's file."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in candidates(folder, name):
        try:
            handle = path.open("xb")
        except FileExistsError:
            continue
        try:
            with handle:
                handle.write(data)
        except OSError:
            path.unlink(missing_ok=True)  # a full disk must not leave half a picture behind
            raise
        return path
    raise AssertionError("unreachable")


def replace_file(path: Path, data: bytes) -> None:
    """For Save as, where the file dialog has already asked whether to replace a file. The old file stays whole until
    the new one is complete. Nobody can know the name in between, and a link that is there already is not followed."""
    temporary = path.with_name(f".screenshutter-{secrets.token_hex(8)}.part")
    with temporary.open("xb") as handle:
        try:
            handle.write(data)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
