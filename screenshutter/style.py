"""Colours and shapes. The app is purple everywhere, whatever accent the desktop uses; red means recording."""
from __future__ import annotations

from pathlib import Path

from gi.repository import Adw, Gdk, Gtk

from .marks import COLOURS

PURPLE, RED = "#7c5cff", "#e5243b"
CSS = """
:root { --accent-bg-color: #7c5cff; --accent-fg-color: #ffffff; --accent-color: ACCENT; --dim-opacity: 78%; }

window.ss-overlay, window.ss-hidden > * { background: none; }
/* one step darker, which nobody can see: a window with nothing at all in it is never put on the screen */
window.ss-hidden { background: rgba(0, 0, 0, 0.004); box-shadow: none; }

/* the bar on the frozen screen */
.ss-bar { background-color: alpha(#17122b, 0.95); border-radius: 20px; padding: 8px; color: #ffffff;
          box-shadow: 0 6px 24px alpha(#000000, 0.45); border: 1px solid alpha(#ffffff, 0.10); }
.ss-bar button { background: none; box-shadow: none; border: none; border-radius: 13px; padding: 8px 14px;
                 min-width: 50px; color: #e3deff; }
.ss-bar button label { font-size: 9.5pt; font-weight: 600; }
.ss-bar button:hover { background-color: alpha(#ffffff, 0.10); color: #ffffff; }
.ss-bar button:checked { background-color: #7c5cff; color: #ffffff; }
.ss-bar button.record:checked { background-color: #e5243b; }
.ss-bar button.take { background-color: #7c5cff; color: #ffffff; }
.ss-bar button.take:hover { background-color: #8f74ff; }
.ss-bar button:disabled { opacity: 0.4; }
.ss-bar separator { background-color: alpha(#ffffff, 0.14); margin: 8px 6px; min-width: 1px; }

/* main window */
button.ss-card { padding: 18px 10px 16px 10px; border-radius: 18px; background-color: alpha(currentColor, 0.055);
                 border: 1px solid alpha(currentColor, 0.07); box-shadow: none; transition: 160ms; }
.ss-cards > flowboxchild { padding: 0; }
button.ss-card:hover { background-color: alpha(#7c5cff, 0.20); border-color: alpha(#7c5cff, 0.65); }
button.ss-card.record:hover { background-color: alpha(#e5243b, 0.16); border-color: alpha(#e5243b, 0.6); }
.ss-timer { padding: 8px 8px 8px 18px; border-radius: 18px; background-color: alpha(currentColor, 0.055);
            border: 1px solid alpha(currentColor, 0.07); }
button.ss-card.ss-strip { padding: 8px 18px; }
.ss-choices { padding: 3px; border-radius: 13px; background-color: alpha(currentColor, 0.07); }
.ss-choices button { background: none; box-shadow: none; border: none; border-radius: 10px; padding: 5px 14px;
                     min-width: 34px; min-height: 22px; font-weight: 700; }
.ss-choices button:hover { background-color: alpha(#7c5cff, 0.20); }
.ss-choices button:checked { background-color: #7757fa; color: #ffffff; }
.ss-badge { border-radius: 16px; min-width: 56px; min-height: 56px; color: #ffffff;
            background-image: linear-gradient(145deg, #8f74ff, #4a2fc0); }
.record .ss-badge { background-image: linear-gradient(145deg, #ff4d63, #b3142a); }
.ss-title { font-weight: 700; font-size: 1.06em; }
.ss-heading { font-weight: 700; font-size: 1.16em; }
.ss-recording { border-radius: 18px; padding: 14px 18px; background-color: alpha(#e5243b, 0.14);
                border: 1px solid alpha(#e5243b, 0.45); }
.ss-dot { border-radius: 999px; min-width: 14px; min-height: 14px; background-color: #e5243b; }
.ss-dot.paused { background-color: alpha(currentColor, 0.4); }
.ss-time { font-size: 1.5em; font-weight: 800; font-feature-settings: "tnum"; }
button.ss-recent { padding: 6px; border-radius: 14px; background: none; box-shadow: none; }
button.ss-recent:hover { background-color: alpha(#7c5cff, 0.18); }
.ss-thumb { border-radius: 9px; background-color: alpha(currentColor, 0.08); }
.ss-length { border-radius: 7px; padding: 1px 7px; margin: 6px; font-size: 0.8em; font-weight: 700;
             background-color: alpha(#17122b, 0.88); color: #ffffff; }

/* one of the recent ones, large */
button.ss-round { border-radius: 999px; padding: 9px; min-width: 20px; min-height: 20px; box-shadow: none; border: none;
                  background-color: alpha(currentColor, 0.09); }
button.ss-round:hover { background-color: alpha(#7c5cff, 0.35); }
button.ss-round:disabled { opacity: 0.3; }
button.ss-round.play { padding: 20px; color: #ffffff; background-image: linear-gradient(145deg, #8f74ff, #4a2fc0);
                       box-shadow: 0 4px 18px alpha(#000000, 0.45); }
button.ss-round.play:hover { background-image: linear-gradient(145deg, #a18bff, #5638d2); }
.ss-tabular { font-feature-settings: "tnum"; }

/* what a QR code says */
.ss-menu button { font-weight: normal; padding: 5px 12px; min-height: 22px; border-radius: 6px; }
.ss-menu separator { margin: 4px 0; }
.ss-code { padding: 14px 16px; border-radius: 16px; background-color: alpha(currentColor, 0.055);
           border: 1px solid alpha(currentColor, 0.07); }
.ss-said { font-weight: 600; }

/* the map of the monitors */
.ss-map { padding: 18px; border-radius: 18px; background-color: alpha(currentColor, 0.05); }
button.ss-monitor { padding: 6px; border-radius: 10px; background: linear-gradient(145deg, #8166ff, #4a2fc0);
                    color: #ffffff; border: 2px solid transparent; box-shadow: none; }
button.ss-monitor:hover { background: linear-gradient(145deg, #9179ff, #5638d2); }
button.ss-monitor.out { background: alpha(@window_fg_color, 0.04); color: alpha(@window_fg_color, 0.78);
                        border: 2px dashed alpha(@window_fg_color, 0.32); }
button.ss-monitor.chosen { outline: 3px solid #b9a6ff; outline-offset: 1px; }
.ss-number { font-size: 24pt; font-weight: 800; }
.ss-name { font-weight: 700; }
.ss-small { font-size: 0.86em; }
.ss-pill { border-radius: 999px; padding: 2px 10px; font-size: 0.80em; font-weight: 700;
           background-color: alpha(#ffffff, 0.93); color: #3a1fa6; }
button.ss-monitor.out .ss-pill { background-color: alpha(@window_fg_color, 0.14); color: inherit; }

/* editor */
.ss-grip { padding: 0 8px; opacity: 0.75; }
.ss-grip:hover { opacity: 1; color: #a894ff; }
.ss-small-bar { background-color: #17122b; border-radius: 13px; padding: 4px; color: #ffffff;
                box-shadow: 0 3px 12px alpha(#000000, 0.4); border: 1px solid alpha(#ffffff, 0.12); }
.ss-small-bar button { min-width: 20px; min-height: 20px; padding: 6px 8px; border-radius: 9px; color: #e3deff; }
.ss-small-bar button:hover { background-color: alpha(#7c5cff, 0.55); color: #ffffff; }
.ss-small-bar button:disabled { opacity: 0.35; }
.ss-hint { background-color: alpha(#17122b, 0.92); color: #ffffff; border-radius: 999px; padding: 6px 16px; font-weight: 600;
           font-size: 0.9em; opacity: 0; transition: opacity 200ms; }
.ss-hint.on { opacity: 1; transition: opacity 200ms ease 450ms; }
.ss-toolbar { padding: 7px 14px; }
button.ss-tool { padding: 7px 10px; min-width: 46px; border-radius: 11px; }
.narrow button.ss-tool { padding: 7px 5px; min-width: 24px; }
button.ss-tool label { font-size: 0.82em; font-weight: 600; }
button.ss-tool:checked { background-color: #7c5cff; color: #ffffff; }
button.ss-colour { padding: 0; min-width: 24px; min-height: 24px; border-radius: 999px; margin: 0 1px;
                   border: 2px solid alpha(currentColor, 0.28); box-shadow: none; }
button.ss-colour:checked { outline: 3px solid #a894ff; outline-offset: 2px; }
.ss-canvas { background-color: alpha(#000000, 0.22); }

/* countdown before a recording */
window.ss-hidden > .ss-count { font-size: 90pt; font-weight: 800; color: #ffffff; background-color: alpha(#17122b, 0.90);
            border-radius: 48px; min-width: 230px; min-height: 210px; }
""" + "\n".join(f"button.ss-colour.{name.lower()}, button.ss-colour.{name.lower()}:hover {{ background: {value}; }}"
                for name, value in COLOURS.items())


def rgba(value: str, alpha: float = 1.0) -> Gdk.RGBA:
    colour = Gdk.RGBA()
    colour.parse(value)
    colour.alpha = alpha
    return colour


def load() -> None:
    """Purple letters need a darker purple on white, or they cannot be read."""
    display, looks = Gdk.Display.get_default(), Adw.StyleManager.get_default()
    provider = Gtk.CssProvider()

    def fill(*_):
        provider.load_from_string(CSS.replace("ACCENT", "#a894ff" if looks.get_dark() else "#5a3fd0"))
    looks.connect("notify::dark", fill)
    fill()
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
    Gtk.IconTheme.get_for_display(display).add_search_path(str(Path(__file__).with_name("icons")))
