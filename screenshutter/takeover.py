"""Screenshotter was this program's old name. On its first start ScreenShutter takes over what the old one had for this
person (settings, the keys, starting at sign-in), then removes the old program. Pictures and recordings are never touched."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .autostart import Autostart
from .settings import read_json, write_json
from .shortcuts import AGAIN_NAME, AGAIN_PATH, CUSTOM_LIST, CUSTOM_ROOT, OWN_NAME, OWN_PATH

OLD_ID = "local.screenshotter.Screenshotter"
OLD_NAME = "Screenshotter"
OLD_KEYS = ((CUSTOM_ROOT + "screenshotter/", OWN_PATH, OWN_NAME, "shot"),
            (CUSTOM_ROOT + "screenshotter-again/", AGAIN_PATH, AGAIN_NAME, "again"))
TAKEN = ("settings.json", "areas.json")  # copied
RECORDS = ("key-before.json", "key-again-before.json")  # moved: the old uninstaller would give the key back with them
MARK = "moved.json"  # in the new settings folder: the move is done
TRIES = "moving.json"  # how often removing the old one did not work
MOST_TRIES = 3  # then it is left as it is, with one quiet note
NEW_NAME = "ScreenShutter is Screenshotter's new name, so GNOME asks once more."


def _base(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / fallback)


@dataclass
class Old:
    config: Path  # ~/.config/screenshotter
    uninstaller: Path | None  # of a copy of its own, from install.sh
    package: bool  # installed for everybody; only an administrator can remove it
    autostart: Path


def find(package_root: Path = Path("/usr/share/screenshotter")) -> Old | None:
    """The old program, or what it left behind for this person. None when there is nothing, or not on Linux."""
    if not sys.platform.startswith("linux"):
        return None
    config = _base("XDG_CONFIG_HOME", ".config")
    old = Old(config / "screenshotter", None, (package_root / "screenshotter").is_dir(),
              config / "autostart" / f"{OLD_ID}.desktop")
    files = _base("XDG_DATA_HOME", ".local/share") / "screenshotter"
    if (files / "uninstall.sh").is_file():
        old.uninstaller = files / "uninstall.sh"
    if old.uninstaller or old.package or old.config.is_dir() or old.autostart.exists() or files.is_dir():
        return old
    return None


def done(folder: Path) -> bool:
    return (folder / MARK).exists()


def moved_here(folder: Path) -> bool:
    """Whether this person's settings came from Screenshotter: then GNOME asks its questions once more."""
    data = read_json(folder / MARK)
    return isinstance(data, dict) and data.get("from") == OLD_NAME


