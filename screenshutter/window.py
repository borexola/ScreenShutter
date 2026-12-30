"""The main window: what to do, the monitors, the newest shots, and the settings. Every change counts at once."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from . import APP_ID, APP_NAME, LICENCE, TERMS_WITH_LINK, VERSION, handover, overlay, paths, pixels, recents, shortcuts
from . import settings as options
from .app import trace
from .autostart import Autostart
from .geometry import fit
from .recording import State, time_text
from .system import BIN, WHERE_IT_WAITS, WHERE_THE_TIME_IS, WINDOWS, trash
from .ties import Ties, hang, put_away, take_all_off

KEY_ACTIONS = {options.AREA: "Let me pick an area", options.POINTER: "Take the monitor the pointer is on",
               options.DEFAULT: "Take the default monitor", options.ALL: "Take everything"}
AFTER = {options.MARK_UP: "Open it to mark it up", options.COPY_SAVE: "Copy it and save it",
         options.COPY: "Only copy it", options.SAVE: "Only save it"}
DELAYS = {0: "Off", 3: "3 seconds", 5: "5 seconds", 10: "10 seconds"}
RATES = {30: "30 pictures a second", 60: "60 pictures a second (larger files)"}
CARDS = (("area", "Area", "Drag over a part"), ("monitor", "Monitor", "One whole monitor"),
         ("all", "Everything", "All monitors at once"), ("text", "Copy text", "Or read a QR code"),
         ("ruler", "Ruler", "Measure in pixels"), ("record", "Record", "Make a video"))
CARD_ICONS = {"text": "read"}
TIMER = {0: "Off", 3: "3 s", 5: "5 s", 10: "10 s"}
MAP_WIDTH, MAP_HEIGHT, THUMB = 500, 250, (204, 116)
RECENT_MOST, RECENT_WIDTH = 12, 228  # Recent: the newest 12 in one row, about 4 of them on a wide page
FULL, NARROW, SMALL = 0, 1, 2  # how things are arranged. Nothing may ever be wider than the window, or its close button is off the screen


def label(text, *classes, **properties) -> Gtk.Label:
    made = Gtk.Label(label=text, **properties)
    for name in classes:
        made.add_css_class(name)
    return made


def column(spacing=0, *children, **properties) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **properties)
    for child in children:
        box.append(child)
    return box


def show_about(parent):
    about = Adw.AboutDialog(application_name=APP_NAME, application_icon=APP_ID, version=VERSION,
                            comments="Screenshots, marking up, measuring and recording, on one monitor or several.\n\n"
                                     + TERMS_WITH_LINK,
                            license_type=Gtk.License.CUSTOM, license=LICENCE)
    about.present(parent)


COPY_TEXT = "It is on the clipboard at once, ready to paste"

class MainWindow(Adw.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="ScreenShutter", default_width=1000, default_height=880,
                         width_request=440, height_request=300, icon_name=application.get_application_id())
        self.app, self.ties = application, Ties()
        self.chosen = None  # the monitor whose details are shown
        self.filling = False
        self.form, self.map_width = FULL, MAP_WIDTH
        self.thumbs: dict = {}
        self.wanted: list = []  # small pictures that are still to be made, one after another
        self.making, self.lock = False, threading.Lock()
        self.ticker = 0
        self.viewer = None  # the dialog with one of the recent pictures
        if WINDOWS:
            from .windows.autostart import Autostart as OnWindows
            from .windows.start import start_path
            self.autostart = OnWindows(start_path(), application.shortcut)
        else:
            self.autostart = Autostart(paths.autostart_file(), paths.program())
        # GTK's own button for this only tells the desktop, and nobody can find out afterwards that it did.
        minimize = Gio.SimpleAction.new("minimize", None)
        self.ties(minimize, "activate", lambda *_: application.minimize() or Gtk.Window.minimize(self))
        group = Gio.SimpleActionGroup()
        group.add_action(minimize)
        self.insert_action_group("main", group)
        self.build()
        self.fill()
        self.fill_recent()
        self.show_recording()
        for width, form in ((931, NARROW), (620, SMALL)):  # with larger letters it changes earlier
            point = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {width}sp"))
            self.ties(point, "apply", lambda _point, new=form: self.arrange(new))
            self.ties(point, "unapply", lambda _point: self.arrange(FULL))
            self.add_breakpoint(point)
        keys = Gtk.EventControllerKey()  # after a dialog in here had its chance
        self.ties(keys, "key-pressed", self._key)
        self.add_controller(keys)
        self.ties(self, "map", lambda *_: GLib.idle_add(self._own_minimize))
        self.ties(self, "notify::is-active", lambda *_: self.is_active() and self.fill_recent())

    def let_go(self):
        """After it was closed."""
        self.ties.cut()
        if self.ticker:
            GLib.source_remove(self.ticker)
            self.ticker = 0
        self._empty_recent()
        self.set_content(None)
        return GLib.SOURCE_REMOVE

    def arrange(self, form):
        self.form, self.map_width = form, 300 if form == SMALL else MAP_WIDTH
        upright, level = Gtk.Orientation.VERTICAL, Gtk.Orientation.HORIZONTAL
        self.strip.set_orientation(level if form == FULL else upright)
        self.monitors.set_orientation(level if form == FULL else upright)
        self.timer_text.set_visible(form != SMALL)
        self._columns()
        self._draw_map()

    def _columns(self):
        """The large buttons in one row, or in rows of three or two."""
        shown = sum(card.get_visible() for card in self.cards.values())
        columns = {FULL: shown, NARROW: 3, SMALL: 2}[self.form]
        for card in self.cards.values():
            card.get_parent().set_visible(card.get_visible())
        # Never more at least than at most, also in between.
        self.card_rows.set_min_children_per_line(1)
        self.card_rows.set_max_children_per_line(columns)
        self.card_rows.set_min_children_per_line(columns)

    @property
    def settings(self):
        return self.app.settings

    @property
    def layout(self):
        return self.app.monitors.layout

    # ----- building

    def build(self):
        self.pages = Adw.ViewStack()
        self.pages.add_titled_with_icon(self.build_home(), "home", "Capture", "screenshutter-area-symbolic")
        self.pages.add_titled_with_icon(self.build_settings(), "settings", "Settings", "emblem-system-symbolic")
        self.header = Adw.HeaderBar(title_widget=Adw.ViewSwitcher(stack=self.pages, policy=Adw.ViewSwitcherPolicy.WIDE))
        self.gtk = Gtk.Settings.get_default()
        self.ties(self.gtk, "notify::gtk-decoration-layout", lambda *_: self.tray_changed())
        self.tray_changed()
        self.toasts = Adw.ToastOverlay(child=self.pages)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(self.header)
        self.update_banner = Adw.Banner(button_label="What's new", action_name="app.update-show")
        view.add_top_bar(self.update_banner)
        self.update_changed()
        self.set_content(view)

    def update_changed(self):
        found = getattr(self.app, "updater", None) and self.app.updater.found
        if found:
            self.update_banner.set_title(f"ScreenShutter {found.version} is out")
        self.update_banner.set_revealed(bool(found))

    def tray_changed(self):
        """With a tray there is always a button to minimize into it, also where the desktop shows none."""
        layout = self.gtk.get_property("gtk-decoration-layout") or ":close"
        tray = self.app.tray is not None and self.app.tray.available
        if tray and "minimize" not in layout:
            layout = layout.replace("close", "minimize,close", 1) if "close" in layout else layout + ",minimize"
        self.header.set_decoration_layout(layout)
        GLib.idle_add(self._own_minimize)

    def _own_minimize(self):
        """The header bar makes its buttons itself; the one for minimizing gets our action."""
        found = [self.header]
        while found:
            widget = found.pop()
            if isinstance(widget, Gtk.Button) and widget.has_css_class("minimize"):
                widget.set_action_name("main.minimize")
            child = widget.get_first_child()
            while child is not None:
                found.append(child)
                child = child.get_next_sibling()
        return GLib.SOURCE_REMOVE

    def build_home(self):
        self.cards, self.card_texts = {}, {}
        cards = self.card_rows = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=12, row_spacing=12,
                                             css_classes=["ss-cards"])
        for name, title, text in CARDS:
            badge = Gtk.Image(icon_name=f"screenshutter-{CARD_ICONS.get(name, name)}-symbolic", pixel_size=28, halign=Gtk.Align.CENTER)
            badge.add_css_class("ss-badge")
            texts = self.card_texts[name] = (label(title, "ss-title", margin_top=8),
                                             label(text, "dim-label", "ss-small", wrap=True, justify=Gtk.Justification.CENTER))
            inside = column(4, badge, *texts)
            card = Gtk.Button(child=inside)
            card.add_css_class("ss-card")
            if name == "record":
                card.add_css_class("record")
            self.ties(card, "clicked", lambda _button, what=name: self.app.from_window(what))
            self.cards[name] = card
            cards.append(Gtk.FlowBoxChild(child=card, focusable=False))  # or Tab would stop twice at each

        self.timer_buttons = {}
        choices = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        choices.add_css_class("ss-choices")
        first = None
        for seconds, text in TIMER.items():
            button = Gtk.ToggleButton(label=text, group=first, tooltip_text=f"Wait {seconds} seconds first" if seconds
                                      else "Take it at once")
            self.ties(button, "toggled", self._timer_clicked, seconds)
            first = first or button
            self.timer_buttons[seconds] = button
            choices.append(button)
        self.timer_text = label("", "dim-label", "ss-small", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        timer = Gtk.Box(spacing=12)
        timer.add_css_class("ss-timer")
        for item in (Gtk.Image(icon_name="screenshutter-timer-symbolic", pixel_size=20), label("Timer", "ss-title"),
                     self.timer_text, choices):
            timer.append(item)
        timer.set_hexpand(True)
        self.again_text = label("Same area again", "ss-title")
        self.again_button = Gtk.Button(child=Gtk.Box(spacing=10))
        for item in (Gtk.Image(icon_name="screenshutter-again-symbolic", pixel_size=20), self.again_text):
            self.again_button.get_child().append(item)
        for name in ("ss-card", "ss-strip"):
            self.again_button.add_css_class(name)
        self.ties(self.again_button, "clicked", lambda *_: self.app.from_window("again"))
        strip = self.strip = Gtk.Box(spacing=12)
        strip.append(timer)
        strip.append(self.again_button)

        self.dot = Gtk.Box(valign=Gtk.Align.CENTER)
        self.dot.add_css_class("ss-dot")
        self.time = label("00:00", "ss-time")
        self.recording_text = label("", "dim-label", hexpand=True, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.pause_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.ties(self.pause_button, "clicked", lambda *_: self.app.recorder.toggle_pause())
        self.stop_button = Gtk.Button(label="Stop and save", valign=Gtk.Align.CENTER)
        self.stop_button.add_css_class("destructive-action")
        self.ties(self.stop_button, "clicked", lambda *_: self.app.recorder.stop())
        self.recording_card = Gtk.Box(spacing=14, visible=False)
        self.recording_card.add_css_class("ss-recording")
        for item in (self.dot, self.time, self.recording_text, self.pause_button, self.stop_button):
            self.recording_card.append(item)

        self.map = Gtk.Fixed(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, hexpand=True)
        plate = Gtk.Box(hexpand=True)
        plate.add_css_class("ss-map")
        plate.append(self.map)
        self.detail_group = Adw.PreferencesGroup(valign=Gtk.Align.CENTER, width_request=330)
        self.include_row = Adw.SwitchRow(title="Include in screenshots")
        self.ties(self.include_row, "notify::active", self._include)
        self.default_row = Adw.SwitchRow(title="Default monitor")
        self.ties(self.default_row, "notify::active", self._default)
        self.detail_group.add(self.include_row)
        self.detail_group.add(self.default_row)
        monitors = self.monitors = Gtk.Box(spacing=18)
        monitors.append(plate)
        monitors.append(self.detail_group)
        self.gone = label("", "dim-label", "ss-small", wrap=True, xalign=0)

        recent_title = Gtk.Box(spacing=8)
        recent_title.append(label("Recent", "ss-heading", hexpand=True, xalign=0))
        folder = Gtk.Button(label="Open folder", valign=Gtk.Align.CENTER)
        folder.add_css_class("flat")
        self.ties(folder, "clicked", lambda *_: self.app.open_folder())
        recent_title.append(folder)
        self.recent = Gtk.Box(spacing=10, margin_bottom=24)  # newest on the left; below it, room for the scrollbar
        # A scrollbar that stays shows there is more; the row is one card high, and focus brings a card into view.
        self.recent_row = Gtk.ScrolledWindow(child=self.recent, vscrollbar_policy=Gtk.PolicyType.NEVER, overlay_scrolling=False,
                                             propagate_natural_height=True)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.ties(wheel, "scroll", self._recent_wheel)
        self.recent_row.add_controller(wheel)
        self.ties(self.recent_row, "map", lambda row: self.recent.set_margin_bottom(
            row.get_hscrollbar().measure(Gtk.Orientation.VERTICAL, -1)[1]))  # as the theme draws it; 24 with Adwaita
        self.nothing = label("Your screenshots and recordings will show up here.", "dim-label", margin_top=18, margin_bottom=18)

        body = column(22, self.recording_card, column(12, cards, strip),
                      column(12, label("Your monitors", "ss-heading", xalign=0), monitors, self.gone),
                      column(8, recent_title, self.recent_row, self.nothing),
                      margin_top=22, margin_bottom=26, margin_start=24, margin_end=24)
        clamp = Adw.Clamp(child=body, maximum_size=1040)
        return Gtk.ScrolledWindow(child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)

    def build_settings(self):
        page = Adw.PreferencesPage()
        key = Adw.PreferencesGroup(title="The key")
        self.print_row = Adw.SwitchRow(title="Use Print Screen")
        self.ties(self.print_row, "notify::active", self._print_switched)
        self.other_row = Adw.ActionRow(title="Use another key")
        self.clear_button = Gtk.Button(icon_name="edit-clear-symbolic", tooltip_text="Stop using this key",
                                       valign=Gtk.Align.CENTER)
        self.clear_button.add_css_class("flat")
        self.ties(self.clear_button, "clicked", lambda *_: self._set_key(""))
        choose = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
        self.ties(choose, "clicked", lambda *_: self._ask_key())
        self.other_row.add_suffix(self.clear_button)
        self.other_row.add_suffix(choose)
        self.again_row = Adw.ActionRow(title="Key for the same area again")
        self.clear_again = Gtk.Button(icon_name="edit-clear-symbolic", tooltip_text="Stop using this key", valign=Gtk.Align.CENTER)
        self.clear_again.add_css_class("flat")
        self.ties(self.clear_again, "clicked", lambda *_: self._set_key("", self.app.again_shortcut))
        choose = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
        self.ties(choose, "clicked", lambda *_: self._ask_key(self.app.again_shortcut))
        self.again_row.add_suffix(self.clear_again)
        self.again_row.add_suffix(choose)
        self.action_row = self._combo("What the key does", KEY_ACTIONS, "key_action")
        self.delay_row = self._combo("Wait first", DELAYS, "delay",
                                    "The timer on the Capture page. It goes back to Off when you close this window.")
        for row in (self.print_row, self.other_row, self.action_row, self.again_row, self.delay_row):
            key.add(row)
        page.add(key)

        after = Adw.PreferencesGroup(title="After a screenshot")
        self.after_row = self._combo("What to do with it", AFTER, "after")
        self.folder_row = self._folder("Save in", self.app.folder, "folder")
        self.copy_row = self._switch("Copy every screenshot", COPY_TEXT, "copy_always")
        after.add(self.after_row)
        after.add(self.copy_row)
        after.add(self.folder_row)
        page.add(after)

        quiet = Adw.PreferencesGroup(title="Taking it")
        self.silent_row = Adw.SwitchRow(title="Without flash and sound", subtitle="GNOME then shows its orange sharing sign in "
                                        "the top bar for a few seconds, and it is in the picture too")
        self.ties(self.silent_row, "notify::active", self._silent)
        self.pointer_row = self._switch("Show the pointer", "Only possible without flash and sound", "shot_pointer")
        quiet.add(self.silent_row)
        quiet.add(self.pointer_row)
        quiet.set_visible(not WINDOWS)  # shots there have neither, and no pointer
        page.add(quiet)

        video = Adw.PreferencesGroup(title="Recording", description="While recording, the key stops it. "
                                     + WHERE_THE_TIME_IS)
        self.switches = [self._switch("Sound of the computer", "What you hear: games, videos, calls", "record_computer"),
                         self._switch("Microphone", "Off unless you turn it on", "record_microphone"),
                         self._switch("Show the pointer", "", "record_pointer")]
        self.rate_row = self._combo("Smoothness", RATES, "record_fps")
        self.count_row = self._combo("Count down first", DELAYS, "record_countdown")
        self.video_folder_row = self._folder("Save in", self.app.record_folder, "record_folder")
        forget = Adw.ActionRow(title="What may be recorded", subtitle="GNOME asks once and remembers the answer")
        self.forget_button = Gtk.Button(label="Ask me again", valign=Gtk.Align.CENTER)
        self.ties(self.forget_button, "clicked", self._forget)
        forget.add_suffix(self.forget_button)
        forget.set_visible(not WINDOWS)  # which does not ask
        for row in (*self.switches, self.rate_row, self.count_row, self.video_folder_row, forget):
            video.add(row)
        page.add(video)

        other = Adw.PreferencesGroup(title="ScreenShutter")
        self.login_row = Adw.SwitchRow(title="Start when I sign in", subtitle=WHERE_IT_WAITS)
        self.ties(self.login_row, "notify::active", self._login)
        about = Adw.ActionRow(title="About ScreenShutter", subtitle=f"Version {VERSION}", activatable=True)
        about.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.ties(about, "activated", lambda *_: show_about(self))
        self.updates_row = self._switch("Check for updates", "About once a day it asks GitHub whether a newer version is out. "
                                        "Nothing else is sent", "check_updates")
        self.ties(self.updates_row, "notify::active", lambda *_: not self.filling and self.app.updater.switched())
        self.switches += [self.updates_row, self.copy_row]
        now = Gtk.Button(label="Check now", valign=Gtk.Align.CENTER, action_name="app.update-check")
        self.updates_row.add_suffix(now)
        self.ties(self.updates_row, "notify::active", lambda row, _p: now.set_sensitive(row.get_active()))
        other.add(self.updates_row)
        other.add(self.login_row)
        other.add(about)
        page.add(other)
        return page

    def _switch(self, title, text, name):
        row = Adw.SwitchRow(title=title, subtitle=text)

        def changed(*_):
            if not self.filling:
                setattr(self.settings, name, row.get_active())
                self.app.settings_changed()
        self.ties(row, "notify::active", changed)
        row.name = name
        return row

    def _folder(self, title, current, name):
        row = Adw.ActionRow(title=title, subtitle_lines=1)
        row.current = current
        for text, tip, call in (("Open", "Open this folder", lambda: self.app.open_folder(current())),
                                ("Change…", "Save in another folder", lambda: self._choose_folder(current(), name))):
            button = Gtk.Button(label=text, tooltip_text=tip, valign=Gtk.Align.CENTER)
            if text == "Open":
                button.add_css_class("flat")
            self.ties(button, "clicked", lambda *_args, act=call: act())
            row.add_suffix(button)
        return row

    def _combo(self, title, choices, name, text="") -> Adw.ComboRow:
        row = Adw.ComboRow(title=title, subtitle=text, model=Gtk.StringList.new(list(choices.values())))
        values = list(choices)

        def changed(*_):
            if not self.filling:
                setattr(self.settings, name, values[row.get_selected()])
                self.app.settings_changed()
                self.fill()
        self.ties(row, "notify::selected", changed)
        row.values, row.name = values, name
        return row

    # ----- showing what is set

    def fill(self):
        self.filling = True
        try:
            settings, layout = self.settings, self.layout
            if self.chosen is not None:  # after a monitor was moved it is a new object for the same socket
                self.chosen = next((m for m in layout.monitors if m.connector == self.chosen.connector), None)
            self.chosen = self.chosen or settings.default(layout)
            self._draw_map()
            self._fill_monitor()
            self.action_row.set_selected(self.action_row.values.index(settings.key_action))
            default = settings.default(layout)
            self.action_row.set_subtitle({
                options.AREA: "One click takes a whole monitor",
                options.DEFAULT: GLib.markup_escape_text(f"That is {layout.number(default)}, {default.name}"),
                options.ALL: "Only the ones that are included",
                options.POINTER: ""}[settings.key_action])
            for row in (self.delay_row, self.after_row, self.rate_row, self.count_row):
                row.set_selected(row.values.index(getattr(settings, row.name)))
            self.timer_buttons[settings.delay].set_active(True)
            self.timer_text.set_label(f"Waits {settings.delay} seconds, until you close this window"
                                      if settings.delay else "Time to open a menu before the shot or recording")
            self.silent_row.set_active(settings.silent)
            self.pointer_row.set_active(settings.shot_pointer)
            self.pointer_row.set_sensitive(settings.silent)
            self.login_row.set_active(self.autostart.on)
            self.show_area(self.app.areas.find(layout, settings.included(layout))[0])
            for row in self.switches:
                row.set_active(getattr(settings, row.name))
            already = settings.after in (options.COPY, options.COPY_SAVE)  # then the switch changes nothing
            self.copy_row.set_sensitive(not already)
            self.copy_row.set_subtitle("Already copied by the choice above" if already else COPY_TEXT)
            for row in (self.folder_row, self.video_folder_row):
                folder, home = str(row.current()), str(Path.home())
                row.set_subtitle(GLib.markup_escape_text(
                    "~" + folder[len(home):] if folder.startswith(home + os.sep) else folder))
            self.forget_button.set_sensitive(self.app.recorder.is_remembered())
            several = len(settings.included(layout)) > 1
            self.cards["monitor"].set_visible(len(layout.monitors) > 1)
            self.cards["all"].set_visible(several or len(layout.monitors) == 1)
            for part, text in zip(self.card_texts["all"], CARDS[2][1:] if len(layout.monitors) > 1 else ("Screen", "The whole screen")):
                part.set_label(text)
            self._columns()
            self._fill_key()
            trace(f"timer home {next(s for s, b in self.timer_buttons.items() if b.get_active())} "
                  f"settings {self.delay_row.values[self.delay_row.get_selected()]}")
        finally:
            self.filling = False

    def _draw_map(self):
        while (child := self.map.get_first_child()) is not None:
            self.map.remove(child)
        settings, layout = self.settings, self.layout
        scale, left, top = fit(layout.bounds, self.map_width, MAP_HEIGHT)
        self.map.set_size_request(self.map_width, round(layout.bounds.height * scale))
        top = -layout.bounds.y * scale
        gap, default = 3, settings.default(layout)
        self.map_buttons = {}
        for monitor in layout.monitors:
            included = settings.is_included(monitor, layout)
            width = max(40, round(monitor.rect.width * scale) - 2 * gap)
            height = max(40, round(monitor.rect.height * scale) - 2 * gap)
            inside = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, spacing=2)
            inside.append(label(str(layout.number(monitor)), "ss-number"))
            if height > 100:
                inside.append(label(monitor.name, "ss-name", "ss-small", ellipsize=Pango.EllipsizeMode.END))
            pill = "Default" if monitor == default else "" if included else "Left out"
            if pill:
                inside.append(label(pill, "ss-pill", halign=Gtk.Align.CENTER, margin_top=4))
            button = Gtk.Button(child=inside, width_request=width, height_request=height, tooltip_text=monitor.name,
                                overflow=Gtk.Overflow.HIDDEN)
            button.add_css_class("ss-monitor")
            if not included:
                button.add_css_class("out")
            if monitor == self.chosen and len(layout.monitors) > 1:
                button.add_css_class("chosen")
            self.ties(button, "clicked", self._monitor_clicked, monitor)
            self.map.put(button, round(left + monitor.rect.x * scale) + gap, round(top + monitor.rect.y * scale) + gap)
            self.map_buttons[monitor.connector] = button

    def _fill_monitor(self):
        settings, layout, monitor = self.settings, self.layout, self.chosen
        included = settings.is_included(monitor, layout)
        width, height = monitor.pixels
        self.detail_group.set_title(GLib.markup_escape_text(f"{layout.number(monitor)}  ·  {monitor.name}"))
        parts = [f"{width} × {height} pixels", monitor.connector]
        zoom = monitor.zoom or monitor.scale
        if zoom != 1:
            parts.insert(1, f"{round(zoom * 100)} %")
        if monitor.primary:
            parts.append("main monitor")
        self.detail_group.set_description("  ·  ".join(parts))
        for row in (self.include_row, self.default_row):  # with one monitor there is nothing to choose
            row.set_visible(len(layout.monitors) > 1)
        only = included and settings.included(layout) == (monitor,)
        self.include_row.set_subtitle("At least one monitor has to stay in" if only else
                                      "And in recordings of everything" if included else "It is left alone and not in the picture")
        self.include_row.set_active(included)
        self.include_row.set_sensitive(not only)
        is_default = settings.default(layout) == monitor
        self.default_row.set_active(is_default)
        self.default_row.set_sensitive(not is_default)
        self.default_row.set_subtitle("To change it, click the other monitor" if is_default and len(layout.monitors) == 2
                                      else "To change it, click another monitor" if is_default and len(layout.monitors) > 2
                                      else "" if is_default else "The one that is taken when you ask for one monitor")
        gone = settings.not_connected(layout)
        self.gone.set_visible(bool(gone))
        self.gone.set_label("Not connected now, settings are kept: " + ", ".join(gone))

    def _fill_key(self):
        shortcut = self.app.shortcut
        if shortcut is None:
            for row in (self.print_row, self.other_row, self.again_row):
                row.set_sensitive(False)
                row.set_subtitle("This desktop keeps its keys somewhere else. Set one there for: screenshutter shot")
            return
        current = shortcut.current()
        on_print = shortcuts.same(current, shortcuts.PRINT)
        self.print_row.set_active(on_print)
        if on_print:
            before = shortcut.before()
            text = f"{', '.join(before)} gets the key when you turn this off" if before else "On"
        else:
            users = [item["name"] for item in shortcut.users(shortcuts.PRINT)]
            text = f"Now it opens {', '.join(users)}" if users else "Nothing uses it now"
        self.print_row.set_subtitle(GLib.markup_escape_text(text))
        other = bool(current) and not on_print
        self.other_row.set_subtitle(GLib.markup_escape_text(shortcuts.shown(current)) if other else "None")
        self.clear_button.set_visible(other)
        again = self.app.again_shortcut.current()
        self.again_row.set_subtitle(GLib.markup_escape_text(shortcuts.shown(again)) if again else "None")
        self.clear_again.set_visible(bool(again))

    # ----- changing it

    def _timer_clicked(self, button, seconds):
        if button.get_active() and not self.filling:
            self.settings.delay = seconds  # for now only, so there is nothing to save
            self.fill()

    def _key(self, _controller, value, _code, state):
        if state & Gtk.accelerator_get_default_mod_mask() == Gdk.ModifierType.CONTROL_MASK \
                and Gdk.keyval_to_lower(value) == Gdk.KEY_w:
            self.close()
            return True
        item = getattr(self.get_focus(), "item", None)
        if item is not None and (value == Gdk.KEY_Menu or value == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK):
            self._menu(self.get_focus(), item, 20, 20)
            return True
        return False

    def _monitor_clicked(self, _button, monitor):
        self.chosen = monitor
        self.fill()

    def _include(self, *_):
        if not self.filling:
            self.settings.set_included(self.chosen, self.layout, self.include_row.get_active())
            self.app.settings_changed()
            GLib.idle_add(self.fill)

    def _default(self, *_):
        if not self.filling and self.default_row.get_active():
            self.settings.set_default(self.chosen, self.layout)
            self.app.settings_changed()
            GLib.idle_add(self.fill)

    def _login(self, *_):
        if not self.filling:
            try:
                self.autostart.turn(self.login_row.get_active())
            except OSError as error:
                self.say(f"That could not be changed: {error.strerror or error}")
            GLib.idle_add(self.fill)

    def _silent(self, *_):
        """It needs the same permission as recording. When GNOME was never asked, this is the moment."""
        if self.filling:
            return
        on = self.silent_row.get_active()
        self.settings.silent = on
        self.app.settings_changed()
        self.fill()
        if on and not self.app.recorder.is_remembered():
            def answered(right):
                self.settings.silent = right
                self.app.settings_changed()
                self.fill()
                self.say("From now on there is no flash and no sound" if right else
                         "It stays as it was: GNOME did not share every monitor")
            self.app.recorder.ask_permission(answered)

    def _choose_folder(self, folder, name):
        dialog = Gtk.FileDialog(title="Save in", modal=True)
        if folder.is_dir():
            dialog.set_initial_folder(Gio.File.new_for_path(str(folder)))

        def chosen(_dialog, result):
            try:
                picked = dialog.select_folder_finish(result)
            except GLib.Error:
                return  # closed without choosing
            if picked is not None and picked.get_path():
                setattr(self.settings, name, picked.get_path())
                self.app.settings_changed()
                self.fill()
        dialog.select_folder(self, None, chosen)

    def _forget(self, *_):
        self.app.recorder.forget()
        self.fill()
        self.say("GNOME will ask again at the next recording")

    def say(self, text, seconds=4, button=None, call=None):
        if self.ties.over:
            return  # it is closed by now
        toast = Adw.Toast(title=GLib.markup_escape_text(text), timeout=seconds)
        if button:
            toast.set_button_label(button)
            self.ties(toast, "button-clicked", lambda *_: call())
        self.toasts.dismiss_all()
        self.toasts.add_toast(toast)

    # ----- recent

    def show_area(self, area):
        """The button for the same area again is only there when there is one."""
        self.again_button.set_visible(area is not None)
        if area is not None:
            self.again_button.set_tooltip_text("Take the area you picked last once more: {} × {}".format(*area.size))

    def fill_recent(self):
        if self.ties.over:
            return
        items = recents.newest((self.app.folder(), self.app.record_folder()), RECENT_MOST, self.app.recorder.busy_files())
        if [(i.path, i.changed) for i in items] == getattr(self, "recent_shown", None):
            return
        self.recent_shown = [(i.path, i.changed) for i in items]
        self.thumbs = {key: value for key, value in self.thumbs.items() if key in self.recent_shown}
        self._empty_recent()
        self.nothing.set_visible(not items)
        self.recent_row.set_visible(bool(items))
        for item in items:
            picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, width_request=THUMB[0], height_request=THUMB[1])
            picture.add_css_class("ss-thumb")
            picture.set_overflow(Gtk.Overflow.HIDDEN)
            stack = Gtk.Overlay(child=picture)
            if item.video:
                length = label("Video", "ss-length", halign=Gtk.Align.END, valign=Gtk.Align.END)
                stack.add_overlay(length)
            else:
                length = None
            button = Gtk.Button(child=column(6, Adw.Clamp(child=stack, maximum_size=THUMB[0], tightening_threshold=THUMB[0]),
                                             label(item.when, "ss-small", ellipsize=Pango.EllipsizeMode.MIDDLE,
                                                             max_width_chars=22)),
                                tooltip_text=item.path.name)
            button.add_css_class("ss-recent")
            self.ties(button, "clicked", lambda _b, i=item: self.view(items, i))
            handover.drag_out(self.ties, button, lambda i=item: i.path if i.path.exists() else None, picture.get_paintable)
            press = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            self.ties(press, "released", lambda press, _n, x, y, i=item: self._menu(press.get_widget(), i, x, y))
            button.add_controller(press)
            button.item = item
            self.recent.append(self._recent_card(button, item))
            self._thumbnail(item, picture, length)

    def _empty_recent(self):
        """libadwaita keeps the button that had the focus before a dialog, so the pictures are taken out first."""
        while (place := self.recent.get_first_child()) is not None:
            take_all_off(place.card)  # a menu that is still open on it, as after Move to Bin in it
            place.card.set_child(None)
            self.recent.remove(place)

    def _recent_wheel(self, wheel, _dx, dy):
        """A mouse wheel over the row scrolls it sideways; a touchpad's up and down still scrolls the page."""
        along = self.recent_row.get_hadjustment()
        if wheel.get_unit() != Gdk.ScrollUnit.WHEEL or along.get_upper() <= along.get_page_size():
            return False
        end = along.get_upper() - along.get_page_size()
        along.set_value(min(max(along.get_value() + dy * along.get_page_size() ** (2 / 3), along.get_lower()), end))
        return True

    def _recent_card(self, button, item):
        """Move to Bin in the corner, beside the card's button: a click on it never opens the picture. It shows on hover
        and while the card has the focus (then Delete does it too), and always on a computer with a touchscreen."""
        button.set_size_request(RECENT_WIDTH, -1)
        away = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=f"Move to {BIN}", halign=Gtk.Align.END,
                          valign=Gtk.Align.START, margin_top=12, margin_end=12, focusable=False)
        away.add_css_class("circular")
        away.add_css_class("osd")
        away.update_property([Gtk.AccessibleProperty.LABEL], [f"Move to {BIN}"])
        card = Gtk.Overlay(child=button)
        card.add_overlay(away)
        card.card, card.away = button, away
        seat = self.get_display().get_default_seat()
        touch = bool(seat and seat.get_capabilities() & Gdk.SeatCapabilities.TOUCH)
        pointer, focus = Gtk.EventControllerMotion(), Gtk.EventControllerFocus()

        def shown(*_):
            away.set_opacity(1 if touch or pointer.get_property("contains-pointer") or focus.get_property("contains-focus") else 0)
        for controller, signal in ((pointer, "notify::contains-pointer"), (focus, "notify::contains-focus")):
            self.ties(controller, signal, shown)
            card.add_controller(controller)
        shown()

        def key(_keys, value, _code, _state):
            if value not in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
                return False
            self.bin_recent(item, away)
            return True
        keys = Gtk.EventControllerKey()
        self.ties(keys, "key-pressed", key)
        button.add_controller(keys)
        self.ties(away, "clicked", lambda *_: self.bin_recent(item, away))
        return card

    def bin_recent(self, item, away):
        """Into the Bin, never deleted for good. One file for quick clicks, also when the next one moves under the
        pointer; not while it is open for marking up, so no marks are lost (the editor is not closed for it)."""
        from .editor import Editor
        path, busy = item.path, self.__dict__.setdefault("binning", set())
        now = GLib.get_monotonic_time()
        if path in busy or now < self.__dict__.get("bin_quiet", 0):  # the row refills at once: a double click hits the next one
            return
        settings = Gtk.Settings.get_default()
        click = settings.get_property("gtk-double-click-time") if settings is not None else 400
        self.bin_quiet = now + 1000 * max(500, click * 3 // 2)
        if not path.exists():
            self.say("Not moved: the file is not there any more", 8)
            self.fill_recent()
            return
        if any(isinstance(w, Editor) and path in (w.original, *w.files.values()) for w in self.app.get_windows()):
            self.say("Not moved: it is open for marking up. Close it there first", 8)
            return
        busy.add(path)
        away.set_sensitive(False)

        def done():
            busy.discard(path)
            away.set_sensitive(True)
        self.throw_away(path, done)

    def _menu(self, button, item, x, y):
        """Right click on a recent one, or the menu key."""
        menu, group = Gio.Menu(), Gio.SimpleActionGroup()
        first = (("play", "Open in player", lambda: self.app.play(item.path)),) if item.video else \
            (("copy", "Copy", lambda: self._copy_picture(item.path)), ("mark", "Mark up", lambda: self.app.open_picture(item.path)))
        for name, text, call in (*first,
                                 ("file", "Copy file", lambda: self._copied(self.app.copy_file, item.path, "The file is copied")),
                                 ("path", "Copy path", lambda: self._copied(self.app.copy_text, str(item.path), "The path is copied")),
                                 ("show", "Show in folder", lambda: self.app.show_file(item.path)),
                                 ("bin", f"Move to {BIN}", lambda: self.throw_away(item.path))):
            action = Gio.SimpleAction.new(name, None)
            self.ties(action, "activate", lambda _a, _p, run=call: run())
            group.add_action(action)
            menu.append(text, f"recent.{name}")
        button.insert_action_group("recent", group)
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False, halign=Gtk.Align.START)
        hang(popover, button)
        popover.set_pointing_to(Gdk.Rectangle(int(x), int(y), 1, 1))
        self.ties(popover, "closed", put_away)
        popover.popup()

    def _copied(self, copy, what, text):
        copy(what, lambda ok: self.say(text if ok else "It could not be copied", 2))

    def _copy_picture(self, path):
        def made(texture, error):
            if error is not None:
                self.say(f"Not copied: {getattr(error, 'strerror', None) or error}")
            else:
                self.app.clipboard.put_texture(texture, lambda ok: self.say("Copied" if ok else "It could not be copied", 2))
        self.app.in_background(lambda: overlay.texture(pixels.load_bytes(pixels.read(path)).convert("RGBA")), made)

    def throw_away(self, path, done=None):
        def thrown(problem, _error):
            if done is not None:
                done()
            trace(f"recent {'not ' if problem else ''}binned")
            self.fill_recent()
            if problem:
                self.say(f"Not moved: {problem}", 8)
            else:
                self.say(f"Moved to {BIN}", 8, "Undo", lambda: self.app.in_background(lambda: trash.bring_back(path), back))

        def back(problem, _error):
            self.fill_recent()
            self.say(f"Not put back: {problem}" if problem else "It is back", 8 if problem else 2)
        self.app.in_background(lambda: trash.throw(path), thrown)

    def view(self, items, item):
        from .viewer import Viewer
        if self.viewer is None:
            self.viewer = Viewer(self, items, item)
            self.viewer.present(self)

    def _thumbnail(self, item, picture, length):
        key = item.path, item.changed

        def show():
            image, seconds = self.thumbs.get(key, (None, 0))
            if image is not None:
                picture.set_paintable(image)
            if length is not None and seconds:
                length.set_label(time_text(seconds))
            return GLib.SOURCE_REMOVE
        if key in self.thumbs:
            show()
            return

        with self.lock:
            self.wanted.append((key, item.video, show))
            start, self.making = not self.making, True
        if start:
            threading.Thread(target=self._make_thumbnails, daemon=True).start()

    def _make_thumbnails(self):
        """A large picture needs a lot of memory for a moment, so there is never more than one at a time."""
        while True:
            with self.lock:
                if not self.wanted:
                    self.making = False
                    return
                key, video, show = self.wanted.pop(0)
            if key in self.recent_shown and key not in self.thumbs:
                self.thumbs[key] = self.app.thumbnail(key[0], video, (THUMB[0] * 2, THUMB[1] * 2))
            GLib.idle_add(show)

    # ----- recording

    def show_recording(self):
        """Called by the recorder whenever its state changes."""
        recorder = self.app.recorder
        state = recorder.progress.state
        self.recording_card.set_visible(state != State.IDLE)
        self.pause_button.set_visible(recorder.progress.active)
        self.stop_button.set_visible(state not in (State.IDLE, State.FINISHING))
        self.stop_button.set_label("Stop and save" if recorder.progress.active else "Cancel")
        self.pause_button.set_label("Go on" if state == State.PAUSED else "Pause")
        (self.dot.add_css_class if state == State.PAUSED else self.dot.remove_css_class)("paused")
        self.recording_text.set_label({
            State.ASKING: "Starting …" if WINDOWS else "GNOME asks what may be recorded", State.COUNTDOWN: "Starting …",
            State.RECORDING: f"Recording {recorder.what}", State.PAUSED: "Paused",
            State.FINISHING: "Saving …"}.get(state, ""))
        for name, card in self.cards.items():
            card.set_sensitive(state == State.IDLE)
        self.again_button.set_sensitive(state == State.IDLE)
        self._tick()
        if state == State.RECORDING and not self.ticker:
            self.ticker = GLib.timeout_add(250, self._tick)
        if state == State.IDLE:
            self.fill()
            self.fill_recent()

    def _tick(self):
        progress = self.app.recorder.progress
        self.time.set_label(time_text(progress.elapsed) if progress.active or progress.state == State.FINISHING else "")
        if progress.state == State.RECORDING:
            return GLib.SOURCE_CONTINUE
        self.ticker = 0
        return GLib.SOURCE_REMOVE

    # ----- the key

    def _print_switched(self, *_):
        if not self.filling:
            self._set_key(shortcuts.PRINT if self.print_row.get_active() else "")

    def _set_key(self, accelerator, shortcut=None):
        shortcut = shortcut or self.app.shortcut
        again = shortcut is self.app.again_shortcut
        if accelerator and shortcut.is_ours(accelerator):
            self.say(f"{shortcuts.shown(accelerator)} already does something else in ScreenShutter")
            GLib.idle_add(self.fill)
            return
        if accelerator:
            try:
                taken = shortcut.turn_on(accelerator)
            except (shortcuts.InUse, OSError) as error:  # only Windows raises these
                self.say(str(error), 10)
                GLib.idle_add(self.fill)
                return
            names = ", ".join(item["name"] for item in taken)
            text = f"{shortcuts.shown(accelerator)} now takes " + ("the same area again" if again else "screenshots with ScreenShutter")
            if names:
                text += f" instead of {names}"
        else:
            back = shortcuts.told(shortcut.turn_off())
            text = back if back else "There is no key for the same area now" if again \
                else "ScreenShutter has no key now"
        self.say(text)
        GLib.idle_add(self.fill)

    def _ask_key(self, shortcut=None):
        dialog = Adw.AlertDialog(heading="Press the keys", body="For example Ctrl + Shift + S. A key that GNOME uses already does not arrive here.\nEsc = cancel")
        dialog.add_response("cancel", "Cancel")
        controller = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)

        def pressed(controller, value, _code, state):
            dialog = controller.get_widget()
            state &= Gtk.accelerator_get_default_mod_mask()
            if value == Gdk.KEY_Escape and not state:
                dialog.close()
                return True
            value = Gdk.keyval_to_lower(value)
            if value == Gdk.KEY_ISO_Left_Tab:
                value = Gdk.KEY_Tab
            if not Gtk.accelerator_valid(value, state):
                return True  # only Ctrl or Shift so far
            stands_alone = Gdk.KEY_F1 <= value <= Gdk.KEY_F35 or Gdk.keyval_to_unicode(value) == 0 \
                and Gdk.keyval_name(value) in ("Print", "Pause", "Scroll_Lock", "Insert")
            if not state & ~Gdk.ModifierType.SHIFT_MASK and not stands_alone:
                dialog.set_body("That key is needed for typing. Hold Ctrl, Alt or Super with it.\nEsc = cancel")
                return True
            dialog.close()
            self._set_key(Gtk.accelerator_name(value, state), shortcut)
            return True
        self.ties(controller, "key-pressed", pressed)
        dialog.add_controller(controller)
        dialog.present(self)
