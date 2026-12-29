"""The frozen screen: one full-screen window per monitor, on which an area or a monitor is picked, or something is
measured. It shows the picture that was already taken, so nothing drawn here can end up in a shot."""
from __future__ import annotations

import math
import time

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango

from . import ruler
from .geometry import Layout, Monitor, Rect, Selection, aside, beside, grip
from .style import PURPLE, RED, rgba
from .system import WINDOWS
from .ties import Ties

AREA, MONITOR, TEXT, RULER = "area", "monitor", "text", "ruler"
SHOT, RECORD, READ = "shot", "record", "read"  # what is done with what was picked
DRAG_FROM = 4  # a hand is never quite still: less movement than this is a click
DIM, DIM_HERE, DIM_RULER = rgba("#0b0818", 0.42), rgba("#0b0818", 0.26), rgba("#0b0818", 0.16)
WHITE, PLATE, SOFT = rgba("#ffffff"), rgba("#17122b", 0.95), rgba("#cfc6ff")
LENS, LENS_PIXELS, LABEL = 154, 11, 34  # the magnifier: its size, how many picture pixels it shows across, and the colour below
CURSORS = {"n": "ns-resize", "s": "ns-resize", "w": "ew-resize", "e": "ew-resize", "nw": "nwse-resize",
           "se": "nwse-resize", "ne": "nesw-resize", "sw": "nesw-resize", "move": "move"}
FONT = "Ubuntu Sans, Adwaita Sans, Sans"


def texture(image) -> Gdk.Texture:
    return Gdk.MemoryTexture.new(image.width, image.height, Gdk.MemoryFormat.R8G8B8A8,
                                 GLib.Bytes.new(image.tobytes()), image.width * 4)


def bounds(x, y, width, height) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, width, height)


def point(x, y) -> Graphene.Point:
    return Graphene.Point().init(x, y)


