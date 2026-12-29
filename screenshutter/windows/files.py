"""Windows' Explorer and its Recycle Bin."""
from __future__ import annotations

import ctypes
import os
import struct
import time
from ctypes import wintypes as w
from pathlib import Path

from . import api


def show(path: Path) -> bool:
    """Opens the folder with the file selected. False when Explorer did not."""
    item = api.shell32.ILCreateFromPathW(str(path))
    if not item:
        return False
    try:
        return api.shell32.SHOpenFolderAndSelectItems(item, 0, None, 0) == 0
    finally:
        api.shell32.ILFree(item)


def launch(path: Path):
    """With the program the owner uses for it. Raises OSError."""
    os.startfile(str(path))


class SHFILEOPSTRUCT(ctypes.Structure):
    _fields_ = [("hwnd", w.HWND), ("wFunc", w.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort),
                ("fAnyOperationsAborted", w.BOOL), ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", w.LPCWSTR)]


def bin_of(path: Path) -> Path | None:
    """The owner's part of the bin on that disk. None: that disk has none, as on a network."""
    if api.kernel32.GetDriveTypeW(path.anchor) != 3:  # only disks built in have one
        return None
    return Path(path.anchor) / "$Recycle.Bin"


def throw(path: Path) -> str:
    """Into the Recycle Bin. Returns "" or, in words, why it did not work. Nothing is ever deleted for good: where there
    is no bin, Windows would do that, so there it is not even asked."""
    path = Path(os.path.realpath(path))
    if not path.is_file():
        return "it is not there any more"
    if bin_of(path) is None:
        return "this folder has no bin, so the file stays where it is"
    names = ctypes.create_unicode_buffer(str(path) + "\0")  # a list, which ends with two zeros
    # Into the bin, no window and no question, except when it would be deleted for good (too large for the bin).
    job = SHFILEOPSTRUCT(None, 3, ctypes.cast(names, ctypes.c_void_p), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000)
    code = api.shell32.SHFileOperationW(ctypes.byref(job))
    if job.fAnyOperationsAborted:
        return "it stays where it is"
    if code or path.exists():
        return "another program is using it" if code in (0x20, 0x78, 5) else f"Windows refused it ({code})"
    return ""


def bring_back(path: Path, patience: float = 3) -> str:
    """The newest file in the bin that came from there. A file that has that name by now is not replaced."""
    path = Path(os.path.realpath(path))
    place = bin_of(path)
    end = time.monotonic() + patience
    while place is not None:
        found = _find(place, str(path))
        if found is not None:
            note, thrown = found
            try:
                os.rename(thrown, path)  # on Windows this fails when there is a file already
            except FileExistsError:
                return "there is a new file with that name"
            except OSError as error:
                return error.strerror or str(error)
            note.unlink(missing_ok=True)
            return ""
        if time.monotonic() > end:
            break
        time.sleep(0.1)
    return "it was not found in the bin"


def _find(place: Path, wanted: str):
    """Beside every thrown file ($R…) there is a note ($I…): version, size, time, length and name of where it was."""
    newest = None
    try:
        folders = [folder for folder in place.iterdir() if os.access(folder, os.R_OK)]
    except OSError:
        return None
    for folder in folders:
        try:
            notes = [entry for entry in os.scandir(folder) if entry.name.startswith("$I")]
        except OSError:
            continue  # of somebody else
        for entry in notes:
            try:
                data = Path(entry.path).read_bytes()
                version, _size, when = struct.unpack_from("<QQQ", data)
                name = data[28 if version == 2 else 24:].decode("utf-16-le").split("\0")[0]
            except (OSError, ValueError, struct.error):
                continue
            thrown = folder / entry.name.replace("$I", "$R", 1)
            if name.lower() == wanted.lower() and thrown.exists() and (newest is None or when > newest[0]):
                newest = when, Path(entry.path), thrown
    return newest and newest[1:]
