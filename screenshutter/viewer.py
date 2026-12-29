"""The dialog over the main window that shows one of the recent pictures or recordings, large."""
from __future__ import annotations

import threading

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk

from . import handover, overlay, pixels
from .app import trace
from .geometry import shown
from .recents import Browse
from .recording import time_text
from .style import rgba
from .system import BIN, trash
from .ties import Ties

PATIENCE = 200  # milliseconds until something turns that says "loading"; most pictures are there before


class Shown(Gtk.Widget):
    """A picture or a video, as large as it fits, but never larger than it is: one of its pixels is at most one of the
    screen, so nothing gets blurred."""

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, focusable=True, overflow=Gtk.Overflow.HIDDEN)
        self.paintable, self.signals, self.edge = None, (), False

    def put(self, paintable, edge=True):
        """`edge`: a thin shadow around it. Not for a picture with empty corners."""
        self.edge = edge
        for signal in self.signals:
            self.paintable.disconnect(signal)
        self.paintable, self.signals = paintable, ()
        if paintable is not None:
            self.signals = [paintable.connect(name, lambda *_: self.queue_draw())
                            for name in ("invalidate-contents", "invalidate-size")]
        self.queue_draw()

    def place(self):
        """(left, top, width, height) of the picture in here, or None."""
        size = (self.paintable.get_intrinsic_width(), self.paintable.get_intrinsic_height()) if self.paintable else (0, 0)
        room = self.get_width(), self.get_height()
        if min(*size, *room) <= 0:
            return None
        surface = self.get_native().get_surface()
        return shown(size, room, surface.get_scale() if surface else 1.0)

    def do_snapshot(self, snapshot):
        place = self.place()
        if place is None:
            return
        left, top, width, height = place
        area = Graphene.Rect().init(*place)
        if self.edge:
            shape = Gsk.RoundedRect()
            shape.init_from_rect(area, 0)
            snapshot.append_outset_shadow(shape, rgba("#000000", 0.30), 0, 1, 0, 6)
        if isinstance(self.paintable, Gdk.Texture):
            whole = width * self.get_native().get_surface().get_scale() >= self.paintable.get_width() - 0.5
            snapshot.append_scaled_texture(self.paintable, Gsk.ScalingFilter.NEAREST if whole
                                           else Gsk.ScalingFilter.TRILINEAR, area)
        else:
            snapshot.save()
            snapshot.translate(Graphene.Point().init(left, top))
            self.paintable.snapshot(snapshot, width, height)
            snapshot.restore()


