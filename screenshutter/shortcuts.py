"""The shortcut key: taking it over from whatever has it now, and giving it back exactly as it was.

The work is done on a `store` with a few plain methods, so all of it can be tested without a desktop.
gsettings_store.py is the real one.
"""
from __future__ import annotations

import os
import re
import sys
import shlex
import shutil
from pathlib import Path

from .settings import read_json, write_json

PRINT = "Print"
GNOMES_OWN = ("org.gnome.shell.keybindings", "show-screenshot-ui")
MEDIA_KEYS = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM_ROOT = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
CUSTOM_LIST = (MEDIA_KEYS, "custom-keybindings")
OWN_PATH, OWN_NAME, OWN_RECORD = CUSTOM_ROOT + "screenshutter/", "ScreenShutter", "key-before.json"
AGAIN_PATH, AGAIN_NAME = CUSTOM_ROOT + "screenshutter-again/", "ScreenShutter: same area again"
AGAIN_RECORD = "key-again-before.json"

MODIFIERS = {"control": "ctrl", "ctrl": "ctrl", "primary": "ctrl", "ctl": "ctrl", "shift": "shift", "shft": "shift",
             "alt": "alt", "mod1": "alt", "super": "super", "mod4": "super", "meta": "meta", "hyper": "hyper"}
SHOWN = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "super": "Windows" if sys.platform == "win32" else "Super", "meta": "Meta", "hyper": "Hyper"}


NAMES = {"show-screenshot-ui": "GNOME's own screenshots", "screenshot": "GNOME's screenshot of everything",
         "screenshot-window": "GNOME's screenshot of a window"}


class InUse(Exception):
    """The key cannot be had. The text says why, for the owner."""


def parse(accelerator: str) -> tuple[frozenset, str]:
    """'<Control><Shift>Print' and '<Shift><Primary>Print' are the same key."""
    names = re.findall(r"<([^<>]+)>", accelerator)
    key = re.sub(r"<[^<>]+>", "", accelerator).strip()
    return frozenset(MODIFIERS.get(n.lower(), n.lower()) for n in names), key.lower()


def same(one: str, other: str) -> bool:
    return bool(one) and bool(other) and parse(one) == parse(other)


def shown(accelerator: str) -> str:
    """For people: Ctrl + Shift + S."""
    modifiers, key = parse(accelerator)
    key = {"print": "Print Screen"}.get(key, key.upper() if len(key) == 1 else key.replace("_", " ").title())
    return " + ".join([text for name, text in SHOWN.items() if name in modifiers] + [key])