def old_state(bus=None) -> str:
    """"gone", "recording" or "unsaved": the old program is asked to end, and refuses while something would be lost."""
    import time

    from gi.repository import Gio, GLib
    bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION)
    path = "/" + OLD_ID.replace(".", "/")

    def ask(name, where, interface, method, parameters):
        return bus.call_sync(name, where, interface, method, parameters, None, Gio.DBusCallFlags.NO_AUTO_START, 5000,
                             None).unpack()

    def running():
        return ask("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                   GLib.Variant("(s)", (OLD_ID,)))[0]

    def state(action):
        try:
            return ask(OLD_ID, path, "org.gtk.Actions", "Describe", GLib.Variant("(s)", (action,)))[0][2] == [True]
        except GLib.Error:
            return False
    if not running():
        return "gone"
    if state("recording"):
        return "recording"
    try:
        ask(OLD_ID, path, "org.freedesktop.Application", "ActivateAction", GLib.Variant("(sava{sv})", ("quit", [], {})))
    except GLib.Error:
        pass
    end = time.monotonic() + 25  # a recording that just stopped is saved first
    while time.monotonic() < end:
        if not running():
            return "gone"
        if state("quit"):
            return "unsaved"
        time.sleep(0.1)
    return "unsaved"


def copy_settings(old: Old, new: Path) -> list[str]:
    """At once on start, before anything of ScreenShutter writes its own: what is there already is kept."""
    copied = []
    for name in TAKEN:
        data = read_json(old.config / name)
        if data is not None and not (new / name).exists():
            new.mkdir(parents=True, exist_ok=True)
            write_json(new / name, data)
            copied.append(name)
    return copied


def move(old: Old, new: Path, store, command, autostart: Path, program: Path, run=subprocess.run) -> dict:
    """Everything but asking the old program to end. `store`: GNOME's key settings, or None. Returns what was done."""
    new.mkdir(parents=True, exist_ok=True)
    found = {"from": OLD_NAME, "settings": [], "keys": [], "autostart": False, "removed": False, "package": old.package}
    found["settings"] += copy_settings(old, new)
    for name in RECORDS:
        if (old.config / name).exists():
            if not (new / name).exists():
                shutil.copy2(old.config / name, new / name)
                found["settings"].append(name)
            (old.config / name).unlink()
    if store is not None:
        found["keys"] = move_keys(store, command, new)
    if old.autostart.exists():
        found["autostart"] = Autostart(old.autostart, program).on
        old.autostart.unlink()
        if found["autostart"]:
            Autostart(autostart, program).turn(True)
    if old.uninstaller is not None:
        done_ = run(["/bin/bash", str(old.uninstaller), "--settings"], capture_output=True, text=True, timeout=120)
        found["removed"] = done_.returncode == 0
        if not found["removed"]:
            found["problem"] = (done_.stdout + done_.stderr).strip()[-300:]
    if not found["removed"]:
        # Mostly a half-installed copy whose own command cannot run any more. It has ended, so its files can go.
        # GNOME files the share token under the old name: it is no use here.
        left = remove_directly(old)
        found["removed"] = not left and not old.package
        if left:
            tries = (read_json(new / TRIES) or {}).get("tries", 0) + 1
            if tries < MOST_TRIES:
                write_json(new / TRIES, {"tries": tries})
                found["retry"] = True
                return found  # tried again later
            found["left"] = [str(path) for path in left][:10]
    (new / TRIES).unlink(missing_ok=True)
    write_json(new / MARK, found)
    return found


def move_keys(store, command, new: Path) -> list[str]:
    """The new binding and the list first, the old one cleared last: stopped at any step, Print still does something.
    Started again with no binding of the key left, it is bound again from the record moved before."""
    moved = []
    paths = store.get_list(*CUSTOM_LIST)
    for old_path, new_path, name, word in OLD_KEYS:
        binding = store.get_custom(old_path, "binding") if old_path in paths else ""
        if not binding:
            record = read_json(new / RECORDS[OLD_KEYS.index((old_path, new_path, name, word))])
            key = record.get("key") if isinstance(record, dict) and isinstance(record.get("key"), str) else ""
            if key and not any(store.get_custom(path, "binding") == key for path in paths if path != old_path):
                binding = key  # an earlier move was cut off after the old binding was cleared
        if binding:
            for key, value in (("name", name), ("command", command(word)), ("binding", binding)):
                store.set_custom(new_path, key, value)
            if new_path not in paths:
                paths.append(new_path)
                store.set_list(*CUSTOM_LIST, paths)
            store.sync()
            moved.append(binding)
        if old_path in paths:
            paths = [path for path in paths if path != old_path]
            store.set_list(*CUSTOM_LIST, paths)
            store.sync()
        if store.get_custom(old_path, "binding") or store.get_custom(old_path, "command"):
            store.clear_custom(old_path)
            store.sync()
    return moved


def remove_directly(old: Old) -> list[Path]:
    """What the old uninstall.sh removes, without its command. Gives what could not be removed."""
    data, state = _base("XDG_DATA_HOME", ".local/share"), _base("XDG_STATE_HOME", ".local/state") / "screenshotter"
    command = Path.home() / ".local/bin/screenshotter"
    files = [data / "dbus-1/services" / f"{OLD_ID}.service", data / "applications" / f"{OLD_ID}.desktop",
             data / "icons/hicolor/scalable/apps" / f"{OLD_ID}.svg", *(data / "screenshotter" / name for name in (
                 "uninstall.sh", "LICENSE.md", "THIRD-PARTY.md")), state / "capture.json",
             *(old.config / name for name in (*TAKEN, *RECORDS, "share-token"))]
    try:  # only the old program's own small command, never something else of that name
        if command.is_symlink() or command.is_file() and command.stat().st_size < 65536 and \
                b"screenshotter" in command.read_bytes():
            files.append(command)
    except OSError:
        pass
    left = []
    for path in files:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            left.append(path)
    lib = data / "screenshotter" / "lib"
    if lib.is_dir() and not lib.is_symlink():
        shutil.rmtree(lib, ignore_errors=True)
    if lib.exists() or lib.is_symlink():
        try:
            lib.unlink() if lib.is_symlink() else None
        except OSError:
            pass
        if lib.exists():
            left.append(lib)
    for folder in (data / "screenshotter", state, old.config):
        try:
            folder.rmdir()
        except OSError:
            pass
    return left


def told(found: dict) -> tuple[str, str]:
    """Title and text of the message after the move."""
    text = "Your settings, keys and pictures are here."
    if found.get("left"):
        text += " A few files of Screenshotter could not be removed: " + ", ".join(found["left"][:3])
    if found.get("package"):
        text += " Screenshotter is still installed for everybody. To remove it: sudo apt remove screenshotter"
    return "ScreenShutter is Screenshotter's new name", text
