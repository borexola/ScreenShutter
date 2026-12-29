"""The real GNOME shortcut settings, for shortcuts.Shortcut."""
from __future__ import annotations

from gi.repository import Gio, GLib

from .shortcuts import MEDIA_KEYS

CUSTOM = MEDIA_KEYS + ".custom-keybinding"
SCHEMAS = ("org.gnome.shell.keybindings", "org.gnome.desktop.wm.keybindings", "org.gnome.mutter.keybindings",
           "org.gnome.mutter.wayland.keybindings", MEDIA_KEYS)


class GSettingsStore:
    def __init__(self):
        self.source = Gio.SettingsSchemaSource.get_default()
        self.known = [name for name in (*SCHEMAS, CUSTOM) if self.source and self.source.lookup(name, True)]
        self._settings: dict = {}

    @property
    def usable(self) -> bool:
        return MEDIA_KEYS in self.known and CUSTOM in self.known

    def _schema(self, name):
        if name not in self._settings:
            self._settings[name] = Gio.Settings.new(name)
        return self._settings[name]

    def _custom(self, path):
        if path not in self._settings:
            self._settings[path] = Gio.Settings.new_with_path(CUSTOM, path)
        return self._settings[path]

    def system_keys(self):
        for name in self.known:
            if name == CUSTOM:
                continue
            schema = self.source.lookup(name, True)
            for key in schema.list_keys():
                if key != "custom-keybindings" and not key.endswith("-static") \
                        and schema.get_key(key).get_value_type().dup_string() == "as":
                    yield name, key

    def get_list(self, schema, key):
        return list(self._schema(schema).get_strv(key)) if schema in self.known else []

    def set_list(self, schema, key, value):
        self._schema(schema).set_value(key, GLib.Variant("as", value))

    def is_set(self, schema, key) -> bool:
        return self._schema(schema).get_user_value(key) is not None

    def reset(self, schema, key):
        self._schema(schema).reset(key)

    def get_custom(self, path, key):
        return self._custom(path).get_string(key)

    def set_custom(self, path, key, value):
        self._custom(path).set_string(key, value)

    def clear_custom(self, path):
        for key in ("name", "command", "binding"):
            self._custom(path).reset(key)

    def sync(self):
        Gio.Settings.sync()
