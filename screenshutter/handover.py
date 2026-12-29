"""Giving a picture to another program: as a file, as a path, or by dragging it there."""
from __future__ import annotations

import os
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GObject, Gtk

from .paths import CHOSEN
from .system import WINDOWS


def launch() -> Gdk.AppLaunchContext:
    """For opening something in another program, which should draw the way it likes."""
    context = Gdk.Display.get_default().get_app_launch_context()
    if os.environ.get(CHOSEN):
        context.unsetenv("GSK_RENDERER")
        context.unsetenv(CHOSEN)
    return context


def file_content(path: Path) -> Gdk.ContentProvider:
    """What file managers, chats and mail programs take as "this file"."""
    return Gdk.ContentProvider.new_for_value(GObject.Value(Gdk.FileList, Gdk.FileList.new_from_list(
        [Gio.File.new_for_path(str(path))])))


def text_content(text: str) -> Gdk.ContentProvider:
    return Gdk.ContentProvider.new_for_value(GObject.Value(GObject.TYPE_STRING, text))


def small(paintable, side=160):
    """A picture that hangs on the pointer."""
    width, height = paintable.get_intrinsic_width(), paintable.get_intrinsic_height()
    scale = min(1, side / max(width, height, 1))
    snapshot = Gtk.Snapshot()
    paintable.snapshot(snapshot, max(1, width * scale), max(1, height * scale))
    return snapshot.to_paintable(None)


def drag_out(ties, widget, path, picture, ended=lambda taken: None, only=False):
    """Lets the widget be dragged into another program. `path()` gives the file, or None when there is none now;
    `picture()` something to show, or None; `ended(taken)` says whether another program took it. `only`: the widget is
    for nothing else. Without that, a quick pull in a title bar moves the window instead."""
    if WINDOWS:
        return _drag_on_windows(ties, widget, path, ended, only)
    source = Gtk.DragSource(actions=Gdk.DragAction.COPY)
    state = {"lost": False}

    def prepare(_source, _x, _y):
        state["lost"] = False
        file = path()
        return file_content(file) if file is not None else None

    def begin(made, _drag):
        shown = picture()
        if shown is not None:
            made.set_icon(small(shown), 12, 12)

    def cancelled(_source, _drag, _why):
        state["lost"] = True
        ended(False)
        return False

    def end(_source, _drag, _delete):
        if not state["lost"]:
            ended(True)
    ties(source, "prepare", prepare)
    ties(source, "drag-begin", begin)
    ties(source, "drag-cancel", cancelled)
    ties(source, "drag-end", end)
    widget.add_controller(source)
    if only:
        press = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        ties(press, "pressed", lambda gesture, *_: gesture.set_state(Gtk.EventSequenceState.CLAIMED))
        widget.add_controller(press)
        press.group(source)
    return source


def _drag_on_windows(ties, widget, path, ended, only):
    """Explorer's own drag, started once the pointer has moved as far as GTK's would need."""
    from gi.repository import GLib

    from .windows.drag import drag
    from .windows.windows import handle
    pull = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
    state = {"going": False}

    def begin(gesture, _x, _y):
        state["going"] = False
        if only:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def moved(gesture, x, y):
        far = Gtk.Settings.get_default().get_property("gtk-dnd-drag-threshold")
        if state["going"] or x * x + y * y < far * far:
            return
        file = path()
        if file is None:
            return
        state["going"] = True
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

        def run():
            window = widget.get_root()
            taken = drag(file, handle(window) if window is not None else 0)
            gesture.reset()  # the button was let go inside Windows' drag, which GTK never saw
            ended(taken)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(run)
    ties(pull, "drag-begin", begin)
    ties(pull, "drag-update", moved)
    widget.add_controller(pull)
    return pull


COPIES = {"text": "Copy text", "file": "Copy file", "path": "Copy path"}


def copy_button(ties, call, label="Copy", tip="Copy the picture (Ctrl+C)", **more):
    """One button for what is wanted most: "Copy" copies the picture. The arrow beside it opens a small menu with the rest."""
    menu, group = Gio.Menu(), Gio.SimpleActionGroup()
    for name, choice in more.items():
        action = Gio.SimpleAction.new(name, None)
        ties(action, "activate", lambda _action, _nothing, run=choice: run())
        group.add_action(action)
        menu.append(COPIES[name], f"copy.{name}")
    button = Adw.SplitButton(label=label, tooltip_text=tip, dropdown_tooltip="More to copy", menu_model=menu, valign=Gtk.Align.CENTER)
    button.insert_action_group("copy", group)
    ties(button, "clicked", lambda *_: call())
    return button
