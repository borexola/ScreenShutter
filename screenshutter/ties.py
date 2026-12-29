"""What a window is told by the things inside it. A button knows whom to call, and that is mostly the window it is in: so
the two hold on to each other, and neither Python nor GTK can see the whole circle. Without cutting it, every window that
was ever closed stayed in memory: 6 MB for the main window, 60 MB for a picture that was marked up."""
from __future__ import annotations

from gi.repository import GLib


def put_away(popover) -> None:
    """For a menu that is made anew each time: once it is closed, and has faded. Whoever removes the widget it hangs on
    must call `take_off` first: GTK frees a widget with its menu still on it, and unparenting that later ends the program."""
    def away():
        take_off(popover)
        return GLib.SOURCE_REMOVE
    GLib.timeout_add(300, away)


def hang(popover, widget) -> None:
    """A menu on a widget, remembered there so that it can be taken off before the widget goes."""
    popover.set_parent(widget)
    widget.menus = [*getattr(widget, "menus", ()), popover]


def take_off(popover) -> None:
    parent = popover.get_parent()
    if parent is not None:
        parent.menus = [menu for menu in getattr(parent, "menus", ()) if menu is not popover]
        popover.unparent()
        popover.set_child(None)


def take_all_off(widget) -> None:
    for popover in list(getattr(widget, "menus", ())):
        take_off(popover)


class Ties:
    """`ties(thing, signal, call, ...)` does what `thing.connect(signal, call, ...)` does, until `cut()`."""

    def __init__(self):
        self.all, self.over, self.tidy_at = [], False, 200

    def __call__(self, thing, signal, call, *more):
        if self.over:
            return  # the window is closed; nobody can click it any more
        self.all.append((thing.weak_ref(), thing.connect(signal, call, *more)))
        if len(self.all) > self.tidy_at:  # a window that is open for days makes its small pictures again and again
            self.all = [tie for tie in self.all if tie[0]() is not None]
            self.tidy_at = 200 + 2 * len(self.all)

    def cut(self):
        self.over = True
        for known, number in self.all:
            thing = known()
            if thing is not None and thing.handler_is_connected(number):
                thing.disconnect(number)
        self.all = []