class Pane(Gtk.Widget):
    """What is shown on one monitor."""

    def __init__(self, overlay: "Overlay", monitor: Monitor, picture: Gdk.Texture):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.overlay, self.monitor, self.picture = overlay, monitor, picture
        self.set_cursor_from_name("crosshair")

    # ----- building blocks

    def text(self, text, points, bold):
        layout = self.create_pango_layout(text)
        font = Pango.FontDescription()
        font.set_family(FONT)
        font.set_size(int(points * Pango.SCALE))
        font.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.MEDIUM)
        layout.set_font_description(font)
        return layout

    def plate(self, snapshot, box, radius):
        shape = Gsk.RoundedRect()
        shape.init_from_rect(box, radius)
        snapshot.append_outset_shadow(shape, rgba("#000000", 0.35), 0, 3, 0, 14)
        snapshot.push_rounded_clip(shape)
        snapshot.append_color(PLATE, box)
        snapshot.pop()

    def pill(self, snapshot, lines, place):
        """Text on a dark rounded plate. `lines`: (text, points, bold, colour) from top to bottom. `place(width, height)`
        says where."""
        layouts = [(layout, *layout.get_pixel_size(), colour) for layout, colour in
                   ((self.text(text, points, bold), colour) for text, points, bold, colour in lines)]
        across, down, gap = 18, 10, 4
        width = max(item[1] for item in layouts) + 2 * across
        height = sum(item[2] for item in layouts) + gap * (len(layouts) - 1) + 2 * down
        x, y = place(width, height)
        x = round(min(max(8, x), max(8, self.get_width() - width - 8)))
        y = round(min(max(8, y), max(8, self.get_height() - height - 8)))
        self.plate(snapshot, bounds(x, y, width, height), min(16, height / 2))
        top = y + down
        for layout, text_width, text_height, colour in layouts:
            snapshot.save()
            snapshot.translate(point(round(x + (width - text_width) / 2), top))
            snapshot.append_layout(layout, colour)
            snapshot.restore()
            top += text_height + gap

    def here(self, x, y) -> tuple[float, float]:
        """A place on the desktop, in units of this window."""
        return (x - self.monitor.rect.x) / self.monitor.view, (y - self.monitor.rect.y) / self.monitor.view

    def inside(self, box: Rect) -> Rect:
        """A box on the desktop, in units of this window."""
        (x, y), (x2, y2) = self.here(box.x, box.y), self.here(box.right, box.bottom)
        return Rect(x, y, x2 - x, y2 - y)

    def frame(self, snapshot, box: Rect, thick, colour):
        outline = Gsk.RoundedRect()
        outline.init_from_rect(bounds(box.x, box.y, box.width, box.height), 0)
        snapshot.append_border(outline, [thick] * 4, [colour] * 4)

    def dashes(self, snapshot, box: Rect):
        """Where the area from last time is."""
        context = snapshot.append_cairo(bounds(0, 0, self.get_width(), self.get_height()))
        context.rectangle(box.x - 1, box.y - 1, box.width + 2, box.height + 2)
        context.set_line_width(2)
        context.set_source_rgb(1, 1, 1)
        context.stroke_preserve()
        context.set_dash([8, 6])
        context.set_source_rgb(0.36, 0.25, 0.85)
        context.stroke()
        del context

    def handles(self, snapshot, box: Rect):
        for x in (box.x, box.x + box.width / 2, box.right):
            for y in (box.y, box.y + box.height / 2, box.bottom):
                if (x, y) != (box.x + box.width / 2, box.y + box.height / 2):
                    for reach, colour in ((6, WHITE), (4, rgba(RED if self.overlay.recording else PURPLE))):
                        dot = Gsk.RoundedRect()
                        dot.init_from_rect(bounds(x - reach, y - reach, 2 * reach, 2 * reach), reach)
                        snapshot.push_rounded_clip(dot)
                        snapshot.append_color(colour, dot.bounds)
                        snapshot.pop()

    # ----- the whole of it

    def do_snapshot(self, snapshot):
        if self.picture is None:
            return
        width, height = self.get_width(), self.get_height()
        snapshot.append_scaled_texture(self.picture, Gsk.ScalingFilter.NEAREST, bounds(0, 0, width, height))
        overlay = self.overlay
        if overlay.mode == RULER:
            snapshot.append_color(DIM_RULER, bounds(0, 0, width, height))
            self.measuring(snapshot)
        elif overlay.selection is None:
            self.waiting(snapshot, width, height)
        else:
            self.selecting(snapshot, width, height)

    def waiting(self, snapshot, width, height):
        overlay, here = self.overlay, self.overlay.pointer_on == self.monitor
        snapshot.append_color(DIM_HERE if here else DIM, bounds(0, 0, width, height))
        colour = RED if overlay.recording else PURPLE
        if here:
            self.frame(snapshot, Rect(0, 0, width, height), 6 if overlay.mode == MONITOR else 4, rgba(colour))
        if overlay.preview is not None and overlay.preview.rect.intersect(self.monitor.rect):
            box = overlay.preview.rect
            self.dashes(snapshot, self.inside(box))
        verb = "record" if overlay.recording else "read" if overlay.mode == TEXT else "take"
        number, several = overlay.layout.number(self.monitor), len(overlay.included) > 1
        this = f"monitor {number}" if several else "the whole screen"
        if overlay.mode == MONITOR:
            first, second = f"Click to {verb} {this}", self.monitor.name
        else:
            first = "Drag the area to record" if overlay.recording else "Drag over the text to copy" \
                if overlay.mode == TEXT else "Drag to pick an area"
            second = f"or click to {verb} {this}"
        self.pill(snapshot, [(first, 17, True, WHITE), (second, 12, False, SOFT)], lambda wide, _tall: ((width - wide) / 2, 52))

    def selecting(self, snapshot, width, height):
        overlay, area, selection = self.overlay, self.monitor.rect, self.overlay.selection
        chosen = selection.rect.intersect(area)
        if chosen is None or self.monitor not in selection.monitors:
            snapshot.append_color(DIM, bounds(0, 0, width, height))
            return
        left, top = self.here(chosen.x, chosen.y)
        right, bottom = self.here(chosen.right, chosen.bottom)
        for box in ((0, 0, width, top), (0, bottom, width, height - bottom), (0, top, left, bottom - top),
                    (right, top, width - right, bottom - top)):
            if box[2] > 0 and box[3] > 0:
                snapshot.append_color(DIM, bounds(*box))
        # The frame goes around the whole selection, so at the edge to the next monitor there is no line.
        whole = selection.rect
        (x, y), (x2, y2) = self.here(whole.x, whole.y), self.here(whole.right, whole.bottom)
        self.frame(snapshot, Rect(x - 2, y - 2, x2 - x + 4, y2 - y + 4), 2,
                   rgba(RED if overlay.recording else PURPLE))
        if overlay.adjusting:
            self.handles(snapshot, self.inside(whole))
        if overlay.pointer_on == self.monitor:
            text = "{} × {}".format(*selection.size)
            if len(selection.monitors) > 1:
                text += f"   ·   {len(selection.monitors)} monitors"
            hint = "Arrows move it, with Shift they resize it" if overlay.adjusting else \
                "Let go to adjust it" if overlay.control else "Hold Ctrl to adjust it"
            self.pill(snapshot, [(text, 13, True, WHITE), (hint, 10, False, SOFT)],
                      lambda *size: beside((left, top, right, bottom), size, (width, height)))

    # ----- the ruler

    def measuring(self, snapshot):
        overlay = self.overlay
        here = overlay.pointer_on == self.monitor and overlay.pointer is not None
        if overlay.line is None:
            self.pill(snapshot, [("Drag to measure", 17, True, WHITE),
                                 ("Hold Shift for straight and 45° lines", 12, False, SOFT)],
                      lambda wide, _tall: ((self.get_width() - wide) / 2, 52))
        else:
            scale = overlay.line_scale
            ends = [self.here(ruler.round_half_up(x * scale) / scale, ruler.round_half_up(y * scale) / scale)
                    for x, y in overlay.line]
            context = snapshot.append_cairo(bounds(0, 0, self.get_width(), self.get_height()))
            draw_ruler(context, *ends, 2)
            del context
            if overlay.pointer_on == self.monitor or overlay.pointer is None:
                found = overlay.measured
                lines = [(found.text, 15, True, WHITE), (found.details, 12, False, SOFT)]
                middle = (ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2
                room = self.get_width(), self.get_height()
                lens = Rect(*self.lens_place(), LENS + 8, LENS + LABEL + 8) if here else None
                if 0 <= middle[0] < room[0] and 0 <= middle[1] < room[1]:
                    self.pill(snapshot, lines, lambda *size: aside(*ends, size, room, lens))
                else:  # its middle is on another monitor
                    self.pill(snapshot, lines, lambda wide, _tall: (ends[1][0] - wide / 2, ends[1][1] - 90))
        if here:
            self.lens(snapshot)

    def lens_place(self):
        """The corner of its plate."""
        x, y = self.here(*self.overlay.aim)
        gap = 26
        left = x + gap if x + gap + LENS < self.get_width() - 8 else x - gap - LENS
        top = y + gap if y + gap + LENS + LABEL < self.get_height() - 8 else y - gap - LENS - LABEL
        return round(left) - 4, round(top) - 4

    def lens(self, snapshot):
        """The pixels around the pointer, 14 times as large, and the colour of the one in the middle."""
        x, y = self.here(*self.overlay.aim)
        left, top = (value + 4 for value in self.lens_place())
        self.plate(snapshot, bounds(left - 4, top - 4, LENS + 8, LENS + LABEL + 8), 14)
        shape = Gsk.RoundedRect()
        shape.init_from_rect(bounds(left, top, LENS, LENS), 10)
        snapshot.push_rounded_clip(shape)
        dense, one = self.monitor.dense, LENS / LENS_PIXELS
        centre = math.floor(x * dense), math.floor(y * dense)
        snapshot.append_scaled_texture(self.picture, Gsk.ScalingFilter.NEAREST, bounds(
            left + LENS / 2 - (centre[0] + 0.5) * one, top + LENS / 2 - (centre[1] + 0.5) * one,
            self.picture.get_width() * one, self.picture.get_height() * one))
        snapshot.append_color(rgba("#ffffff", 0.18), bounds(left, top + (LENS - one) / 2, (LENS - one) / 2, one))
        snapshot.append_color(rgba("#ffffff", 0.18), bounds(left + (LENS + one) / 2, top + (LENS - one) / 2, (LENS - one) / 2, one))
        snapshot.append_color(rgba("#ffffff", 0.18), bounds(left + (LENS - one) / 2, top, one, (LENS - one) / 2))
        snapshot.append_color(rgba("#ffffff", 0.18), bounds(left + (LENS - one) / 2, top + (LENS + one) / 2, one, (LENS - one) / 2))
        snapshot.pop()
        half = (LENS - one) / 2
        self.frame(snapshot, Rect(left + half - 1, top + half - 1, one + 2, one + 2), 1, rgba("#17122b"))
        self.frame(snapshot, Rect(left + half - 2, top + half - 2, one + 4, one + 4), 1, WHITE)
        colour = self.overlay.colour()
        layout = self.text(colour, 12, True)
        text_width, text_height = layout.get_pixel_size()
        start = left + (LENS - text_width - 24) / 2
        swatch = Gsk.RoundedRect()
        swatch.init_from_rect(bounds(start, top + LENS + 10, 16, 16), 8)
        snapshot.push_rounded_clip(swatch)
        snapshot.append_color(rgba(colour), bounds(start, top + LENS + 10, 16, 16))
        snapshot.pop()
        snapshot.append_border(swatch, [1] * 4, [rgba("#ffffff", 0.6)] * 4)
        snapshot.save()
        snapshot.translate(point(round(start + 24), round(top + LENS + 18 - text_height / 2)))
        snapshot.append_layout(layout, WHITE)
        snapshot.restore()


def draw_ruler(context, start, end, width, colour=(1, 1, 1), edge=(0.23, 0.12, 0.65)):
    """A line with a crossbar at both ends."""
    length = math.dist(start, end)
    if not length:
        return
    along = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    bar = 4 + width * 2.5
    context.set_line_cap(1)
    for thick, paint in ((width + 3, edge), (width, colour)):
        context.set_source_rgb(*paint)
        context.set_line_width(thick)
        context.move_to(*start)
        context.line_to(*end)
        for x, y in (start, end):
            context.move_to(x - along[1] * bar, y + along[0] * bar)
            context.line_to(x + along[1] * bar, y - along[0] * bar)
        context.stroke()


class Bar(Gtk.Box):
    """The small bar with the choices. There is one on every monitor; the one where the pointer is can be seen."""

    def __init__(self, overlay: "Overlay"):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=44, spacing=4, visible=False)
        self.add_css_class("ss-bar")
        self.overlay, self.ties, self.filling = overlay, overlay.ties, False
        self.modes = {}
        self.choices, self.adjust = Gtk.Box(spacing=4), Gtk.Box(spacing=4, visible=False)
        self.append(self.choices)
        self.append(self.adjust)
        first = None
        for mode, icon, text, tip in ((AREA, "area", "Area", "Pick an area (or click for a whole monitor)"),
                                      (MONITOR, "monitor", "Monitor", "Click a monitor to take all of it (M). Keys: "
                                       + ", ".join(str(overlay.layout.number(m)) for m in overlay.included)),
                                      (None, "all", "Everything", "All monitors (A)"),
                                      (TEXT, "read", "Copy text", "Copy the text in an area, or read a QR code (T)"),
                                      (RULER, "ruler", "Ruler", "Measure something (U)")):
            if mode is None:
                button = self._button(Gtk.Button(), icon, text, tip)
                self.ties(button, "clicked", lambda *_: overlay.take_all())
                self.everything = button
            else:
                button = self._button(Gtk.ToggleButton(group=first), icon, text, tip)
                self.ties(button, "toggled", self._mode, mode)
                first = first or button
                self.modes[mode] = button
            self.choices.append(button)
        self.again = self._button(Gtk.Button(), "again", "Same area", "The same area as last time (Enter)")
        self.ties(self.again, "clicked", lambda *_: overlay.take_again())
        over = Gtk.EventControllerMotion()
        self.ties(over, "enter", lambda *_: overlay.show_again(True))
        self.ties(over, "leave", lambda *_: overlay.show_again(False))
        self.again.add_controller(over)
        self.choices.append(self.again)
        self.choices.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.record = self._button(Gtk.ToggleButton(), "record", "Record", "Make a video of what you pick (R)")
        self.record.add_css_class("record")
        self.ties(self.record, "toggled", self._record)
        self.choices.append(self.record)
        self.sound = Gtk.Box(spacing=4)
        self.computer = self._button(Gtk.ToggleButton(), "speaker", "Sound", "Record the sound the computer plays")
        self.microphone = self._button(Gtk.ToggleButton(), "microphone", "Mic", "Record the microphone")
        for button, name in ((self.computer, "record_computer"), (self.microphone, "record_microphone")):
            self.ties(button, "toggled", self._sound, name)
            self.sound.append(button)
        self.choices.append(self.sound)
        self.take = self._button(Gtk.Button(), "check", "Take it", "Done (Enter, or a double click on it)")
        self.take.add_css_class("take")
        self.ties(self.take, "clicked", lambda *_: overlay.take_adjusted())
        self.adjust.append(self.take)
        self.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        close = self._button(Gtk.Button(), "close", "Cancel", "Put the screen back (Esc)")
        self.ties(close, "clicked", lambda *_: overlay.back())
        self.append(close)
        self.fill()

    @staticmethod
    def _button(button, icon, text, tip):
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content.append(Gtk.Image(icon_name=f"screenshutter-{icon}-symbolic", pixel_size=20))
        content.append(Gtk.Label(label=text))
        button.set_child(content)
        button.set_tooltip_text(tip)
        button.set_focusable(False)
        button.set_cursor_from_name("default")
        return button

    def _mode(self, button, mode):
        if button.get_active() and not self.filling:
            self.overlay.set_mode(mode)

    def _record(self, button):
        if not self.filling:
            self.overlay.set_recording(button.get_active())

    def _sound(self, button, name):
        if not self.filling:
            setattr(self.overlay.settings, name, button.get_active())
            self.overlay.settings_changed()
            self.overlay.refresh_bars()

    def fill(self):
        self.filling = True
        self.modes[self.overlay.mode].set_active(True)
        self.record.set_active(self.overlay.recording)
        self.record.set_sensitive(self.overlay.can_record)
        self.sound.set_visible(self.overlay.recording)
        self.computer.set_active(self.overlay.settings.record_computer)
        self.microphone.set_active(self.overlay.settings.record_microphone)
        self.everything.set_visible(len(self.overlay.included) > 1)
        self.modes[MONITOR].set_visible(len(self.overlay.included) > 1)
        for mode in (TEXT, RULER):  # nothing to record there, and the choices of a recording need the room
            self.modes[mode].set_visible(not self.overlay.recording)
        self.again.set_visible(self.overlay.remembered is not None and self.overlay.mode != RULER)
        self.choices.set_visible(not self.overlay.adjusting)
        self.adjust.set_visible(self.overlay.adjusting)
        self.take.get_child().get_last_child().set_label({RECORD: "Record it", READ: "Copy text"}.get(
            self.overlay.purpose, "Take it"))
        self.filling = False