class Viewer(Adw.Dialog):
    def __init__(self, window, items, item):
        # Larger than most windows: the dialog takes what there is.
        super().__init__(content_width=1500, content_height=1100, width_request=360, height_request=300)
        self.window, self.app, self.ties = window, window.app, Ties()
        self.browse = Browse(items, item)
        self.image = self.player = self.undo = None
        self.open, self.settled = True, False
        self.turn = self.ticker = self.waiting = 0
        self.filling = False
        self.build()
        self.ties(self, "closed", self._closed)
        self.show_item()

    # ----- building

    def build(self):
        def button(text, call, *classes):
            made = Gtk.Button(label=text)
            for name in classes:
                made.add_css_class(name)
            self.ties(made, "clicked", lambda *_: call())
            return made

        def round_button(icon, tip, call, *classes, size=20):
            made = Gtk.Button(child=Gtk.Image(icon_name=f"screenshutter-{icon}-symbolic", pixel_size=size),
                              tooltip_text=tip, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
            made.add_css_class("ss-round")
            for name in classes:
                made.add_css_class(name)
            self.ties(made, "clicked", lambda *_: call())
            return made
        self.title = Adw.WindowTitle()
        self.picture = Shown()
        click = Gtk.GestureClick()
        self.ties(click, "pressed", self._clicked)
        self.picture.add_controller(click)
        handover.drag_out(self.ties, self.picture, lambda: self.browse.item.path if self.settled and self.browse.item.path.exists() else None,
                          lambda: self.picture.paintable)
        self.play_button = round_button("play", "Play (Space)", self.play, "play", size=36)
        self.play_button.set_visible(False)
        inside = Gtk.Overlay(child=self.picture)
        inside.add_overlay(self.play_button)
        self.trouble = Adw.StatusPage(icon_name="screenshutter-area-symbolic")
        self.pages = Gtk.Stack(hexpand=True, vexpand=True)
        for name, child in (("picture", inside), ("trouble", self.trouble),
                            ("wait", Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, width_request=48,
                                                 height_request=48))):
            self.pages.add_named(child, name)
        self.before = round_button("previous", "Newer (Left)", lambda: self.step(-1))
        self.after = round_button("next", "Older (Right)", lambda: self.step(1))
        middle = Gtk.Box(spacing=10, vexpand=True, margin_start=12, margin_end=12)
        for item in (self.before, self.pages, self.after):
            middle.append(item)

        self.small_play = round_button("play", "Play (Space)", self.play, size=16)
        self.slider = Gtk.Scale(hexpand=True, focusable=False, draw_value=False,
                                adjustment=Gtk.Adjustment(upper=1, step_increment=0.01))
        self.ties(self.slider, "value-changed", lambda *_: not self.filling and self.player and
                            self.player.seek(self.slider.get_value()))
        self.slider.update_property([Gtk.AccessibleProperty.LABEL], ["Place in the recording"])
        self.time = Gtk.Label()
        self.time.add_css_class("ss-tabular")
        self.controls = Gtk.Box(spacing=12, visible=False, margin_start=18, margin_end=18)
        for item in (self.small_play, self.slider, self.time):
            self.controls.append(item)

        self.mark_button = button("Mark up", self.mark_up, "suggested-action")
        self.copy_button = handover.copy_button(self.ties, self.copy, text=self.copy_words, file=self.copy_file, path=self.copy_path)
        self.file_button = handover.copy_button(self.ties, self.copy_file, "Copy file", "To paste it into a folder, a chat or a mail",
                                                path=self.copy_path)  # of a recording
        self.player_button = button("Open in player", self.usual_player)
        self.folder_button = button("Show in folder", lambda: self.app.show_file(self.browse.item.path))
        self.bin_button = button(f"Move to {BIN}", self.throw_away)
        # In a narrow window they go on in a second line.
        actions = Adw.WrapBox(child_spacing=8, line_spacing=8, margin_start=18, margin_end=18, margin_bottom=16,
                              justify=Adw.JustifyMode.SPREAD)
        for item in (self.mark_button, self.copy_button, self.file_button, self.player_button, self.folder_button, self.bin_button):
            actions.append(item)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.toasts = Adw.ToastOverlay(child=middle)  # above the buttons, so a message never covers them
        for item in (self.toasts, self.controls, actions):
            body.append(item)
        view = Adw.ToolbarView(content=body)
        view.add_top_bar(Adw.HeaderBar(title_widget=self.title))
        self.set_child(view)
        self.set_focus(self.picture)
        keys = Gtk.EventControllerKey()
        self.ties(keys, "key-pressed", self._key)
        self.add_controller(keys)

    # ----- showing one

    def show_item(self):
        self._stop_player()
        self.turn += 1
        self.image, self.settled = None, False
        item, turn = self.browse.item, self.turn
        self.set_title(item.path.name)
        self.title.set_title(item.path.name)
        self._subtitle()
        self.before.set_sensitive(self.browse.can(-1))
        self.after.set_sensitive(self.browse.can(1))
        self.picture.grab_focus()  # a button that was just switched off would keep the arrow keys to itself
        for button in (self.mark_button, self.copy_button):
            button.set_visible(not item.video)
        for button in (self.file_button, self.player_button):
            button.set_visible(item.video)
        self.play_button.set_visible(False)
        self.controls.set_visible(item.video)
        self._stop_waiting()
        self.waiting = GLib.timeout_add(PATIENCE, self._slow)

        def work():
            image = texture = None
            problem = ""
            try:
                if item.video:
                    item.path.stat()
                else:
                    image = pixels.load_bytes(pixels.read(item.path))
                    texture = overlay.texture(image)
            except FileNotFoundError:
                problem = "gone"
            except (OSError, ValueError) as error:
                problem = getattr(error, "strerror", None) or str(error)
            GLib.idle_add(done, image, texture, problem)

        def done(image, texture, problem):
            if self.open and turn == self.turn:
                if problem:
                    self._trouble(problem)
                elif item.video:
                    self._start_player(item, turn)
                else:
                    self.image = image
                    self._settle(texture, image.size)
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def _subtitle(self, size=None):
        item = self.browse.item
        parts = [f"{size[0]} × {size[1]} pixels"] if size else []
        parts += [item.date, f"{self.browse.index + 1} of {len(self.browse.items)}"]
        self.title.set_subtitle("  ·  ".join(parts))

    def _slow(self):
        self.waiting = 0
        self.pages.set_visible_child_name("wait")
        self.picture.put(None)
        return GLib.SOURCE_REMOVE

    def _stop_waiting(self):
        if self.waiting:
            GLib.source_remove(self.waiting)
            self.waiting = 0

    def _settle(self, paintable, size):
        self._stop_waiting()
        self.settled = True
        self.picture.put(paintable, self.image is None or self.image.getextrema()[3][0] == 255)
        self._subtitle(size)
        self.pages.set_visible_child_name("picture")
        self.picture.grab_focus()
        for button in (self.mark_button, self.copy_button, self.file_button, self.player_button, self.folder_button,
                       self.bin_button):
            button.set_sensitive(True)
        trace(f"viewer {self.browse.item.path.name} {size[0]}x{size[1]}")

    def _trouble(self, problem):
        """`problem`: "gone", or what is wrong with it."""
        self._stop_waiting()
        self._stop_player()
        self.settled, gone = True, problem == "gone"
        self.picture.put(None)
        self.controls.set_visible(False)
        video = self.browse.item.video
        self.trouble.set_icon_name(f"screenshutter-{'video' if video else 'area'}-symbolic")
        self.trouble.set_title("It is not there any more" if gone else "It cannot be shown")
        self.trouble.set_description("The file was moved or deleted." if gone else GLib.markup_escape_text(problem))
        self.pages.set_visible_child_name("trouble")
        for button in (self.mark_button, self.copy_button):
            button.set_sensitive(False)
        for button in (self.file_button, self.player_button, self.folder_button, self.bin_button):
            button.set_sensitive(not gone)
        self.trouble.set_focusable(True)
        self.trouble.grab_focus()
        trace(f"viewer trouble {problem}")

    def step(self, by):
        if self.browse.step(by):
            self.show_item()

    # ----- recordings

    def _start_player(self, item, turn):
        """In here when GStreamer can draw into GTK; otherwise a still picture whose button opens the usual player."""
        from .video import Player

        def ready(size):
            if turn == self.turn and self.open:
                self.play_button.set_visible(True)
                self._settle(self.player.paintable, size)
                self._tick()

        def failed(_text):
            if turn == self.turn and self.open:
                self._stop_player()
                self._still(item, turn)
        try:
            self.player = Player(item.path, ready, self._player_changed, failed)
        except ValueError:
            self._trouble("It is damaged, or not a video.")
        except LookupError:
            self._still(item, turn)

    def _still(self, item, turn):
        from .video import first_frame
        self.controls.set_visible(False)

        def work():
            try:
                image, _seconds = first_frame(item.path)
                texture = overlay.texture(image.convert("RGBA")) if image else None
            except (OSError, ValueError, GLib.Error):
                texture = None
            GLib.idle_add(done, texture)

        def done(texture):
            if turn == self.turn and self.open:
                if texture is None:
                    self._trouble("It is damaged, or this computer cannot play it.")
                else:
                    self.play_button.set_visible(True)
                    self._settle(texture, (texture.get_width(), texture.get_height()))
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def play(self):
        if not self.settled or not self.browse.item.video:
            return
        if self.player is None:
            self.usual_player()
        else:
            self.player.toggle()

    def usual_player(self):
        if self.player is not None and self.player.playing:
            self.player.toggle()
        self.app.play(self.browse.item.path)

    def _player_changed(self):
        playing = self.player.playing
        trace(f"viewer {'playing' if playing else 'paused'}")
        self.play_button.set_visible(not playing)
        self.small_play.get_child().set_from_icon_name(f"screenshutter-{'pause' if playing else 'play'}-symbolic")
        self.small_play.set_tooltip_text("Pause (Space)" if playing else "Play (Space)")
        if playing and not self.ticker:
            self.ticker = GLib.timeout_add(100, self._tick)
        self._tick()

    def _tick(self):
        if self.player is None:
            self.ticker = 0
            return GLib.SOURCE_REMOVE
        now, whole = self.player.where()
        self.filling = True
        self.slider.set_range(0, max(whole, 0.01))
        self.slider.set_value(now)
        self.filling = False
        self.time.set_label(f"{time_text(now)} / {time_text(whole)}")
        if self.player.playing:
            return GLib.SOURCE_CONTINUE
        self.ticker = 0
        return GLib.SOURCE_REMOVE

    def _stop_player(self):
        if self.ticker:
            GLib.source_remove(self.ticker)
            self.ticker = 0
        if self.player is not None:
            player, self.player = self.player, None
            self.picture.put(None)
            player.close()
            self.small_play.get_child().set_from_icon_name("screenshutter-play-symbolic")

    # ----- the buttons

    def _clicked(self, _gesture, presses, _x, _y):
        self.picture.grab_focus()
        if self.browse.item.video:
            self.play()
        elif presses == 2:
            self.mark_up()

    def mark_up(self):
        if self.image is not None:
            image, path = self.image, self.browse.item.path
            self.close()
            self.app.edit(image, path)

    def copy(self):
        if self.image is not None:
            image, turn = self.image, self.turn

            def made(texture, error):
                if error is not None:
                    self.say(f"Not copied: {error}")
                else:
                    self.app.clipboard.put_texture(texture, lambda ok: turn == self.turn and self.say(
                        "Copied" if ok else "It could not be copied", 2))
            self.app.in_background(lambda: overlay.texture(image.convert("RGBA")), made)

    def copy_words(self):
        if self.image is not None:
            self.app.read_text(self.image, lambda text: self.say(text, 5), self.window)

    def copy_file(self):
        self.app.copy_file(self.browse.item.path, lambda ok: self.say("The file is copied" if ok else "It could not be copied", 2))

    def copy_path(self):
        self.app.copy_text(str(self.browse.item.path), lambda ok: self.say("The path is copied" if ok else "It could not be copied", 2))

    def throw_away(self):
        """Into the desktop's bin. Where there is none, for example on some network folders, nothing happens to it."""
        if not self.settled:
            return
        item, self.settled = self.browse.item, False
        self._stop_player()

        def work():
            GLib.idle_add(done, trash.throw(item.path))

        def done(problem):
            if problem:
                trace("viewer not binned")
                if self.open:
                    self.show_item()
                self.say(f"Not moved: {problem}", 8)
                return GLib.SOURCE_REMOVE
            trace("viewer binned")
            index = self.browse.remove(item)
            self.undo = item, index
            self.window.fill_recent()
            if self.open and self.browse.items:
                self.show_item()
                self._offer_undo()
            elif self.open:
                self.close()  # it was the last one; closing offers the undo in the window
            else:
                self._offer_undo()
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def _offer_undo(self):
        item, index = self.undo
        self.say(f"“{item.path.stem}” is in the {BIN}", 8, "Undo", lambda: self.put_back(item, index))

    def put_back(self, item, index):
        self.undo = None

        def work():
            GLib.idle_add(done, trash.bring_back(item.path))

        def done(problem):
            trace(f"viewer {'not ' if problem else ''}put back")
            self.window.fill_recent()
            if problem:
                self.say(f"Not put back: {problem}", 8)
            else:
                if self.open:
                    self.browse.put_back(item, index)
                    self.show_item()
                self.say("It is back", 2)
            return GLib.SOURCE_REMOVE
        threading.Thread(target=work, daemon=True).start()

    def say(self, text, seconds=4, button=None, call=None):
        """In here, or in the window when this is closed."""
        toast = Adw.Toast(title=GLib.markup_escape_text(text), timeout=seconds)
        if button:
            toast.set_button_label(button)
            ties = self.ties if self.open else self.window.ties
            ties(toast, "button-clicked", lambda *_: call())
            ties(toast, "dismissed", lambda *_: self.open and setattr(self, "undo", None))
        toasts = self.toasts if self.open else self.window.toasts
        toasts.dismiss_all()
        toasts.add_toast(toast)

    def _key(self, _controller, value, _code, state):
        state &= Gtk.accelerator_get_default_mod_mask()
        if state == Gdk.ModifierType.CONTROL_MASK:
            action = {Gdk.KEY_w: self.close, Gdk.KEY_c: self.copy}.get(Gdk.keyval_to_lower(value))
        elif state:
            action = None
        else:
            action = {Gdk.KEY_Left: lambda: self.step(-1), Gdk.KEY_Right: lambda: self.step(1),
                      Gdk.KEY_space: self.play}.get(value)
        if action is None:
            return False
        action()
        return True

    def _closed(self, *_):
        self.open = False
        self.turn += 1
        self._stop_waiting()
        self._stop_player()
        self.picture.put(None)
        self.image = None
        self.window.viewer = None
        trace("viewer closed")
        if self.undo:
            self._offer_undo()
        GLib.idle_add(self._let_go)
        self.app.tidy_up()

    def _let_go(self):
        self.ties.cut()
        self.set_child(None)  # libadwaita 1.9 keeps what is in a closed dialog
        return GLib.SOURCE_REMOVE
