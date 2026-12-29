"""Recent in the main window: one sideways row of the newest 12, the wheel, focus, and Move to Bin on each card.

    python3 -B tests/nested/session.py tests/nested/recentrow.py
Pictures of the window go to out/recent-*.png."""
import os
import subprocess
import sys
import time

import session
from home import CORNER, RESULTS, check
from PIL import Image, ImageDraw

COLOURS = ["#2f6f73", "#c2553d", "#e0b04a", "#5b4bb7", "#3d8f5a", "#b8486f", "#4a7fc2", "#8a6d3b"]

# Draws the window into a file as it is now, hover and focus included.
SHOT = """
paintable = Gtk.WidgetPaintable.new(app.window)
width, height = app.window.get_width(), app.window.get_height()
snap = Gtk.Snapshot()
paintable.snapshot(snap, width, height)
app.window.get_renderer().render_texture(snap.to_node(), None).save_to_png(FILE)
answer = [width, height]
"""

STATE = """
row, box = app.window.recent_row, app.window.recent
cards, place = [], box.get_first_child()
while place is not None:
    cards.append(place)
    place = place.get_next_sibling()
along = row.get_hadjustment()
answer = {"shown": row.get_visible(), "nothing": app.window.nothing.get_visible(), "names": [c.card.item.path.name for c in cards],
          "value": along.get_value(), "upper": along.get_upper(), "page": along.get_page_size(), "height": row.get_height(),
          "card": cards[0].get_height() if cards else 0, "bar": row.get_hscrollbar().get_visible() if cards else False,
          "opacity": [c.away.get_opacity() for c in cards], "width": app.window.recent_row.get_width(),
          "view": row.get_child().get_height(), "thick": row.get_hscrollbar().get_height()}
outer = row.get_parent()
while outer is not None and not isinstance(outer, Gtk.ScrolledWindow):
    outer = outer.get_parent()
answer["page_value"] = outer.get_vadjustment().get_value() if outer else -1
"""


def make(folder, count, start=0):
    """Made-up pictures, each a little newer than the one before."""
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(start, start + count):
        image = Image.new("RGB", (960, 540), COLOURS[n % len(COLOURS)])
        draw = ImageDraw.Draw(image)
        draw.rectangle((60, 60, 900, 140), fill="#f4f1ea")
        draw.rectangle((60, 200, 420 + (n * 37) % 400, 480), fill="#f4f1ea")
        draw.text((80, 85), f"Made-up picture {n + 1}", fill="#222222")
        path = folder / f"Screenshot 2026-12-29 10-{n // 60:02}-{n % 60:02}.png"
        image.save(path)
        os.utime(path, (1_800_000_000 + n, 1_800_000_000 + n))