class Overlay:
    """`picked(selection, purpose, by_hand)` (`by_hand`: an area, not a whole monitor) is called with the windows still open, so the shot can be put on the clipboard:
    only a program that has the focus may do that. `cancelled()` is called when nothing was picked, and `painted()`
    once all monitors show the frozen picture."""

    def __init__(self, application, layout: Layout, settings, picture, textures: dict, monitors, *, mode=AREA,
                 recording=False, can_record=True, remembered=None, picked, cancelled, painted, settings_changed):
        self.layout, self.settings, self.picture, self.ties = layout, settings, picture, Ties()
        self.included = settings.included(layout)
        self.picked, self.cancelled, self.painted = picked, cancelled, painted
        self.settings_changed = settings_changed
        self.mode, self.recording, self.can_record = mode, recording and can_record, can_record
        self.remembered: Selection | None = remembered  # the area from last time
        self.preview: Selection | None = None  # shown while the pointer is on its button
        self.selection: Selection | None = None
        self.adjusting = self.control = False  # the box stays open; Ctrl is held
        self.held, self.before = "", None  # what is being pulled ("move", "se" ...), and the selection before that
        self.pointer_on: Monitor | None = None
        self.pointer: tuple | None = None  # on the desktop
        self.line: tuple | None = None
        self.start: tuple | None = None
        self.windows: list[Gtk.Window] = []
        self.panes: list[Pane] = []
        self.bars: dict = {}
        self.done = self.was_active = False
        self.unpainted = len(self.included)
        self.focus_check, self.opened = 0, time.monotonic()
        for monitor in self.included:
            window = Gtk.Window(application=application, title="ScreenShutter", decorated=False)
            window.add_css_class("ss-overlay")
            window.set_default_size(int(monitor.rect.width), int(monitor.rect.height))
            pane = Pane(self, monitor, textures[monitor])
            bar = Bar(self)
            stack = Gtk.Overlay(child=pane)
            stack.add_overlay(bar)
            window.set_child(stack)
            self.panes.append(pane)
            self.bars[monitor] = bar
            self._listen(window, pane, bar)
            if WINDOWS:
                from .windows.windows import cover
                cover(window, monitors, monitor)
            elif (target := monitors.gdk(monitor)) is not None:
                window.fullscreen_on_monitor(target)
            self.windows.append(window)
        self.show_bar(settings.default(layout))
        for window in self.windows:
            window.present()
        if WINDOWS:
            from .windows.windows import to_front
            to_front(self.windows[self.included.index(monitors.under_pointer() or settings.default(layout))
                                  if monitors.under_pointer() in self.included else 0])

    def _listen(self, window, pane, bar):
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self.ties(keys, "key-pressed", self._key)
        self.ties(keys, "key-released", lambda _c, value, *_: value in CONTROL and self._set_control(False))
        window.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        self.ties(motion, "enter", self._moved, pane)
        self.ties(motion, "motion", self._moved, pane)
        pane.add_controller(motion)
        press = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        self.ties(press, "pressed", lambda *_: self.cancel())
        window.add_controller(press)
        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        self.ties(drag, "drag-begin", self._drag_begin, pane)
        self.ties(drag, "drag-update", self._drag_update, pane)
        self.ties(drag, "drag-end", self._drag_end, pane)
        pane.add_controller(drag)
        twice = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        self.ties(twice, "pressed", self._twice, pane)
        pane.add_controller(twice)
        self.ties(window, "notify::is-active", lambda *_: self._focus_changed())
        self.ties(window, "close-request", lambda *_: self.cancel() or True)

        handler = [0]

        def first_frame(clock):
            clock.disconnect(handler[0])
            self.unpainted -= 1
            if self.unpainted == 0 and self.painted:
                self.painted()

        def mapped(widget):
            clock = widget.get_frame_clock()
            handler[0] = clock.connect("after-paint", first_frame)
        self.ties(pane, "map", mapped)

    # ----- what is shown

    def redraw(self):
        for pane in self.panes:
            pane.queue_draw()

    def refresh_bars(self):
        for bar in self.bars.values():
            bar.fill()

    def show_bar(self, monitor):
        """Only on the monitor in use, and not while dragging: it would be in the way."""
        for key, bar in self.bars.items():
            bar.set_visible(key == monitor and self.start is None)
            if self.adjusting and self.selection is not None:  # not on the lower edge of the box, when there is room above
                area, box = key.rect, self.selection.rect
                low = box.bottom > area.bottom - 150 and box.y > area.y + 200
                bar.set_valign(Gtk.Align.START if low else Gtk.Align.END)
                bar.set_margin_top(44)
            else:
                bar.set_valign(Gtk.Align.END)

    @property
    def purpose(self) -> str:
        return READ if self.mode == TEXT else RECORD if self.recording else SHOT

    def set_mode(self, mode):
        self.mode, self.selection, self.line, self.adjusting = mode, None, None, False
        if mode in (TEXT, RULER):
            self.recording = False
        self.refresh_bars()
        self.redraw()

    def set_recording(self, on):
        self.recording = on and self.can_record
        if self.recording and self.mode in (TEXT, RULER):
            self.mode = AREA
        self.refresh_bars()
        self.redraw()

    # ----- the area from last time, and a box that stays open

    def show_again(self, on):
        self.preview = self.remembered if on else None
        self.redraw()

    def take_again(self):
        if self.remembered is not None:
            self._pick(self.remembered, True)

    def _set_control(self, on):
        if on != self.control:
            self.control = on
            self.redraw()

    def take_adjusted(self):
        if self.adjusting and self.selection is not None:
            self._pick(self.selection, True)

    def back(self):
        """Esc and Cancel: first the box, then the screen."""
        if self.adjusting:
            self.adjusting, self.selection = False, None
            for pane in self.panes:
                pane.set_cursor_from_name("crosshair")
            self.refresh_bars()
            self.show_bar(self.pointer_on)
            self.redraw()
        else:
            self.cancel()

    def _twice(self, _gesture, presses, x, y, pane):
        if presses == 2 and self.adjusting and self.selection is not None \
                and self.selection.rect.contains(*self._desktop(pane, x, y)):
            self.take_adjusted()

    def _change(self, selection):
        self.selection = selection
        self.redraw()

    # ----- the ruler

    @property
    def aim(self):
        """Where the measuring end is; with Shift that is not under the pointer."""
        return self.line[1] if self.line and self.start is not None else self.pointer

    @property
    def line_scale(self) -> float:
        ends = [self.layout.at(*end) for end in self.line]
        return max((m.scale for m in ends if m is not None), default=1.0)

    @property
    def measured(self) -> ruler.Measure:
        return ruler.measure(*self.line, self.line_scale)

    def colour(self) -> str:
        x, y = self.aim
        monitor = self.layout.at(x, y)
        if monitor is None:
            return "#000000"
        left, top, right, bottom = self.layout.source(monitor, self.picture.size)
        scale = (right - left) / monitor.rect.width
        place = (min(right - 1, left + int((x - monitor.rect.x) * scale)),
                 min(bottom - 1, top + int((y - monitor.rect.y) * scale)))
        return "#{:02X}{:02X}{:02X}".format(*self.picture.getpixel(place)[:3])

    # ----- pointer. While the button is held, positions keep coming to the window where it was pressed, also when
    # the pointer is on another monitor, so adding that window's position gives the place on the desktop.

    @staticmethod
    def _desktop(pane, x, y):
        return pane.monitor.rect.x + x * pane.monitor.view, pane.monitor.rect.y + y * pane.monitor.view

    def _on(self, monitor):
        if monitor is not None and monitor != self.pointer_on:
            self.pointer_on = monitor
            self.show_bar(monitor)
            return True
        return False

    def _moved(self, _controller, x, y, pane):
        self.pointer = self._desktop(pane, x, y)
        if self.adjusting and self.start is None and self.selection is not None:
            pane.set_cursor_from_name(CURSORS.get(grip(self.selection.rect, *self.pointer), "crosshair"))
        if self._on(pane.monitor if self.start is None else self.layout.at(*self.pointer)) or self.mode == RULER:
            self.redraw()

    def _drag_begin(self, _gesture, x, y, pane):
        self.start = self._desktop(pane, x, y)
        self._on(pane.monitor)
        self.show_bar(None)
        if self.mode == RULER:
            self.line = None
        if self.adjusting:
            self.before = self.selection
            self.held = grip(self.selection.rect, *self.start) if self.selection is not None else ""

    def _drag_update(self, gesture, dx, dy, pane):
        if self.done or self.start is None:
            return
        if (self.selection is None or self.selection is self.before) and self.line is None and math.hypot(dx, dy) < DRAG_FROM:
            return
        end = self.start[0] + dx * pane.monitor.view, self.start[1] + dy * pane.monitor.view
        self.pointer = end
        self._on(self.layout.at(*end))
        if self.mode == RULER:
            shift = gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK
            self.line = self.start, ruler.lock(self.start, end) if shift else end
        elif self.adjusting and self.held:
            pixels = dx * self.before.scale, dy * self.before.scale
            self.selection = self.layout.moved(self.before, round(pixels[0]), round(pixels[1]), self.included) \
                if self.held == "move" else self.layout.pulled(self.before, self.held, *pixels, self.included)
        elif self.mode in (AREA, TEXT):
            self.control = bool(gesture.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK)
            self.selection = self.layout.select(self.start, end, self.included)
        self.redraw()

    def _drag_end(self, gesture, dx, dy, pane):
        if self.done or self.start is None:
            return
        self._drag_update(gesture, dx, dy, pane)
        self.start = None
        if self.mode == RULER:
            self.show_bar(self.pointer_on)
            self.redraw()
        elif self.adjusting or self.selection is not None and self.control:
            self.adjusting, self.held, self.before = True, "", None
            self.refresh_bars()
            self.show_bar(self.pointer_on)
            self.redraw()
        elif self.selection is not None:
            self._pick(self.selection, True)
        else:
            self._pick(self.layout.whole([self.pointer_on or pane.monitor if self.mode == MONITOR else pane.monitor]))

    # ----- keyboard and focus

    def _key(self, _controller, value, _code, state):
        character = chr(Gdk.keyval_to_unicode(value) or 0).lower()
        if value in CONTROL:
            self._set_control(True)
            return False
        if self.adjusting:
            if value == Gdk.KEY_Escape:
                self.back()
            elif value in ENTER:
                self.take_adjusted()
            elif value in ARROWS and self.selection is not None and self.start is None:
                if state & Gdk.ModifierType.SHIFT_MASK:
                    self._change(self.layout.pulled(self.selection, "se", *ARROWS[value], self.included))
                else:
                    self._change(self.layout.moved(self.selection, *ARROWS[value], self.included))
            else:
                return False
            return True
        if value == Gdk.KEY_Escape:
            if self.mode == RULER and self.line is not None:
                self.line = None  # first the line, then the screen
                self.redraw()
            else:
                self.cancel()
        elif self.mode == RULER and character == "c" and self.pointer is not None:
            self.windows[0].get_clipboard().set(self.colour())
        elif self.mode == RULER and self.line is not None and value in ARROWS:
            step = ARROWS[value]
            dense = 1 / self.line_scale
            end = self.line[1]
            self.line = self.line[0], (end[0] + step[0] * dense, end[1] + step[1] * dense)
            self.redraw()
        elif character == "m" and len(self.included) > 1:
            self.set_mode(AREA if self.mode == MONITOR else MONITOR)
        elif character == "u":
            self.set_recording(False)
            self.set_mode(AREA if self.mode == RULER else RULER)
        elif character == "t":
            self.set_mode(AREA if self.mode == TEXT else TEXT)
        elif value in ENTER and self.mode != RULER and self.start is None:
            self.take_again()
        elif character == "r":
            self.set_recording(not self.recording)
        elif character == "a":
            self.take_all()
        elif character.isdecimal() and self.layout.by_number(int(character)) in self.included:
            self._pick(self.layout.whole([self.layout.by_number(int(character))]))
        else:
            return False
        return True

    def take_all(self):
        self._pick(self.layout.whole(self.included))

    def _focus_changed(self):
        """Switching to another window (Alt+Tab, or a click on a monitor that is left out) puts the screen back."""
        if any(window.is_active() for window in self.windows):
            self.was_active = True
        elif self.was_active and not self.focus_check and not self.done:
            self.focus_check = GLib.timeout_add(400, self._still_away)

    def _still_away(self):
        self.focus_check = 0
        if not self.done and self.start is None and not self.is_active():
            if time.monotonic() - self.opened < 1.5:  # a very quick click went to the window below, before GNOME had
                self.was_active = False  # finished putting this one in front of it
                self.windows[0].present()
            else:
                self.cancel()
        return GLib.SOURCE_REMOVE

    def is_active(self) -> bool:
        return any(window.is_active() for window in self.windows)

    # ----- the end

    def _pick(self, selection: Selection, by_hand=False):
        if not self.done:
            self.done = True
            self.picked(selection, self.purpose, by_hand)
            self.close()

    def cancel(self):
        if not self.done:
            self.done = True
            cancelled = self.cancelled
            self.close()
            cancelled()

    def close(self):
        self.done = True
        if self.focus_check:
            GLib.source_remove(self.focus_check)
            self.focus_check = 0
        for window in self.windows:
            window.destroy()
        GLib.idle_add(lambda: (self.ties.cut(), GLib.SOURCE_REMOVE)[1])  # one of them may be what called this
        for pane in self.panes:
            pane.picture = None
        self.windows, self.panes, self.bars, self.picture = [], [], {}, None
        self.picked = self.cancelled = self.painted = None