def is_gone(command: str) -> bool:
    """Whether the program behind a key is certainly not installed any more. When in doubt it is there."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    while words and (words[0] == "env" or re.match(r"\w+=", words[0])):
        words.pop(0)
    if not words:
        return False
    name, home = os.path.expanduser(words[0]), Path.home()
    folders = [*os.environ.get("PATH", "").split(os.pathsep), str(home / ".local/bin"), str(home / "bin"), "/usr/local/bin",
               "/usr/bin", "/bin", "/usr/games", "/usr/local/games", "/snap/bin", "/var/lib/flatpak/exports/bin",
               str(home / ".local/share/flatpak/exports/bin")]
    if shutil.which(name, path=os.pathsep.join(folders)) is None:
        return True
    if os.path.basename(name) == "flatpak" and words[1:2] == ["run"]:
        app = next((word for word in words[2:] if not word.startswith("-")), "")
        places = home / ".local/share/flatpak/app", Path("/var/lib/flatpak/app")
        return bool(app) and not any((place / app).is_dir() for place in places)
    return False


class Shortcut:
    """`record` is the file that remembers what the key did before. It is written before anything is changed."""

    def __init__(self, store, record: Path, command: str, path: str = OWN_PATH, name: str = OWN_NAME):
        self.store, self.record, self.command, self.path, self.name = store, record, command, path, name

    def current(self) -> str:
        """The key that opens ScreenShutter now, or ''."""
        if self.path not in self.store.get_list(*CUSTOM_LIST):
            return ""
        return self.store.get_custom(self.path, "binding")

    def users(self, accelerator: str) -> list[dict]:
        """Everything else that has this key now."""
        found = []
        for path in self.store.get_list(*CUSTOM_LIST):
            binding = self.store.get_custom(path, "binding")
            if path != self.path and same(binding, accelerator):
                found.append({"kind": "custom", "path": path, "before": binding,
                              "name": self.store.get_custom(path, "name") or self.store.get_custom(path, "command")})
        for schema, key in self.store.system_keys():
            before = self.store.get_list(schema, key)
            after = [item for item in before if not same(item, accelerator)]
            if after != before:
                found.append({"kind": "system", "schema": schema, "key": key, "before": before, "after": after,
                              "was_default": not self.store.is_set(schema, key),
                              "name": NAMES.get(key) or key.replace("-", " ").capitalize()})
        return found

    def is_ours(self, accelerator: str) -> bool:
        """Whether the other key of ScreenShutter is this one already. One key cannot do both."""
        return any(path in (OWN_PATH, AGAIN_PATH) and path != self.path
                   and same(self.store.get_custom(path, "binding"), accelerator) for path in self.store.get_list(*CUSTOM_LIST))

    def turn_on(self, accelerator: str) -> list[dict]:
        """Give the key to ScreenShutter. Returns what had it, for telling the owner."""
        if same(self.current(), accelerator) and self._record() is not None:
            self.store.set_custom(self.path, "command", self.command)
            return []
        self.turn_off()
        taken = self.users(accelerator)
        write_json(self.record, {"key": accelerator, "taken": taken})
        for item in taken:
            if item["kind"] == "custom":
                self.store.set_custom(item["path"], "binding", "")
            else:
                self.store.set_list(item["schema"], item["key"], item["after"])
        for key, value in (("name", self.name), ("command", self.command), ("binding", accelerator)):
            self.store.set_custom(self.path, key, value)
        paths = self.store.get_list(*CUSTOM_LIST)
        if self.path not in paths:
            self.store.set_list(*CUSTOM_LIST, paths + [self.path])
        self.store.sync()
        return taken

    def _record(self) -> dict | None:
        """What the key did before, or None when there is no record or it is damaged."""
        data = read_json(self.record)
        return data if isinstance(data, dict) and isinstance(data.get("taken"), list) else None

    def _proper(self, item) -> bool:
        """Nothing from a damaged file is believed: a wrong name of a setting would end the program."""
        def words(value):
            return isinstance(value, list) and all(isinstance(word, str) for word in value)
        if not isinstance(item, dict):
            return False
        if item.get("kind") == "custom":
            return isinstance(item.get("before"), str) and isinstance(item.get("path"), str) \
                and re.fullmatch(re.escape(CUSTOM_ROOT) + r"[\w.-]+/", item["path"]) is not None
        return item.get("kind") == "system" and words(item.get("before")) and words(item.get("after")) \
            and words([item.get("schema"), item.get("key")]) and (item["schema"], item["key"]) in set(self.store.system_keys())

    def _is_gone(self, item) -> bool:
        return item["kind"] == "custom" and is_gone(self.store.get_custom(item["path"], "command"))

    def before(self) -> list[str]:
        """What gets the key when it is turned off, by name."""
        found = [item for item in (self._record() or {}).get("taken", []) if self._proper(item)]
        names = [str(item.get("name") or "?") for item in found if not self._is_gone(item)]
        return names or ([NAMES[GNOMES_OWN[1]]] if found and same(self.current(), PRINT) else [])

    def turn_off(self) -> list[dict]:
        """Take the key away from ScreenShutter and give it back. Something that was changed by hand in the meantime
        is left the way it is now. Print Screen never ends up doing nothing: when the program that had it is not installed
        any more, or nobody knows what had it, GNOME's own screenshots get it. Returns what has it now; `instead` in there
        names the programs that are gone."""
        paths = self.store.get_list(*CUSTOM_LIST)
        record = self._record()
        was = self.current() or str((record or {}).get("key", ""))
        known = self.record.exists() or self.path in paths  # there was something to give back
        if self.path in paths:
            self.store.set_list(*CUSTOM_LIST, [path for path in paths if path != self.path])
        self.store.clear_custom(self.path)
        given_back, gone, bad = [], [], record is None and known
        for item in (record or {}).get("taken", []):
            if not self._proper(item):
                bad = True
            elif self._is_gone(item):
                gone.append(str(item.get("name") or "?"))
            elif item["kind"] == "custom":
                if self.store.get_custom(item["path"], "binding") == "" and item["path"] in paths:
                    self.store.set_custom(item["path"], "binding", item["before"])
                    given_back.append(item)
            elif self.store.get_list(item["schema"], item["key"]) == item["after"]:
                if item.get("was_default"):
                    self.store.reset(item["schema"], item["key"])
                else:
                    self.store.set_list(item["schema"], item["key"], item["before"])
                given_back.append(item)
        if (gone or bad) and (same(was, PRINT) or not was) and not self.users(PRINT) and GNOMES_OWN in set(self.store.system_keys()):
            others = self.store.get_list(*GNOMES_OWN)
            if others:
                self.store.set_list(*GNOMES_OWN, [*others, PRINT])
            else:
                self.store.reset(*GNOMES_OWN)
            given_back = [{"kind": "system", "name": NAMES[GNOMES_OWN[1]], "instead": gone}]
        self.store.sync()
        self.record.unlink(missing_ok=True)
        return given_back


def told(given_back: list[dict]) -> str:
    """What a key does after it was given back, or ''."""
    names = ", ".join(str(item.get("name") or "?") for item in given_back)
    gone = [name for item in given_back for name in item.get("instead", [])]
    if gone:
        return f"{', '.join(gone)} is not installed any more, so the key opens {names}"
    return f"The key opens {names} again" if names else ""


def both(store, folder: Path, command) -> tuple[Shortcut, Shortcut]:
    """The key for a shot, and the one for the same area again. `command(word)` gives the line that is run."""
    return (Shortcut(store, folder / OWN_RECORD, command("shot")),
            Shortcut(store, folder / AGAIN_RECORD, command("again"), AGAIN_PATH, AGAIN_NAME))
