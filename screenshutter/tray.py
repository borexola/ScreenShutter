"""The icon in the top bar: a double click opens the window, a right click the menu, and during a recording it shows the
time. Spoken directly over D-Bus (StatusNotifierItem), because the usual library cannot do the double click.

`Tray` has nothing of GNOME in what others see: `chosen(action)`, `opened(token)`, `menu(is_open)`, `available(bool)`."""
from __future__ import annotations

from pathlib import Path

from gi.repository import Gio, GLib

from . import APP_NAME

WATCHER = "org.kde.StatusNotifierWatcher"
INTERFACE, PATH, MENU = "org.kde.StatusNotifierItem", "/StatusNotifierItem", "/local/screenshutter/Menu"
WAITING, RECORDING, PAUSED = "screenshutter-tray-symbolic", "screenshutter-recording-symbolic", "screenshutter-pause-symbolic"
XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/><property name="IconThemePath" type="s" access="read"/>
<property name="IconAccessibleDesc" type="s" access="read"/>
<property name="Menu" type="o" access="read"/><property name="ItemIsMenu" type="b" access="read"/>
<property name="XAyatanaLabel" type="s" access="read"/><property name="XAyatanaLabelGuide" type="s" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<method name="ProvideXdgActivationToken"><arg type="s" direction="in"/></method>
<signal name="NewTitle"/><signal name="NewIcon"/><signal name="NewStatus"><arg type="s"/></signal>
<signal name="XAyatanaNewLabel"><arg type="s"/><arg type="s"/></signal>
</interface></node>"""


class Tray:
    def __init__(self, chosen, opened, menu, available):
        import gi
        gi.require_version("Dbusmenu", "0.4")
        from gi.repository import Dbusmenu
        self.Dbusmenu = Dbusmenu
        self.chosen, self.opened, self.menu_changed, self.available_changed = chosen, opened, menu, available
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.label, self.icon, self.token, self.available = "", WAITING, "", False
        self.entries, self.items, self.root = None, [], None
        self.server = Dbusmenu.Server.new(MENU)
        self.registered = self.bus.register_object(
            PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], self._called, self._read, None)
        self.watch = Gio.bus_watch_name_on_connection(self.bus, WATCHER, Gio.BusNameWatcherFlags.NONE,
                                                      lambda *_: self._announce(), lambda *_: self._set_available(False))

    # ----- whether there is a top bar that shows it

    def _announce(self):
        def answered(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error:
                self._set_available(False)
            else:
                self._set_available(True)
        self.bus.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                      GLib.Variant("(s)", (PATH,)), None, Gio.DBusCallFlags.NONE, -1, None, answered)

    def _set_available(self, yes):
        if yes != self.available:
            self.available = yes
            self.available_changed(yes)

    # ----- what the top bar asks

    def _read(self, _bus, _sender, _path, _interface, name):
        text = {"Category": "ApplicationStatus", "Id": "screenshutter", "Title": APP_NAME, "Status": "Active",
                "IconName": self.icon, "IconAccessibleDesc": APP_NAME if self.icon == WAITING else "Recording",
                "IconThemePath": str(Path(__file__).with_name("icons")), "XAyatanaLabel": self.label,
                "XAyatanaLabelGuide": "00:00:00" if self.label else ""}.get(name)
        if text is not None:
            return GLib.Variant("s", text)
        return GLib.Variant("o", MENU) if name == "Menu" else GLib.Variant("b", False)

    def _called(self, _bus, _sender, _path, _interface, method, parameters, invocation):
        if method == "ProvideXdgActivationToken":
            self.token = parameters.unpack()[0]  # with this, Wayland lets the window come to the front
        elif method in ("Activate", "SecondaryActivate"):  # double click, middle click
            token, self.token = self.token, ""
            GLib.idle_add(lambda: self.opened(token) and False)
        invocation.return_value(None)

    def _emit(self, signal, values=None):
        try:
            self.bus.emit_signal(None, PATH, INTERFACE, signal, values)
        except GLib.Error:
            pass

    # ----- what the program sets

    def show(self, entries, label: str = "", paused: bool = False):
        """`entries`: see menu.py. `label`: the time of a running recording, else empty."""
        if entries != self.entries:
            self._fill(entries)
        if label != self.label:
            self.label = label
            self._emit("XAyatanaNewLabel", GLib.Variant("(ss)", (label, "00:00:00" if label else "")))
        icon = WAITING if not label else PAUSED if paused else RECORDING
        if icon != self.icon:
            self.icon = icon
            self._emit("NewIcon")

    def _fill(self, entries):
        # An open menu stays as it is while only words and grey change, so nobody clicks beside what they wanted.
        same_shape = self.entries is not None and [(e.is_line, len(e.inside)) for e in entries] \
            == [(e.is_line, len(e.inside)) for e in self.entries]
        self.entries = entries
        if not same_shape:
            root = self.Dbusmenu.Menuitem.new()
            root.connect("event", self._menu_event)
            self.items = self._add(root, entries)
            self.root = root
            self.server.set_root(root)
        for item, entry in zip(self.items, self._flat(entries)):
            if not entry.is_line:
                item.property_set(self.Dbusmenu.MENUITEM_PROP_LABEL, entry.text)
                item.property_set_bool(self.Dbusmenu.MENUITEM_PROP_ENABLED, entry.enabled)

    @staticmethod
    def _flat(entries):
        return [one for entry in entries for one in (entry, *entry.inside)]

    def _add(self, parent, entries):
        made = []
        for entry in entries:
            item = self.Dbusmenu.Menuitem.new()
            if entry.is_line:
                item.property_set(self.Dbusmenu.MENUITEM_PROP_TYPE, "separator")
            parent.child_append(item)
            made.append(item)
            if entry.inside:
                item.property_set(self.Dbusmenu.MENUITEM_PROP_CHILD_DISPLAY, "submenu")
                made += self._add(item, entry.inside)
            elif not entry.is_line:
                item.connect("item-activated", lambda one, _time: GLib.idle_add(self._activated, one))
        return made

    def _activated(self, item):
        entry = next((e for i, e in zip(self.items, self._flat(self.entries)) if i is item), None)
        if entry is not None and entry.enabled and entry.action:
            self.chosen(entry.action)
        return GLib.SOURCE_REMOVE

    def _menu_event(self, _root, name, _value, _time):
        if name in ("opened", "closed"):
            self.menu_changed(name == "opened")
        return False

    def close(self):
        Gio.bus_unwatch_name(self.watch)
        # The top bar removes the icon when the object it read from is gone.
        self._emit("NewStatus", GLib.Variant("(s)", ("Passive",)))
        self.bus.unregister_object(self.registered)
        self.server = self.root = None
        self.items = []