ARROWS = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}
CONTROL, ENTER = (Gdk.KEY_Control_L, Gdk.KEY_Control_R), (Gdk.KEY_Return, Gdk.KEY_KP_Enter)


class PointerFinder:
    """Says which monitor the pointer is on. Wayland does not tell programs where the pointer is, but it does tell a
    window that the pointer is over it: so for a moment every monitor gets a window that shows what was there anyway.
    (Not a see-through one: GNOME paints black behind those.) `pictures`: monitor -> what was on it."""

    def __init__(self, application, layout: Layout, monitors, pictures: dict, found):
        self.found, self.windows, self.inside, self.ties = found, [], None, Ties()
        for monitor in layout.monitors:
            window = Gtk.Window(application=application, title="ScreenShutter", decorated=False)
            window.set_default_size(int(monitor.rect.width), int(monitor.rect.height))
            area = Gtk.Picture(paintable=texture(pictures[monitor].convert("RGBA")), content_fit=Gtk.ContentFit.FILL,
                               can_shrink=True, hexpand=True, vexpand=True)
            motion = Gtk.EventControllerMotion()
            target = monitors.gdk(monitor)
            here = window, monitor, target
            self.ties(motion, "enter", lambda *_args, place=here: setattr(self, "inside", place))
            self.ties(motion, "motion", lambda *_args, place=here: setattr(self, "inside", place))
            area.add_controller(motion)
            window.set_child(area)
            if target is not None:
                window.fullscreen_on_monitor(target)
            self.windows.append(window)
        for window in self.windows:
            window.present()
        self.left = 100
        GLib.timeout_add(15, self._look)

    def _look(self):
        """A window can be under the pointer for an instant before it has reached its own monitor, so what it says
        counts only once it is there."""
        self.left -= 1
        if self.inside is not None:
            window, monitor, target = self.inside
            surface = window.get_surface()
            if window.is_fullscreen() and surface is not None \
                    and window.get_display().get_monitor_at_surface(surface) == target:
                return self._finish(monitor)
        return self._finish(None) if self.left <= 0 else GLib.SOURCE_CONTINUE

    def _finish(self, monitor):
        for window in self.windows:
            window.destroy()
        self.ties.cut()
        self.windows, self.inside = [], None
        self.found(monitor)
        return GLib.SOURCE_REMOVE