def main(s):
    import driver as d
    d.install()
    d.open_up()
    d.allow("")
    d.allow(session.APP_ID)
    hands = d.Hands()
    hands.move(1700, 1900)
    d.app()
    time.sleep(2)
    out = d.OUT

    def state():
        return d.inside(STATE)

    def shot(name):
        d.inside(SHOT.replace("FILE", repr(str(out / f"recent-{name}.png"))))
        return out / f"recent-{name}.png"

    def size(width, height):
        d.inside(f"app.window.set_default_size({width}, {height})")
        time.sleep(1.2)

    def fill():
        d.inside("app.window.recent_shown = None\napp.window.fill_recent()")
        time.sleep(1.5)

    size(1600, 980)  # a body of 1040 px, as on the owner's screen
    fill()
    now = state()
    check("nothing yet: the words, and no row", now["nothing"] and not now["shown"], now)
    shot("0")

    make(d.PICTURES, 3)
    fill()
    now = state()
    check("3 pictures: one row, newest on the left, nothing to scroll", now["shown"] and not now["nothing"]
          and now["names"][0].endswith("10-00-02.png") and len(now["names"]) == 3 and now["upper"] <= now["page"] + 1, now["names"])
    check("the row is as wide as on the owner's screen: 1040 less the margins", now["width"] == 992, now["width"])
    three_high = now["height"]
    shot("3")

    make(d.PICTURES, 9, 3)
    fill()
    height_at_once = state()["height"]
    time.sleep(2)  # the small pictures are made by now
    now = state()
    check("12 pictures: one row, one card high, about 4 to see, a scrollbar shows there is more",
          len(now["names"]) == 12 and now["height"] < 2 * now["card"] and now["bar"] and 3.5 <= now["page"] / 238 <= 4.6
          and now["view"] >= now["card"], {k: now[k] for k in ("height", "card", "view", "thick", "bar", "page", "width")})
    check("no jump when the small pictures come, nor from 3 to 12", now["height"] == height_at_once == three_high,
          (three_high, height_at_once, now["height"]))
    shot("12")

    make(d.PICTURES, 18, 12)
    fill()
    now = state()
    newest = [f"Screenshot 2026-12-29 10-00-{n:02}.png" for n in range(29, 17, -1)]
    check("30 in the folder: the newest 12 only", now["names"] == newest, now["names"][:3])
    shot("30")

    # ----- the wheel, Shift and the wheel, focus
    def where(index=0, part="away"):
        """The middle of a card's bin, or of the card, on the screen."""
        x, y = d.inside(f"place = app.window.recent.get_first_child()\nfor _ in range({index}): place = place.get_next_sibling()\n"
                        f"widget = place.{part}\nok, box = widget.compute_bounds(app.window)\nshift = app.window.get_surface_transform()\n"
                        "answer = [box.origin.x + box.size.width / 2 + shift[0], box.origin.y + box.size.height / 2 + shift[1]]")
        return round(CORNER[0] + x), round(CORNER[1] + y)
    first_bin, first_card = where(), where(0, "card")
    over_row = first_card[0] + 200, first_card[1]
    hands.move(*over_row)
    time.sleep(0.4)
    hands.scroll(3)
    time.sleep(0.6)
    now = state()
    check("a mouse wheel over the row scrolls it sideways, and the page stays", now["value"] > 50 and now["page_value"] == 0,
          (now["value"], now["page_value"]))
    d.inside("app.window.recent_row.get_hadjustment().set_value(0)")
    hands.hold("shift", True)
    hands.scroll(3)
    hands.hold("shift", False)
    time.sleep(0.6)
    check("Shift and the wheel scroll it sideways too", state()["value"] > 50, state()["value"])
    d.inside("app.window.recent_row.get_hadjustment().set_value(0)\nbox = app.window.recent\n"
             "place = box.get_first_child()\nfor _ in range(10): place = place.get_next_sibling()\nplace.card.grab_focus()\n"
             "app.window.recent_row.get_hadjustment().set_value(0)")
    time.sleep(0.3)
    hands.key("tab")
    time.sleep(0.8)
    now = state()
    check("Tab to the last card brings it into view", now["value"] + now["page"] >= now["upper"] - 2, (now["value"], now["page"], now["upper"]))
    d.inside("app.window.recent_row.get_hadjustment().set_value(0)\napp.window.set_focus(None)")
    shot("focus-none")

    # ----- Move to Bin
    hands.move(1700, 1900)
    time.sleep(0.5)
    check("the bin is hidden without hover or focus", state()["opacity"][0] == 0, state()["opacity"][:2])
    hands.move(first_card[0] - 40, first_card[1] + 10)  # over the first card, not on the bin
    time.sleep(0.6)
    check("hover shows it, on that card only", state()["opacity"][:2] == [1, 0], state()["opacity"][:2])
    d.look(out / "recent-hover-screen.png").crop((CORNER[0], CORNER[1], CORNER[0] + 1200, CORNER[1] + 1030)).save(out / "recent-hover-screen.png")
    shot("hover")
    tip = d.inside("from gi.repository import Gtk as G\nb = app.window.recent.get_first_child().away\n"
                   "answer = [b.get_tooltip_text(), b.get_icon_name(), b.get_focusable()]")
    check("its tip and icon", tip == ["Move to Bin", "user-trash-symbolic", False], tip)

    trash = d.HOME / ".local/share/Trash/files"
    before = len(list(trash.iterdir())) if trash.is_dir() else 0
    hands.click(*first_bin)
    hands.click(*first_bin)  # a quick second click
    time.sleep(1.5)
    now = state()
    gone = d.PICTURES / newest[0]
    binned = list(trash.iterdir()) if trash.is_dir() else []
    viewer = d.inside("answer = app.window.viewer is not None")
    check("a click moves only that one into the Bin, also with two quick clicks, and does not open it",
          not gone.exists() and len(binned) == before + 1 and not viewer, ([p.name for p in binned], viewer))
    check("the row fills up from the next newest: still 12", now["names"] == newest[1:] + ["Screenshot 2026-12-29 10-00-17.png"],
          now["names"][-2:])
    try:
        said = bool(d.spot("Moved to Bin", CORNER)) and bool(d.spot("Undo", CORNER))
    except LookupError:
        said = False
    check("it says “Moved to Bin”, with Undo", said)
    shot("binned")
    d.look(out / "recent-binned-screen.png")
    hands.click(*d.spot("Undo", CORNER))
    time.sleep(1.5)
    check("Undo brings it back, and it is first again", gone.exists() and state()["names"][0] == newest[0], state()["names"][:2])

    # The picture is open for marking up: it says so and moves nothing.
    d.inside(f"from pathlib import Path\napp.open_picture(Path({str(gone)!r}))")
    time.sleep(2.5)
    d.inside("app.window.present()")
    time.sleep(1)
    d.inside("app.window.bin_recent(app.window.recent.get_first_child().card.item, app.window.recent.get_first_child().away)")
    time.sleep(1)
    check("not while it is open for marking up", gone.exists())
    d.inside("from screenshutter.editor import Editor\nfor w in app.get_windows():\n    if isinstance(w, Editor): w.destroy()")
    time.sleep(1)

    # Delete on a card that has the focus
    hands.move(1700, 1900)
    d.inside("app.window.recent.get_first_child().card.grab_focus()")
    time.sleep(0.4)
    check("focus shows the bin", state()["opacity"][0] == 1, state()["opacity"][:2])
    hands.key("delete")
    time.sleep(1.5)
    check("Delete on a card with the focus moves it into the Bin", not gone.exists() and len(list(trash.iterdir())) == before + 1)

    # A recording, the same way
    videos = d.HOME / "Videos/Recordings"
    videos.mkdir(parents=True, exist_ok=True)
    video = videos / "Recording 2026-12-29 11-00-00.mp4"
    made = subprocess.run(["gst-launch-1.0", "-q", "-e", "videotestsrc", "num-buffers=20", "!", "video/x-raw,width=320,height=180",
                           "!", "openh264enc", "!", "h264parse", "!", "mp4mux", "!", "filesink", f"location={video}"],
                          capture_output=True, timeout=60)
    os.utime(video, (1_900_000_000, 1_900_000_000))
    fill()
    now = state()
    check("a recording is first in the row", made.returncode == 0 and now["names"][0] == video.name, now["names"][:1])
    hands.move(first_card[0] - 40, first_card[1] + 10)
    time.sleep(0.6)
    hands.click(*first_bin)
    time.sleep(1.5)
    check("and goes into the Bin the same way", not video.exists() and any(p.name == video.name for p in trash.iterdir()))

    # Narrow
    size(480, 980)
    fill()
    now = state()
    check("narrow: still one row, one card high, the whole card to see, and it scrolls", now["height"] < 2 * now["card"]
          and now["upper"] > now["page"] and now["view"] >= now["card"], {k: now[k] for k in ("height", "card", "view", "page")})
    d.inside("app.window.toasts.dismiss_all()\nouter = app.window.recent_row.get_parent()\n"
             "while not isinstance(outer, Gtk.ScrolledWindow): outer = outer.get_parent()\n"
             "along = outer.get_vadjustment()\nalong.set_value(along.get_upper())")
    time.sleep(0.8)
    shot("narrow-12")


if __name__ == "__main__":
    with session.Session() as running:
        try:
            main(running)
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            RESULTS.append(False)
    print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
    sys.exit(0 if all(RESULTS) else 1)
