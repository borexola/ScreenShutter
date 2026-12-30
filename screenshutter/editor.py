"""Marking up a picture. The marks stay changeable until the picture is copied or saved; only then they become part
of it. What is under a "hide" mark is not in what comes out at all."""
from __future__ import annotations

import math
import time
from dataclasses import replace
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk

from . import handover, marks, naming, overlay, pixels, render, ruler
from .marks import COLOURS, History, Mark
from .style import PURPLE, rgba
from .system import BIN
from .ties import Ties, hang, put_away, take_all_off

TIPS = {marks.SELECT: ("Select", "Move, resize or delete something you drew"),
        marks.ARROW: ("Arrow", "Drag from the tail to the point"), marks.LINE: ("Line", "Shift = straight"),
        marks.BOX: ("Box", "Shift = square"), marks.ELLIPSE: ("Ellipse", "Shift = circle"),
        marks.PEN: ("Pen", "Draw freely"), marks.HIGHLIGHT: ("Highlight", "Drag over text. Shift = straight"),
        marks.TEXT: ("Text", "Click where it should start"),
        marks.STEP: ("Steps", "Click to put 1, 2, 3 … in the picture"),
        marks.HIDE: ("Hide", "Drag over something private: it is taken out of the picture for good"),
        marks.RULER: ("Ruler", "Drag to show how many pixels something is"),
        marks.CROP: ("Crop", "Drag around what should be left")}
GROUPS = ((marks.SELECT,), (marks.ARROW, marks.LINE, marks.BOX, marks.ELLIPSE, marks.PEN, marks.HIGHLIGHT),
          (marks.TEXT, marks.STEP, marks.HIDE, marks.RULER), (marks.CROP,))
CHECK, MARGIN, GRIP, BARS = 12, 24, 5, 170
APART = 26  # screen pixels between the handles of a mark, at least
REST = 0.8  # seconds without drawing until the small bar appears beside what was just drawn
ZOOMS = (0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.5, 2, 3, 4, 6, 8)
CURSORS = {"nw": "nwse-resize", "se": "nwse-resize", "ne": "nesw-resize", "sw": "nesw-resize", "n": "ns-resize",
           "s": "ns-resize", "e": "ew-resize", "w": "ew-resize", "start": "move", "end": "move"}


class Canvas(Gtk.Widget):
    """The picture with everything on it, at the chosen zoom."""

    def __init__(self, editor: "Editor"):
        super().__init__(hexpand=True, vexpand=True, focusable=True, overflow=Gtk.Overflow.HIDDEN)
        self.editor = editor

    def do_measure(self, orientation, _for_size):
        if self.editor.zoom is None:
            return 0, 0, -1, -1
        size = self.editor.view_size[0 if orientation == Gtk.Orientation.HORIZONTAL else 1]
        needed = math.ceil(size * self.editor.zoom / self.dense()) + 2 * MARGIN
        return needed, needed, -1, -1

    def do_size_allocate(self, _width, _height, _baseline):
        if self.editor is not None and self.editor.zoom is None:
            GLib.idle_add(self._new_size)  # a label must not change in the middle of this

    def _new_size(self):
        if self.editor is not None:
            self.editor.show_zoom()
        return GLib.SOURCE_REMOVE

    def dense(self) -> float:
        surface = self.get_native().get_surface() if self.get_native() else None
        return surface.get_scale() if surface else 1.0

    def place(self) -> tuple[float, float, float]:
        """Size of a picture pixel on the screen, and where the original's top left corner is."""
        width, height = self.editor.view_size
        dense = self.dense()
        if self.editor.zoom is None:
            scale = max(0.01, min((self.get_width() - 2 * MARGIN) / width, (self.get_height() - 2 * MARGIN) / height,
                                  1 / dense))
        else:
            scale = self.editor.zoom / dense
        left = round((self.get_width() - width * scale) / 2 * dense) / dense
        top = round((self.get_height() - height * scale) / 2 * dense) / dense
        crop = self.editor.view
        return scale, left - crop[0] * scale, top - crop[1] * scale

    def to_picture(self, x, y) -> tuple[float, float]:
        scale, left, top = self.place()
        return (x - left) / scale, (y - top) / scale

    def do_snapshot(self, snapshot):
        editor, (scale, left, top) = self.editor, self.place()
        view = editor.view
        area = Graphene.Rect().init(left + view[0] * scale, top + view[1] * scale,
                                    (view[2] - view[0]) * scale, (view[3] - view[1]) * scale)
        shape = Gsk.RoundedRect()
        shape.init_from_rect(area, 0)
        snapshot.append_outset_shadow(shape, rgba("#000000", 0.35), 0, 4, 0, 18)
        snapshot.push_clip(area)
        shown = scale * self.dense()
        filter_ = Gsk.ScalingFilter.NEAREST if shown >= 0.999 else Gsk.ScalingFilter.TRILINEAR
        live = editor.live
        drawn = live is not None and live.kind != marks.CROP and (live.counts or live.kind == marks.TEXT)
        light = drawn and live.kind == marks.HIGHLIGHT and render.is_dark(editor.base, live)
        if light:  # what comes first is under what comes second
            snapshot.push_blend(Gsk.BlendMode.SCREEN)
        for box, texture in ((None, editor.texture), *editor.shown):
            x0, y0, x1, y1 = box or (0, 0, *editor.size)
            place = Graphene.Rect().init(left + x0 * scale, top + y0 * scale, (x1 - x0) * scale, (y1 - y0) * scale)
            if editor.see_through:  # also under each part, or what is below it would be seen through it
                self.checks(snapshot, area, place)
            snapshot.append_scaled_texture(texture, filter_, place)
        if light:
            snapshot.pop()
        if drawn:
            x0, y0, x1, y1 = render.painted(live, editor.base)  # no larger than it has to be: it is sent to the graphics card
            part = Graphene.Rect().init(left + x0 * scale - 2, top + y0 * scale - 2, (x1 - x0) * scale + 4, (y1 - y0) * scale + 4)
            context = snapshot.append_cairo(part)
            context.translate(left, top)
            context.scale(scale, scale)
            if live.kind == marks.HIDE:  # shown as a plain plate until it is let go
                x0, y0, x1, y1 = live.box
                context.rectangle(x0, y0, x1 - x0, y1 - y0)
                context.set_source_rgba(0.12, 0.09, 0.22, 0.9)
                context.fill()
            else:
                render.paint(context, live, light)
            del context
        if light:
            snapshot.pop()
        snapshot.pop()
        if live is not None and live.kind == marks.CROP:
            self.crop_shade(snapshot, area, live.box, scale, left, top)
        if editor.hovered is not None and editor.hovered < len(editor.history.now.marks) and live is None:
            self.glow(snapshot, area, editor.history.now.marks[editor.hovered], scale, left, top)
        chosen = editor.live if editor.live is not None and editor.changing else editor.chosen
        if chosen is not None and not editor.always:
            self.grips(snapshot, chosen, scale, left, top)

    @staticmethod
    def checks(snapshot, area, place):
        """The checkered pattern that means "nothing here"."""
        tile = Graphene.Rect().init(area.origin.x, area.origin.y, CHECK * 2, CHECK * 2)
        snapshot.push_repeat(place, tile)
        snapshot.append_color(rgba("#d5d3de"), tile)
        for x, y in ((0, 0), (CHECK, CHECK)):
            snapshot.append_color(rgba("#f1f0f6"), Graphene.Rect().init(tile.origin.x + x, tile.origin.y + y, CHECK, CHECK))
        snapshot.pop()

    def glow(self, snapshot, area, mark, scale, left, top):
        """A light outline around what a press would take."""
        context = snapshot.append_cairo(area)
        context.translate(left, top)
        context.scale(scale, scale)
        render.glow(context, mark, 1 / scale)
        del context

    def crop_shade(self, snapshot, area, box, scale, left, top):
        x0, y0 = max(area.origin.x, left + box[0] * scale), max(area.origin.y, top + box[1] * scale)
        x1 = min(area.origin.x + area.size.width, left + box[2] * scale)
        y1 = min(area.origin.y + area.size.height, top + box[3] * scale)
        right, bottom = area.origin.x + area.size.width, area.origin.y + area.size.height
        for shade in ((area.origin.x, area.origin.y, area.size.width, y0 - area.origin.y),
                      (area.origin.x, y1, area.size.width, bottom - y1), (area.origin.x, y0, x0 - area.origin.x, y1 - y0),
                      (x1, y0, right - x1, y1 - y0)):
            if shade[2] > 0 and shade[3] > 0:
                snapshot.append_color(rgba("#0b0818", 0.62), Graphene.Rect().init(*shade))
        outline = Gsk.RoundedRect()
        outline.init_from_rect(Graphene.Rect().init(x0 - 2, y0 - 2, x1 - x0 + 4, y1 - y0 + 4), 0)
        snapshot.append_border(outline, [2] * 4, [rgba(PURPLE)] * 4)

    def grips(self, snapshot, mark, scale, left, top):
        x0, y0, x1, y1 = marks.room(mark)  # around all that is painted: a highlight is wider than its points
        box = Graphene.Rect().init(left + x0 * scale - 5, top + y0 * scale - 5, (x1 - x0) * scale + 10, (y1 - y0) * scale + 10)
        if mark.kind not in marks.FROM_TO:
            context = snapshot.append_cairo(Graphene.Rect().init(box.origin.x - 2, box.origin.y - 2, box.size.width + 4, box.size.height + 4))
            context.rectangle(box.origin.x, box.origin.y, box.size.width, box.size.height)
            context.set_line_width(1.5)
            context.set_source_rgb(1, 1, 1)
            context.stroke_preserve()
            context.set_dash([5, 4])
            context.set_source_rgb(0.36, 0.25, 0.85)
            context.stroke()
            del context
        for x, y in marks.handles(mark, APART / scale).values():
            x, y = left + x * scale, top + y * scale
            for reach, colour in ((GRIP + 2, "#ffffff"), (GRIP, PURPLE)):
                dot = Gsk.RoundedRect()
                dot.init_from_rect(Graphene.Rect().init(x - reach, y - reach, 2 * reach, 2 * reach), reach)
                snapshot.push_rounded_clip(dot)
                snapshot.append_color(rgba(colour), dot.bounds)
                snapshot.pop()


