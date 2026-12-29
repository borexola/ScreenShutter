"""The desktop's bin. Nothing is ever deleted for good here: without a bin a file just stays where it is.
Each function returns "" or, in words, why it did not work. They can take a moment, so they run in the background."""
from __future__ import annotations

import time
from pathlib import Path

from gi.repository import Gio, GLib


def throw(path: Path) -> str:
    try:
        Gio.File.new_for_path(str(path)).trash(None)
        return ""
    except GLib.Error as error:
        if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_SUPPORTED):
            return "this folder has no bin, so the file stays where it is"
        return error.message


def bring_back(path: Path, patience: float = 3) -> str:
    """The newest file in the bin that came from there. A file that has that name by now is not replaced."""
    where = {str(path), str(path.parent.resolve() / path.name)}  # the bin of another disk notes the real folder
    end = time.monotonic() + patience
    while True:  # the bin notices a new file a moment later
        try:
            found = _find(where)
            if found is not None:
                found.move(Gio.File.new_for_path(str(path)), Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, None, None)
                return ""
        except GLib.Error as error:
            if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.EXISTS):
                return "there is a new file with that name"
            return error.message
        if time.monotonic() > end:
            return "it was not found in the bin"
        time.sleep(0.1)


def _find(where):
    everything = Gio.File.new_for_uri("trash:///")
    newest = None
    entries = everything.enumerate_children("standard::name,trash::orig-path,trash::deletion-date",
                                            Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
    while (info := entries.next_file(None)) is not None:
        if info.get_attribute_as_string("trash::orig-path") in where:
            when = info.get_attribute_as_string("trash::deletion-date") or ""
            if newest is None or when >= newest[0]:
                newest = when, everything.get_child(info.get_name())
    return newest and newest[1]