class Editor(Adw.ApplicationWindow):
    """`original`: where the picture is saved already, if it is. `handled`: it was copied or saved before. `copy`: put
    the plain picture on the clipboard as soon as the window has the focus (Wayland gives it only then)."""

    def __init__(self, app, image, original: Path | None, handled: bool, copy: bool = False):
        super().__init__(application=app, title="Mark up", icon_name=app.get_application_id(), width_request=600, height_request=360)
        self.image, self.original, self.app, self.ties = image, original, app, Ties()
        self.size = image.size
        self.see_through = image.getextrema()[3][0] < 255
        self.base = render.surface_from(image)
        self.history = History(handled)
        self.files = {self.history.now: original} if original is not None else {}  # what is in which file
        self.jobs: list = []  # what is being copied or saved, one after another
        self.made = None  # a file that was only made for dragging it out
        self.live: Mark | None = None  # what is being drawn or changed right now
        self.changing: str | None = None  # "move" or the name of the handle that is pulled
        self.selected: int | None = None
        self.fresh = False  # the selected one was just drawn, not picked
        self.again = False  # the press was on what was selected before
        self.clicked = None  # where the last click selected something
        self.hovered: int | None = None  # what a press here would select
        self.always = False  # Ctrl is held: draw, whatever is there
        self.lifted = 0.0  # when the pen was lifted, while it is still being written with
        self.rests = 0.0  # from when on the small bar may appear
        self.timers = {}
        self.grabbed = (0, 0)
        self.leaving = self.asking = False  # it closes once everything is saved; it asks about the first picture
        self.zoom: float | None = None  # screen pixels per picture pixel; None: as large as fits
        self.tool = marks.ARROW
        self.colours = {tool: COLOURS["Red"] for tool in marks.TOOLS}
        self.colours |= {marks.HIGHLIGHT: COLOURS["Yellow"], marks.RULER: COLOURS["Purple"]}
        self.line = marks.line_width(*self.size)
        self.letters = max(16, min(64, self.line * 7))
        self.filling = False
        self.texture = self._texture(self.base)
        self.shown, self.patches = (), {}  # what is drawn over it: the parts with marks, and the ones made before
        self.build()
        self.redo_picture()
        self.fill_tools()
        width, height = self.size  # large enough to show the picture as it is, when the monitor has the room
        screen = app.settings.default(app.monitors.layout).rect
        self.set_default_size(int(min(screen.width * 0.86, max(1060, width + 2 * MARGIN))),
                              int(min(screen.height * 0.86, max(640, height + 2 * MARGIN + BARS))))
        self.copy_first = copy
        self.ticket = app.clipboard.reserve() if copy else None  # a copy after this one (a second shot, Copy text) wins
        self.copied_as = None  # which copy of the clipboard's is our plain picture, while it may be the newest
        if copy:
            self.ties(self, "notify::is-active", lambda *_: self.is_active() and self._copy_first())
            self.later("copy-first", 1.5, self._copy_first)  # it never got the focus: then the usual way

    def _copy_first(self):
        """The shot as it was taken. Not `history.keep`: it was not copied like this on purpose, so closing still asks."""
        if "copy-first" in self.timers:
            GLib.source_remove(self.timers.pop("copy-first"))
        if not self.copy_first or self.ties.over:
            return
        if self in self.app.hidden:
            return  # away for a New shot: tried again when it has the focus back, unless something newer was copied
        self.copy_first = False
        if self.app.clipboard.newest != self.ticket or self.hides():
            return  # something newer is on the clipboard, or something is hidden already
        from .app import trace

        def copied(ok):
            trace(f"copy first {ok}")
            if not self.jobs:  # a Copy or Save of its own says more
                self.say("Copied to the clipboard" if ok else "Not copied to the clipboard", 2)
        self.app.clipboard.put(self.image, copied, texture=self.texture, ticket=self.ticket)
        self.copied_as = self.ticket

    def hides(self) -> bool:
        return any(mark.kind == marks.HIDE for mark in self.history.now.marks)

    def _hidden_now(self):
        """The plain picture must not stay on the clipboard once something in it is hidden. Undo does not put it back."""
        if not self.hides():
            return
        self.copy_first = False
        if self.copied_as is not None:
            taken, self.copied_as = self.app.clipboard.take_back(self.copied_as), None
            from .app import trace
            trace(f"taken back {taken}")
            if taken:
                self.say("Taken off the clipboard: it showed what you hid", 3)

    @property
    def unsaved(self) -> bool:
        return self.history.unsaved or self.live is not None and self.live.counts or bool(self.jobs)

    @property
    def view(self):
        """What is left after cropping."""
        return self.history.now.crop or (0, 0, *self.size)

    @property
    def view_size(self):
        return self.view[2] - self.view[0], self.view[3] - self.view[1]

    @property
    def chosen(self) -> Mark | None:
        items = self.history.now.marks
        return items[self.selected] if self.selected is not None and self.selected < len(items) else None

    # ----- the window

    def build(self):
        header = Adw.HeaderBar()
        self.heading = Adw.WindowTitle(title="Mark up")
        header.set_title_widget(self.heading)

        def button(icon, tip, call, *classes):
            made = Gtk.Button(icon_name=icon, tooltip_text=tip)
            for name in classes:
                made.add_css_class(name)
            self.ties(made, "clicked", lambda *_: call())
            return made
        self.undo_button = button("edit-undo-symbolic", "Undo (Ctrl+Z)", self.undo)
        self.redo_button = button("edit-redo-symbolic", "Redo (Ctrl+Shift+Z)", self.redo)
        for item in (self.undo_button, self.redo_button, self._new_button()):
            header.pack_start(item)
        save = Gtk.Button(label="Save", tooltip_text="Save as a new picture (Ctrl+S)")
        save.add_css_class("suggested-action")
        self.ties(save, "clicked", lambda *_: self.do_save())
        save_as = Gtk.Button(label="Save as…", tooltip_text="Choose the name, the folder, and PNG, JPEG or WebP (Ctrl+Shift+S)")
        self.ties(save_as, "clicked", lambda *_: self.do_save_as())
        copies = handover.copy_button(self.ties, self.do_copy, text=self.copy_words, file=self.copy_file, path=self.copy_path)
        grip = Gtk.Image(icon_name="screenshutter-drag-symbolic", pixel_size=16,
                         tooltip_text="Drag this into a chat, a mail or a folder. The picture is saved for that")
        grip.add_css_class("ss-grip")
        grip.set_cursor_from_name("grab")
        click = Gtk.GestureClick()  # it looks like something to click, so a click says what to do
        self.ties(click, "released", lambda *_: self.say("Hold it, and drag it into a chat, a mail or a folder", 4))
        grip.add_controller(click)
        handover.drag_out(self.ties, grip, self._file_to_drag, self.preview, self._dragged, only=True)
        for item in (save, save_as, copies, grip):
            header.pack_end(item)

        tools = self.tools = Gtk.Box(spacing=2, halign=Gtk.Align.CENTER)
        tools.add_css_class("ss-toolbar")
        self.tool_buttons, self.tool_names = {}, []
        letters = {tool: key.upper() for key, tool in marks.KEYS.items()}
        first = None
        for number, group in enumerate(GROUPS):
            if number:
                tools.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, margin_start=6, margin_end=6))
            for tool in group:
                name, tip = TIPS[tool]
                content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                content.append(Gtk.Image(icon_name=f"screenshutter-{tool}-symbolic", pixel_size=18))
                content.append(Gtk.Label(label=name))
                self.tool_names.append(content.get_last_child())
                made = Gtk.ToggleButton(child=content, tooltip_text=f"{name} ({letters[tool]})\n{tip}", group=first,
                                        focus_on_click=False)  # so that the keys still go to the picture
                for css in ("flat", "ss-tool"):
                    made.add_css_class(css)
                self.ties(made, "toggled", self._tool_clicked, tool)
                first = first or made
                self.tool_buttons[tool] = made
                tools.append(made)

        self.canvas = Canvas(self)
        self.scroller = Gtk.ScrolledWindow(child=self.canvas, hexpand=True, vexpand=True)
        self.scroller.add_css_class("ss-canvas")
        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        self.ties(drag, "drag-begin", self._begin)
        self.ties(drag, "drag-update", self._update)
        self.ties(drag, "drag-end", self._end)
        self.canvas.add_controller(drag)
        double = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        self.ties(double, "pressed", self._pressed)
        self.canvas.add_controller(double)
        menu = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        self.ties(menu, "released", self._menu)  # not earlier: letting go would choose what is under the pointer
        self.canvas.add_controller(menu)
        motion = Gtk.EventControllerMotion()
        self.ties(motion, "motion", self._hover)
        self.ties(motion, "leave", self._left)
        self.canvas.add_controller(motion)
        tab = Gtk.EventControllerKey()
        self.ties(tab, "key-pressed", self._tab)
        self.canvas.add_controller(tab)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL,
                                          propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self.ties(wheel, "scroll", self._scrolled)
        self.scroller.add_controller(wheel)
        self.entry = Gtk.Entry(placeholder_text="Type, then press Enter", width_chars=30)
        self.ties(self.entry, "changed", self._text_typed)
        self.ties(self.entry, "activate", lambda *_: self.popover.popdown())
        self.popover = Gtk.Popover(child=self.entry, position=Gtk.PositionType.BOTTOM)
        self.popover.set_parent(self.canvas)
        self.ties(self.popover, "closed", self._text_done)

        # Colour, thickness and zoom at the bottom, close to the picture and always in the same place.
        self.colour_box = Gtk.Box(spacing=5, valign=Gtk.Align.CENTER)
        self.colour_buttons = {}
        first = None
        for name, value in COLOURS.items():
            made = Gtk.ToggleButton(tooltip_text=name, group=first, valign=Gtk.Align.CENTER, focus_on_click=False)
            for css in ("ss-colour", name.lower()):
                made.add_css_class(css)
            self.ties(made, "toggled", self._colour_clicked, value)
            first = first or made
            self.colour_buttons[value] = made
            self.colour_box.append(made)
        self.other_colour = Gtk.ToggleButton(group=first, visible=False)  # none of the seven
        self.colour_box.append(self.other_colour)
        self.picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False, title="Another colour"),
                                            tooltip_text="Another colour", valign=Gtk.Align.CENTER)
        self.picker.get_first_child().set_focus_on_click(False)
        self.ties(self.picker, "notify::rgba", self._colour_picked)
        self.colour_box.append(self.picker)

        self.size_label = Gtk.Label(width_chars=9, xalign=1)
        self.size_scale = Gtk.Scale(width_request=150, draw_value=False, valign=Gtk.Align.CENTER, focus_on_click=False,
                                    adjustment=Gtk.Adjustment(lower=1, upper=30, step_increment=1, page_increment=4))
        self.ties(self.size_scale, "value-changed", self._size_changed)
        self.size_value = Gtk.Label(width_chars=5, xalign=0)
        self.size_value.add_css_class("numeric")
        sizes = Gtk.Box(spacing=8)
        for item in (self.size_label, self.size_scale, self.size_value):
            sizes.append(item)
        self.size_box = sizes

        zoom = Gtk.Box(spacing=0, valign=Gtk.Align.CENTER)
        zoom.append(button("zoom-out-symbolic", "Smaller (−)", lambda: self.step_zoom(-1), "flat"))
        self.zoom_button = Gtk.Button(width_request=64)
        self.zoom_button.add_css_class("flat")
        self.ties(self.zoom_button, "clicked", lambda *_: self.set_zoom(1.0 if self.zoom is None else None))
        zoom.append(self.zoom_button)
        zoom.append(button("zoom-in-symbolic", "Larger (+)", lambda: self.step_zoom(1), "flat"))
        bottom = Gtk.CenterBox()
        bottom.add_css_class("ss-toolbar")
        bottom.set_start_widget(self.colour_box)
        bottom.set_center_widget(sizes)
        bottom.set_end_widget(zoom)

        # What can be done with the selected mark, beside it. It lies over the picture and is no part of it.
        self.small_bar = Gtk.Box(spacing=2, visible=False)
        self.small_bar.add_css_class("ss-small-bar")
        self.small_buttons = {}
        for name, icon, tip, call in (("edit", "text", "Change the text (double click)", self.edit),
                                      ("duplicate", "duplicate", "Duplicate (Ctrl+D)", self.duplicate),
                                      ("front", "front", "Bring to front", lambda: self.reorder(True)),
                                      ("back", "back", "Send to back", lambda: self.reorder(False)),
                                      ("delete", "bin", "Delete (Delete)", self.delete)):
            made = button(f"screenshutter-{icon}-symbolic", tip, call, "flat")
            made.set_focusable(False)
            self.small_buttons[name] = made
            self.small_bar.append(made)
        self.hint = Gtk.Label(label="Drag to move it. Hold Ctrl to draw here instead", halign=Gtk.Align.CENTER,
                              valign=Gtk.Align.END, margin_bottom=14, can_target=False)
        self.hint.add_css_class("ss-hint")
        self.over = Gtk.Overlay(child=self.scroller)
        self.over.add_overlay(self.small_bar)
        self.over.add_overlay(self.hint)
        self.ties(self.over, "get-child-position", self._bar_place)
        above = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self.ties(above, "motion", lambda controller, *_: self._set_always(
            bool(controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK)))
        self.over.add_controller(above)
        for way in (self.scroller.get_hadjustment(), self.scroller.get_vadjustment()):
            self.ties(way, "value-changed", lambda *_: self.over.queue_allocate())
        group = Gio.SimpleActionGroup()
        self.choices = {}
        for name, call in (("edit", self.edit), ("duplicate", self.duplicate), ("front", lambda: self.reorder(True)),
                           ("back", lambda: self.reorder(False)), ("delete", self.delete)):
            action = Gio.SimpleAction.new(name, None)
            self.ties(action, "activate", lambda _a, _p, run=call: run())
            group.add_action(action)
            self.choices[name] = action
        self.insert_action_group("mark", group)

        self.toasts = Adw.ToastOverlay(child=self.over)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(header)
        view.add_top_bar(tools)
        view.add_bottom_bar(bottom)
        self.set_content(view)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 890sp"))
        self.ties(narrow, "apply", lambda *_: self.arrange(True))
        self.ties(narrow, "unapply", lambda *_: self.arrange(False))
        self.add_breakpoint(narrow)
        keys = Gtk.EventControllerKey()  # after the text entry had its chance, so typing "a" there is an "a"
        self.ties(keys, "key-pressed", self._key)
        self.ties(keys, "key-released", lambda _c, value, *_: value in CONTROL and self._set_always(False))
        self.add_controller(keys)
        self.ties(self, "notify::is-active", lambda *_: self._set_always(False))
        self.ties(self, "close-request", self._closing)

    def arrange(self, narrow):
        """In a narrow window the tools are only pictures; their names are in the tips."""
        for name in (*self.tool_names, self.size_label):
            name.set_visible(not narrow)
        (self.tools.add_css_class if narrow else self.tools.remove_css_class)("narrow")
        self.size_scale.set_size_request(80 if narrow else 150, -1)

    # ----- keeping what is shown right

    def redo_picture(self, without: int | None = None):
        """The picture with the marks in it; `without` leaves out the one that is being changed. Only the parts with
        marks are drawn, and of those only the ones that are new: the whole of a large picture takes 40 ms."""
        items = [m for i, m in enumerate(self.history.now.marks) if i != without]
        wanted = render.patches(self.base, items)
        self.patches = {key: self.patches.get(key) or self._texture(render.patch(self.base, *key)) for key in wanted}
        self.shown = tuple((box, texture) for (box, _marks), texture in self.patches.items())
        self.refresh()

    @staticmethod
    def _texture(surface):
        surface.flush()  # bytes(): GLib.Bytes.new copies a memoryview one byte at a time, 0.8 s for 50 MB
        return Gdk.MemoryTexture.new(surface.get_width(), surface.get_height(), Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                     GLib.Bytes.new(bytes(surface.get_data())), surface.get_stride())

    def preview(self):
        """The picture as it is now, for the pointer to carry."""
        snapshot, whole = Gtk.Snapshot(), Graphene.Rect().init(0, 0, *self.size)
        snapshot.append_texture(self.texture, whole)
        for box, texture in self.shown:
            snapshot.append_texture(texture, Graphene.Rect().init(box[0], box[1], box[2] - box[0], box[3] - box[1]))
        return snapshot.to_paintable(Graphene.Size().init(*self.size))

    def refresh(self):
        self.undo_button.set_sensitive(self.history.can_undo)
        self.redo_button.set_sensitive(self.history.can_redo)
        self.heading.set_subtitle("{} × {} pixels".format(*self.view_size))
        self.show_zoom()
        self.canvas.queue_resize()
        self.canvas.queue_draw()
        self.show_bar()

    def show_zoom(self):
        """In per cent, also when the picture is as large as fits: 100 is one pixel of it on one of the screen."""
        self.zoom_button.set_label(f"{round(self.canvas.place()[0] * self.canvas.dense() * 100)} %")
        self.zoom_button.set_tooltip_text("As large as fits. Click for its real size (1)" if self.zoom is None
                                          else "Click to fit it into the window (0)")

    def fill_tools(self):
        """Colour and size belong to the selected mark, or else to the tool."""
        self.filling = True
        self.tool_buttons[self.tool].set_active(True)
        mark = self.chosen
        kind = mark.kind if mark else self.tool
        colour = mark.colour if mark else self.colours[self.tool]
        self.colour_box.set_sensitive(kind not in (marks.HIDE, marks.CROP) and (mark or kind != marks.SELECT))
        self.colour_buttons.get(colour, self.other_colour).set_active(True)
        self.picker.set_rgba(rgba(colour))
        written = kind in marks.WRITTEN
        self.size_box.set_sensitive(kind not in (marks.HIDE, marks.CROP) and (mark or kind != marks.SELECT))
        self.size_label.set_label("Text size" if written else "Thickness")
        self.size_scale.update_property([Gtk.AccessibleProperty.LABEL], [self.size_label.get_label()])
        value = mark.size if mark else self.letters if written else self.line
        self.size_scale.set_range(*(10, 160) if written else (1, 30))
        self.size_scale.set_value(value)
        self.size_value.set_label(f"{round(value)} px")
        self.filling = False

    @property
    def cursor(self) -> str:
        return {marks.SELECT: "default", marks.TEXT: "text"}.get(self.tool, "crosshair")

    def after_change(self):
        if self.selected is not None and self.selected >= len(self.history.now.marks):
            self.selected = None
        self._hidden_now()
        self.redo_picture()
        self.fill_tools()

    # ----- tools, colour, size, zoom

    def _tool_clicked(self, made, tool):
        if made.get_active() and not self.filling:
            self.set_tool(tool)

    def set_tool(self, tool):
        self.finish()
        self.tool = tool
        self.select(None)
        self.canvas.set_cursor_from_name(self.cursor)
        self.after_change()

    def _colour_clicked(self, made, value):
        if made.get_active() and not self.filling:
            self.set_colour(value)

    def _colour_picked(self, *_):
        if not self.filling:
            picked = self.picker.get_rgba()
            self.set_colour("#{:02x}{:02x}{:02x}".format(*(round(c * 255) for c in (picked.red, picked.green, picked.blue))))

    # Colour and size: what is selected changes. When its own tool is on, the next one gets the same, so what the bar
    # shows after drawing is also what comes next. A mark of another kind changes alone.

    def set_colour(self, value):
        self.settle()
        mark = self.chosen
        if mark is None or mark.kind == self.tool:
            self.colours[self.tool] = value
        if mark is not None:
            self.history.change(self.selected, replace(mark, colour=value))
            self.after_change()
        else:
            self.fill_tools()

    def _size_changed(self, scale):
        if self.filling:
            return
        value = round(scale.get_value())
        self.settle()
        mark = self.chosen
        if mark is None or mark.kind == self.tool:
            if self.tool in marks.WRITTEN:
                self.letters = value
            else:
                self.line = value
        if mark is not None and value != round(mark.size):
            new = replace(mark, size=value)
            if mark.kind == marks.TEXT:
                new = replace(new, extent=render.text_extent(mark.text, value))
            self.history.change(self.selected, new, "size")
            self.redo_picture()
            self.later("step", REST, self.history.settle)
        self.size_value.set_label(f"{value} px")

    def set_zoom(self, zoom, at=None):
        """`at`: the place on the canvas that should stay where it is."""
        spot = self.canvas.to_picture(*at) if at else None
        self.zoom = zoom
        self.refresh()
        if spot and zoom:
            offset = [at[0] - self.scroller.get_hadjustment().get_value(), at[1] - self.scroller.get_vadjustment().get_value()]

            def follow():
                scale, left, top = self.canvas.place()
                self.scroller.get_hadjustment().set_value(left + spot[0] * scale - offset[0])
                self.scroller.get_vadjustment().set_value(top + spot[1] * scale - offset[1])
                return GLib.SOURCE_REMOVE
            GLib.timeout_add(20, follow)

    def step_zoom(self, direction, at=None):
        now = self.canvas.place()[0] * self.canvas.dense()
        choices = [z for z in ZOOMS if (z > now * 1.01 if direction > 0 else z < now * 0.99)]
        if choices:
            self.set_zoom(choices[0] if direction > 0 else choices[-1], at)

    def _scrolled(self, controller, _dx, dy):
        if controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK and dy:
            place = controller.get_current_event().get_position()
            spot = self.get_child().translate_coordinates(self.canvas, place[1], place[2]) if place[0] else None
            self.step_zoom(-1 if dy > 0 else 1, spot)
            return True
        return False

    # ----- the pointer

    @property
    def slack(self) -> float:
        return 8 / self.canvas.place()[0]

    def within(self, x, y):
        left, top, right, bottom = self.view
        return min(max(left, x), right), min(max(top, y), bottom)

    def later(self, name, seconds, call):
        """Once, and not before the last wish of this name is that long ago."""
        if name in self.timers:
            GLib.source_remove(self.timers.pop(name))

        def now():
            del self.timers[name]
            call()
            return GLib.SOURCE_REMOVE
        self.timers[name] = GLib.timeout_add(int(seconds * 1000), now)

    # What a press does. It takes a mark that is already there, also with a drawing tool on, and draws everywhere else.
    # So that drawing on top of others stays easy, only the line of a box, an ellipse, an arrow or a pen stroke counts
    # and not the place inside. Holding Ctrl always draws. And while somebody writes with the pen nothing is taken: an
    # "E" has three strokes that start on the first one.

    def aim(self, spot, always=False) -> tuple[int | None, str | None]:
        """Which mark is meant here, and "move" or the name of its handle."""
        if self.tool == marks.CROP or always and self.tool != marks.SELECT \
                or self.tool == marks.PEN and time.monotonic() - self.lifted < REST:
            return None, None
        items, chosen, slack = self.history.now.marks, self.chosen, self.slack / 2
        if chosen is not None:
            handle = marks.handle_at(chosen, *spot, self.slack * 1.3, self.apart)
            if handle or marks.on(chosen, *spot, slack):
                return self.selected, handle or "move"
        under = marks.stack(items, *spot, slack)
        if not under and chosen is not None and chosen.kind not in marks.FROM_TO and marks.inside(chosen, *spot) \
                and (self.tool == marks.SELECT or not self.fresh):
            return self.selected, "move"
        under = under or self.tool == marks.SELECT and marks.stack(items, *spot, slack, True)
        return (under[0], "move") if under else (None, None)

    @property
    def apart(self) -> float:
        return APART / self.canvas.place()[0]

    def select(self, index, fresh=False):
        self.selected, self.fresh, self.hovered = index, fresh, None
        self.history.settle()

    def _hover(self, controller, x, y):
        if self.live is not None or self.changing is not None:
            return
        always = bool(controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK)
        index, grip = self.aim(self.canvas.to_picture(x, y), always)
        self.canvas.set_cursor_from_name(self.cursor if index is None else CURSORS.get(grip, "move"))
        hovered = index if index != self.selected else None
        if hovered != self.hovered:
            self.hovered = hovered
            self.canvas.queue_draw()
        self._hint(index is not None and self.tool != marks.SELECT)

    def _left(self, *_):
        self._hint(False)
        self.settle()
        if self.hovered is not None:
            self.hovered = None
            self.canvas.queue_draw()

    def _hint(self, on):
        (self.hint.add_css_class if on else self.hint.remove_css_class)("on")

    def _set_always(self, on):
        if on != self.always:
            self.always = on
            if on:
                self.hovered = None
                self._hint(False)
                if self.tool != marks.SELECT:
                    self.canvas.set_cursor_from_name(self.cursor)
            self.canvas.queue_draw()
            self.show_bar()

    def _pressed(self, _gesture, count, x, y):
        chosen = self.chosen
        if count == 2 and chosen is not None and chosen.kind == marks.TEXT and self.tool != marks.CROP \
                and marks.on(chosen, *self.canvas.to_picture(x, y), self.slack / 2):
            self.edit()

    def _begin(self, gesture, x, y):
        if self.live is not None and self.live.kind == marks.TEXT:
            return  # a double click on it has opened it for writing
        self.canvas.grab_focus()
        spot = self.canvas.to_picture(x, y)
        index, grip = self.aim(spot, bool(gesture.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK))
        self.changing, self.grabbed = grip, spot
        self.again = index is not None and index == self.selected
        if not self.again:
            self.settle()
            self.select(index)
            self.fill_tools()
        self._hint(False)
        self.refresh()
        if index is not None or self.tool == marks.SELECT:
            return
        self.clicked = None
        spot = self.within(*spot)
        colour, line = self.colours[self.tool], self.line
        if self.tool == marks.TEXT:
            self.write(Mark(marks.TEXT, (spot,), colour, self.letters))
        elif self.tool == marks.STEP:
            self.live = Mark(marks.STEP, (spot,), colour, self.letters, number=marks.next_number(self.history.now.marks))
        else:
            points = (spot,) if self.tool in marks.FREE else (spot, spot)
            self.live = Mark(self.tool, points, colour, line, seed=render.new_seed() if self.tool == marks.HIDE else 0)
        self.show_bar()
        self.canvas.queue_draw()

    def _update(self, gesture, dx, dy):
        _, x, y = gesture.get_start_point()
        spot = self.canvas.to_picture(x + dx, y + dy)
        shift = bool(gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK)
        if self.changing is not None:
            self._change(spot, shift)
        elif self.live is not None and self.live.kind == marks.STEP:
            self.live = replace(self.live, points=(self.within(*spot),))
        elif self.live is not None and self.live.kind != marks.TEXT:
            old, spot = self.live, self.within(*spot)
            start = old.points[0]
            if shift:
                spot = ruler.square(start, spot) if old.kind in marks.AREAS else ruler.lock(start, spot)
            free = old.kind in marks.FREE and not shift
            self.live = replace(old, points=(*old.points, spot) if free else (start, spot))
        self.canvas.queue_draw()

    def _change(self, spot, shift):
        if self.chosen is None:
            return
        if self.live is None:
            if math.dist(spot, self.grabbed) * self.canvas.place()[0] < 3:
                return  # a click only selects
            self.redo_picture(without=self.selected)
        mark = self.chosen
        dx, dy = spot[0] - self.grabbed[0], spot[1] - self.grabbed[1]
        if self.changing == "move":
            self.live = marks.moved(mark, dx, dy)
            return
        place = marks.corner(mark, self.changing)  # by as much as the hand moves, so nothing jumps at the start
        spot = place[0] + dx, place[1] + dy
        if shift and self.changing in ("start", "end"):
            spot = ruler.lock(mark.points[-1] if self.changing == "start" else mark.points[0], spot)
        elif shift:
            spot = marks.in_proportion(mark, self.changing, *spot)
        self.live = marks.resized(mark, self.changing, *spot)

    def _end(self, gesture, dx, dy):
        self._update(gesture, dx, dy)
        live, changing = self.live, self.changing
        if live is not None and live.kind == marks.TEXT and changing is None:
            return  # being written, ends with the entry
        if live is None:
            self.changing = None
            if changing is None:
                return
            self._click(changing)
            self.after_change()
        else:
            self.finish()

    def finish(self):
        """What is being drawn, pulled or written right now is taken as it is, as if the mouse had been let go: before it
        is saved or copied, and when another tool is chosen. A mark that hides something must not get lost there."""
        self.popover.popdown()
        live, changing = self.live, self.changing
        if live is not None and live.kind == marks.TEXT and changing is None:
            self._text_done()
            return
        self.live = self.changing = None
        if live is None:
            return
        if changing is not None:
            if self.chosen is not None:
                self.clicked = None
                self.history.change(self.selected, live)
        elif live.kind == marks.CROP:
            box = marks.crop_box(live.box, self.size, self.history.now.crop) if live.counts else None
            if box and self.history.crop(box):
                self.set_tool(marks.SELECT)
                toast = Adw.Toast(title="Cropped", button_label="Undo", timeout=4)
                self.ties(toast, "button-clicked", lambda *_: self.undo())
                self.toasts.add_toast(toast)
        elif self.history.add(live):
            self.drawn()
        self.after_change()

    def _click(self, grip):
        """Pressed and let go on a mark. In the same place as the last click: the next one below."""
        spot, before = self.grabbed, self.clicked
        self.clicked, self.fresh = spot, False
        under = marks.stack(self.history.now.marks, *spot, self.slack / 2, self.tool == marks.SELECT)
        if self.again and grip == "move" and under:
            same = before is not None and math.dist(spot, before) <= self.slack / 2
            self.select(marks.following(under, self.selected) if same else under[0])

    def drawn(self):
        """What was just drawn stays selected. A pen stroke only once the writing has stopped."""
        self.clicked = None
        self.rests = time.monotonic() + REST
        if self.history.now.marks[-1].kind == marks.PEN:
            self.lifted = time.monotonic()
            self.later("pen", REST, self.settle)
        else:
            self.select(len(self.history.now.marks) - 1, True)
            self.later("bar", REST, self.show_bar)

    def settle(self):
        """The last pen stroke is taken as finished."""
        if self.lifted and self.live is None:
            self.lifted = 0.0
            items = self.history.now.marks
            if self.tool == marks.PEN and self.selected is None and items and items[-1].kind == marks.PEN:
                self.select(len(items) - 1, True)
                self.rests = 0.0
                self.fill_tools()
                self.refresh()

    # ----- the small bar

    def show_bar(self):
        mark = self.chosen
        show = mark is not None and self.live is None and self.changing is None and time.monotonic() >= self.rests \
            and not (self.always and self.tool != marks.SELECT) and not self.popover.get_visible()
        if show:
            left, top, right, bottom = self._on_screen(marks.room(mark))
            show = right > 0 and bottom > 0 and left < self.over.get_width() and top < self.over.get_height()
        if show:
            index, last = self.selected, len(self.history.now.marks) - 1
            self.small_buttons["edit"].set_visible(mark.kind == marks.TEXT)
            for name, use in (("front", index < last), ("back", index > 0)):
                self.small_buttons[name].set_sensitive(use)
            self.over.queue_allocate()
        self.small_bar.set_visible(show)

    def _on_screen(self, box):
        """A part of the picture as a part of the window below the tools."""
        scale, left, top = self.canvas.place()
        across, down = self.scroller.get_hadjustment().get_value(), self.scroller.get_vadjustment().get_value()
        return (left + box[0] * scale - across, top + box[1] * scale - down,
                left + box[2] * scale - across, top + box[3] * scale - down)

    def _bar_place(self, overlay, child, place):
        if child is not self.small_bar or self.chosen is None:
            return False
        _, wanted = child.get_preferred_size()
        x, y = marks.beside(self._on_screen(marks.room(self.chosen)), (wanted.width, wanted.height),
                            (overlay.get_width(), overlay.get_height()))
        place.x, place.y, place.width, place.height = round(x), round(y), wanted.width, wanted.height
        return True

    def _menu(self, gesture, _count, x, y):
        """Right click on a mark: the same choices."""
        if self.live is not None or self.changing is not None:
            return
        self.settle()
        index, _grip = self.aim(self.canvas.to_picture(x, y))
        if index is None:
            return
        if index != self.selected:
            self.select(index)
        self.fresh, self.clicked = False, None
        self.after_change()
        last = len(self.history.now.marks) - 1
        self.choices["front"].set_enabled(index < last)
        self.choices["back"].set_enabled(index > 0)
        parts = [[("Duplicate", "duplicate")], [("Bring to front", "front"), ("Send to back", "back")], [("Delete", "delete")]]
        if self.chosen.kind == marks.TEXT:
            parts[0].insert(0, ("Change the text", "edit"))
        # Not Gtk.PopoverMenu: it forgets the lines between the groups in its height, and the last entry is cut off.
        popover = Gtk.Popover(has_arrow=False, halign=Gtk.Align.START, css_classes=["menu", "ss-menu"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for number, part in enumerate(parts):
            if number:
                box.append(Gtk.Separator())
            for text, name in part:
                button = Gtk.Button(child=Gtk.Label(label=text, xalign=0), css_classes=["flat"], action_name=f"mark.{name}")
                self.ties(button, "clicked", lambda one: one.get_ancestor(Gtk.Popover).popdown())
                box.append(button)
        popover.set_child(box)
        hang(popover, self.canvas)
        place = Gdk.Rectangle()
        place.x, place.y, place.width, place.height = int(x), int(y), 1, 1
        popover.set_pointing_to(place)
        self.ties(popover, "closed", put_away)
        popover.popup()

    # ----- text

    def write(self, mark: Mark, index: int | None = None):
        """`index`: of the text that is changed; None for a new one."""
        self.writing = index
        if index is not None:
            self.redo_picture(without=index)
        self.live, self.changing = mark, None
        self.entry.set_text(mark.text)
        place = Gdk.Rectangle()
        scale, left, top = self.canvas.place()
        place.x, place.y = int(left + mark.points[0][0] * scale + 20), int(top + (mark.points[0][1] + mark.size * 1.4) * scale)
        place.width = place.height = 1
        self.popover.set_pointing_to(place)
        self.popover.popup()
        self.entry.grab_focus_without_selecting()
        self.entry.set_position(-1)
        self.small_bar.set_visible(False)

    def _text_typed(self, entry):
        if self.live is not None and self.live.kind == marks.TEXT:
            text = entry.get_text()
            self.live = replace(self.live, text=text, extent=render.text_extent(text, self.live.size))
            self.canvas.queue_draw()

    def _text_done(self, *_):
        live, self.live = self.live, None
        if live is not None and live.kind == marks.TEXT:
            if self.writing is None:
                if self.history.add(live):
                    self.drawn()
            elif live.counts:
                self.history.change(self.writing, live)
            else:
                self.history.remove(self.writing)
                self.select(None)
            self.after_change()
        self.canvas.grab_focus()

    def _new_button(self):
        """A new screenshot from here. Every window of ours goes away for it and comes back, this one with its marks."""
        menu, group = Gio.Menu(), Gio.SimpleActionGroup()
        for name, text in (("area", "Area"), ("monitor", "Monitor"), ("all", "Everything")):
            action = Gio.SimpleAction.new(name, None)
            self.ties(action, "activate", lambda _a, _p, what=name: self.new_shot(what))
            group.add_action(action)
            menu.append(text, f"new.{name}")
        self.new_button = Adw.SplitButton(child=Adw.ButtonContent(icon_name="screenshutter-area-symbolic", label="New"),
                                          dropdown_tooltip="A monitor, or everything", menu_model=menu, valign=Gtk.Align.CENTER)
        self.new_button.insert_action_group("new", group)
        self.new_button.update_property([Gtk.AccessibleProperty.LABEL], ["New screenshot"])
        self.ties(self.new_button, "clicked", lambda *_: self.new_shot("area"))
        self.shots_allowed(not self.app.recorder.busy)
        return self.new_button

    def shots_allowed(self, free):
        """Not while recording, as in the menu of the icon: the key then stops the recording."""
        if free != self.new_button.get_sensitive() or not self.new_button.get_tooltip_text():
            self.new_button.set_sensitive(free)
            self.new_button.set_tooltip_text("New screenshot (Ctrl+N)" if free else "No new screenshot while recording")

    def new_shot(self, what):
        if self.new_button.get_sensitive():
            self.app.from_editor(what)

    # ----- keys

    def _key(self, _controller, value, _code, state):
        control, shift = state & Gdk.ModifierType.CONTROL_MASK, state & Gdk.ModifierType.SHIFT_MASK
        letter = chr(Gdk.keyval_to_unicode(value) or 0).lower()
        if value in CONTROL:
            self._set_always(True)
            return False
        self.settle()
        if control:
            action = {"d": self.duplicate, "z": self.redo if shift else self.undo, "y": self.redo, "c": self.do_copy,
                      "s": self.do_save_as if shift else self.do_save, "w": self.close,
                      "n": lambda: self.new_shot("area")}.get(letter)
        elif state & Gdk.ModifierType.ALT_MASK:
            return False
        elif letter in marks.KEYS:
            action = lambda: self.set_tool(marks.KEYS[letter])
        elif value in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            action = self.delete
        elif value == Gdk.KEY_Escape:
            action = self.let_go
        elif value in NUDGES and self.chosen is not None:
            step = 10 if shift else 1
            action = lambda: self.nudge(NUDGES[value][0] * step, NUDGES[value][1] * step)
        else:
            action = {"+": lambda: self.step_zoom(1), "=": lambda: self.step_zoom(1), "-": lambda: self.step_zoom(-1),
                      "0": lambda: self.set_zoom(None), "1": lambda: self.set_zoom(1.0)}.get(letter)
        if action is None:
            return False
        action()
        return True

    def _tab(self, _controller, value, _code, state):
        """Through all marks. Ctrl+Tab goes on to the buttons, like Tab does when nothing is drawn yet."""
        if value not in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) or state & Gdk.ModifierType.CONTROL_MASK:
            return False
        self.settle()
        index = marks.step_through(len(self.history.now.marks), self.selected, bool(state & Gdk.ModifierType.SHIFT_MASK))
        if index is None or self.busy:
            return index is not None
        self.select(index)
        self.clicked, self.rests = None, 0.0
        self.fill_tools()
        self.refresh()
        return True

    @property
    def busy(self) -> bool:
        """Something is being drawn, pulled or written right now."""
        return self.live is not None or self.changing is not None

    def let_go(self):
        self.live = self.changing = None
        self.select(None)
        self.after_change()

    def nudge(self, dx, dy):
        if self.chosen is not None and not self.busy:
            self.history.change(self.selected, marks.moved(self.chosen, dx, dy), "nudge")
            self.later("step", REST, self.history.settle)
            self.after_change()

    def delete(self):
        if self.chosen is not None and not self.busy:
            self.history.remove(self.selected)
            self.select(None)
            self.after_change()

    def duplicate(self):
        if self.chosen is not None and not self.busy:
            self.history.add(marks.duplicate(self.chosen, self.history.now.marks, self.view, render.new_seed()))
            self.select(len(self.history.now.marks) - 1)
            self.rests = 0.0
            self.after_change()

    def reorder(self, front):
        if self.chosen is not None and not self.busy:
            self.select(self.history.order(self.selected, front))
            self.after_change()

    def edit(self):
        if self.chosen is not None and self.chosen.kind == marks.TEXT:
            self.live = self.changing = None
            self.write(self.chosen, self.selected)

    def undo(self):
        if not self.busy and self.history.undo():
            self.select(None)
            self.after_change()

    def redo(self):
        if not self.busy and self.history.redo():
            self.select(None)
            self.after_change()

    # ----- getting it out

    def picture(self, state):
        """The finished picture. Runs in the background."""
        if not state.marks and state.crop is None:
            return self.image
        # Made anew from the list of marks, not taken from what is shown: while something is pulled that is not in it,
        # and a hide mark must never be missing in what comes out.
        flat = render.image_from(render.flatten(self.base, state.marks))
        return flat.crop(state.crop) if state.crop else flat

    def job(self, work, done, failed="Not saved"):
        """`work(state)` in the background with what the picture is now, then `done(result, state)`. One after another, so
        saving twice in a row finds the file of the first time. The window stays open until all of them are done."""
        self.finish()
        self.jobs.append((work, done, failed, self.history.now))
        if len(self.jobs) == 1:
            self._work()

    def _work(self):
        work, done, failed, state = self.jobs[0]

        def finished(result, error):
            if error is None:
                done(result, state)
            else:
                self.leaving = False
                self.say(f"{failed}: {getattr(error, 'strerror', None) or error}", 0)
            del self.jobs[0]
            if self.jobs:
                self._work()
            elif self.leaving and not self.asking:
                self.close()
        self.app.in_background(lambda: work(state), finished)

    def say(self, text, seconds=3, button=None, call=None):
        """False when the window is closed: what was asked for took longer than somebody wanted to wait."""
        if self.ties.over:
            return False
        toast = Adw.Toast(title=GLib.markup_escape_text(text), timeout=seconds)
        if button:
            toast.set_button_label(button)
            self.ties(toast, "button-clicked", lambda *_: call())
        self.toasts.dismiss_all()
        self.toasts.add_toast(toast)
        return True

    def do_copy(self):
        self.copy_first = False  # this one is newer
        def copied(ok, state):
            if ok:
                self.history.keep(state)
            self.say("Copied" if ok else "It could not be copied", 2)
        self.job(lambda state: overlay.texture(self.picture(state).convert("RGBA")),
                 lambda texture, state: self.app.clipboard.put_texture(texture, lambda ok: copied(ok, state)), "Not copied")

    # Another program needs a file, so a picture that has none, or was changed since, is saved first, like with Save. A
    # hidden temporary file would be gone when somebody pastes it an hour later, and its path would lead nowhere.

    def _file(self, state) -> tuple[Path, bool]:
        """The file with exactly this in it, and whether it is new. OSError when it cannot be saved."""
        path = self.files.get(state)
        if path is not None and path.exists():
            return path, False
        return self.app.save_marked(self.picture(state), self.original), True

    def _hand_over(self, call, text):
        def written(result, state):
            path, new = result

            def copied(ok):
                told = text if ok else "It could not be copied"
                if new:
                    self.say(f"Saved as {path.name}. {told}", 6, "Show in folder", lambda: self.app.show_file(path))
                else:
                    self.say(told, 2)
            if new:
                self.saved(path, state)
            call(path, copied)
        self.job(self._file, written)

    def copy_file(self):
        self._hand_over(self.app.copy_file, "The file is copied")

    def copy_path(self):
        self._hand_over(lambda path, done: self.app.copy_text(str(path), done), "The path is copied")

    def copy_words(self):
        self.finish()
        state = self.history.now
        self.app.read_text(lambda: self.picture(state), lambda text: self.say(text, 5), self)

    def _file_to_drag(self):
        """At once: GTK does not wait."""
        if self.jobs:
            self.say("One moment, it is still being saved", 2)
            return None
        self.finish()
        try:
            path, new = self._file(self.history.now)
        except OSError as error:
            self.say(f"Not saved: {error.strerror or error}", 0)
            return None
        self.made = (path, self.history.now) if new else None
        return path

    def _dragged(self, taken):
        made, self.made = self.made, None
        if made is None:
            return
        if taken:
            self.saved(*made)
        else:  # let go over nothing: as if it had not been dragged
            made[0].unlink(missing_ok=True)

    def saved(self, path, state):
        self.files[state] = path
        self.history.keep(state)
        self.say(f"Saved as {path.name}", 6, "Show in folder", lambda: self.app.show_file(path))
        if self.original is not None and self.original != path and self.original.exists() \
                and any(mark.kind == marks.HIDE for mark in state.marks):
            self.offer_removal()

    def do_save(self):
        def written(result, state):
            path, new = result
            if new:
                self.saved(path, state)
            else:
                self.history.keep(state)
                self.say(f"Nothing has changed since it was saved as {path.name}", 6, "Show in folder", lambda: self.app.show_file(path))
        self.job(self._file, written)

    def do_save_as(self):
        self.finish()
        name = naming.marked_stem(self.original) if self.original else "Screenshot"
        dialog = Gtk.FileDialog(title="Save as", initial_name=name + ".png", modal=True)
        folder = self.app.folder()
        if folder.is_dir():
            dialog.set_initial_folder(Gio.File.new_for_path(str(folder)))
        kinds = Gio.ListStore.new(Gtk.FileFilter)
        for title, endings in (("PNG, exact", ("png",)), ("JPEG, small", ("jpg", "jpeg")), ("WebP, smallest", ("webp",))):
            kind = Gtk.FileFilter(name=title)
            for ending in endings:
                kind.add_suffix(ending)
            kinds.append(kind)
        dialog.set_filters(kinds)

        def chosen(_dialog, result):
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                self.leaving = False
                return  # closed without choosing
            if file is None or file.get_path() is None:  # a server that this computer has not connected as a folder
                self.leaving = False
                self.say("Not saved: that place is not a folder on this computer. Choose another one", 0)
                return
            path = Path(file.get_path())
            if path.suffix.lower() not in pixels.FORMATS:
                path = path.with_name(path.name + ".png")
                if path.exists():  # the file dialog asked about the name without an ending
                    path = next(p for p in naming.candidates(path.parent, path.stem) if not p.exists())
            self.job(lambda state: naming.replace_file(path, pixels.encode(self.picture(state), path.suffix)),
                     lambda _nothing, state: self.saved(path, state))
        dialog.save(self, None, chosen)

    def offer_removal(self):
        """What was hidden is still readable in the picture that was saved before marking up."""
        dialog = Adw.AlertDialog(heading="Remove the first picture too?",
                                 body=f"What you hid can still be seen in “{self.original.name}”, "
                                      "which was saved when you took the shot.")
        dialog.add_response("keep", "Keep it")
        dialog.add_response("trash", f"Move to {BIN}")
        dialog.set_response_appearance("trash", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("keep")
        self.ties(dialog, "response", self._removal_answer)
        self.asking = True
        dialog.present(self)

    def _removal_answer(self, _dialog, answer):
        self.asking = False
        if answer == "trash":
            try:
                Gio.File.new_for_path(str(self.original)).trash(None)
                self.say(f"The first picture is in the {BIN}")
            except GLib.Error as error:
                self.leaving = False
                self.say(f"Not moved: {error.message}", 0)
        if self.leaving:
            self.close()

    def _closing(self, *_):
        self.finish()
        if self.jobs:
            self.leaving = True  # as soon as it is on the disk
            return True
        if not self.history.unsaved:
            GLib.idle_add(self._let_go)
            return False
        dialog = Adw.AlertDialog(heading="Keep this picture?", body="It has not been copied or saved like this yet.")
        for name, label in (("discard", "Throw away"), ("back", "Go back"), ("save", "Save")):
            dialog.add_response(name, label)
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("back")
        self.ties(dialog, "response", self._closing_answer)
        dialog.present(self)
        return True

    def _let_go(self):
        self.ties.cut()
        for timer in self.timers.values():
            GLib.source_remove(timer)
        self.timers = {}
        self.popover.unparent()
        take_all_off(self.canvas)
        self.set_content(None)
        self.scroller.set_child(None)
        self.canvas.editor = None  # GTK keeps what was under the pointer last, and with it would come 60 MB of pictures
        return GLib.SOURCE_REMOVE

    def _closing_answer(self, _dialog, answer):
        if answer == "save":
            self.leaving = True
            self.do_save()
        elif answer == "discard":
            self.history.keep()
            self.close()


CONTROL = (Gdk.KEY_Control_L, Gdk.KEY_Control_R)
NUDGES = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}
