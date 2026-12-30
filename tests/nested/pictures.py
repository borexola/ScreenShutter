"""Takes the pictures in docs/, in the private session with a made-up desktop.

    SCREENSHUTTER_DOCS=<folder> python3 -B tests/nested/session.py tests/nested/pictures.py
"""
import os
import sys
import time
from pathlib import Path

import session

TESTS = str(Path(__file__).resolve().parent)
sys.path.append(str(Path(TESTS).parent))
TARGET = Path(os.environ.get("SCREENSHUTTER_DOCS") or session.ROOT / "out/docs")


def main(s):
    import driver as d
    import home
    import marking
    import qr
    import scene
    import traying
    from gi.repository import Gio
    from PIL import Image

    def theme(name):
        settings = Gio.Settings.new("org.gnome.desktop.interface")
        settings.set_string("color-scheme", name)
        Gio.Settings.sync()
        time.sleep(1.5)

    def keep(name, box=None, size=1.0):
        image = d.look().convert("RGB")
        if box:
            image = image.crop((box[0], box[1], box[0] + box[2], box[1] + box[3]))
        if size != 1:
            image = image.resize((round(image.width * size), round(image.height * size)))
        image.save(TARGET / f"{name}.png", optimize=True)
        print("picture", name, image.size, flush=True)

    def menu():
        since = time.monotonic()
        d.look(d.OUT / "before-menu.png")
        hands.click(*traying.ICON, "right")
        d.wait_for("menu opened", since, 5)
        time.sleep(0.6)

    TARGET.mkdir(parents=True, exist_ok=True)
    Gio.Settings.new("org.gnome.desktop.wm.preferences").set_string("button-layout", ":minimize,maximize,close")
    Gio.Settings.sync()
    d.install()
    d.open_up()  # for the choice under Settings, before the settings pictures
    d.allow("")
    d.allow(session.APP_ID)
    scene.make(d.OUT / "scene")
    page = Image.open(d.OUT / "scene/2.png").convert("RGB")  # with a QR code at the foot of the article
    page.paste(qr.picture(qr.ADDRESS, 6), (600, 2000))
    page.save(d.OUT / "scene/2.png")
    show = s.start([sys.executable, TESTS + "/show.py", str(d.OUT / "scene")], "show.log")
    time.sleep(3)
    hands = d.Hands()
    window = (1195, 840, 1050, 950)

    # The recording permission first, so that there is a video under "Recent".
    hands.move(1700, 1000)
    d.app("record", "monitor", "2")
    time.sleep(9)
    keep("first-recording-1", (1320, 1000, 800, 620))
    hands.key("enter")
    time.sleep(3)
    since = time.monotonic()
    for place in ((1640, 1384), (1909, 1378)):
        hands.click(*place)
        time.sleep(0.4)
    keep("first-recording-2", (1320, 1000, 800, 620))
    hands.click(2005, 1085)
    d.wait_for("recorder countdown", since)
    time.sleep(0.7)
    keep("countdown", size=0.5)
    d.wait_for("recorder recording", since)
    time.sleep(1)
    d.app()  # the main window shows the state
    time.sleep(2.2)
    keep("recording", window)
    show.terminate()  # its windows cover the top bar
    time.sleep(1.5)
    keep("recording-top-bar", (2640, 577, 800, 200))
    menu()
    keep("tray-menu-recording", (2840, 577, 600, 510))
    hands.click(3240, 577 + traying.ENTRIES["record"])  # Stop and save is in the second place now
    d.wait_for("recorded", since)
    show = s.start([sys.executable, TESTS + "/show.py", str(d.OUT / "scene")], "show.log")
    time.sleep(6)
    for what in (("monitor", "1"), ("monitor", "2"), ("all",)):
        since = time.monotonic()
        d.app(*what)
        d.wait_for("saved", since)
        time.sleep(1)
    since = time.monotonic()
    d.app("area")
    d.wait_for("overlay", since)
    time.sleep(0.5)
    keep("overlay", size=0.5)
    hands.drag((2300, 1100), (3000, 1500), (3700, 1800), release=False)
    time.sleep(0.4)
    keep("overlay-drag", size=0.5)
    hands.button("left", False)
    d.wait_for("saved", since)
    time.sleep(1)
    since = time.monotonic()
    d.app("area")
    d.wait_for("overlay", since)
    time.sleep(0.5)
    hands.move(2310, 1117)
    hands.button("left", True)
    hands.move(2800, 1500)
    hands.move(3279, 1856)
    hands.hold("ctrl", True)
    hands.button("left", False)
    hands.hold("ctrl", False)
    time.sleep(0.5)
    keep("overlay-adjust", (1560, 1090, 1880, 927), 0.6)
    hands.key("esc"), hands.key("esc")
    time.sleep(1)
    since = time.monotonic()
    d.app("text")
    d.wait_for("overlay", since)
    time.sleep(0.5)
    keep("overlay-text", size=0.5)
    hands.drag((4020, 1980), (4320, 2280))
    d.wait_for("read", since)
    time.sleep(1.5)
    keep("code", (3760, 1060, 800, 460))
    hands.key("esc")
    time.sleep(1)
    since = time.monotonic()
    d.app("ruler")
    d.wait_for("overlay", since)
    time.sleep(0.4)
    hands.drag((566, 1770), (1684, 1328), release=False)
    time.sleep(0.4)
    keep("ruler", size=0.5)
    keep("ruler-close", (1060, 1200, 900, 420))
    hands.button("left", False)
    hands.key("esc")
    hands.key("esc")
    time.sleep(1)
    hands.move(1700, 1900)
    d.app()
    time.sleep(2.5)
    keep("main-dark", window)
    hands.click(*home.place(3))
    time.sleep(0.5)
    keep("main-timer", (1195, 1085, 1050, 80))
    hands.click(*home.place(0))
    time.sleep(0.5)
    theme("prefer-light")
    keep("main-light", window)
    hands.click(*home.place("recent"))  # the newest of the recent pictures, then the one before it
    time.sleep(1)
    hands.key("right")
    time.sleep(1)
    keep("recent-light", window)
    theme("prefer-dark")
    keep("recent-dark", window)
    for _ in range(3):
        hands.key("right")
        time.sleep(1)
    since = time.monotonic()
    hands.key("space")
    d.wait_for("viewer playing", since)
    time.sleep(0.7)
    hands.key("space")
    time.sleep(0.5)
    keep("recent-video", window)
    hands.key("esc")
    time.sleep(1)
    theme("prefer-light")
    hands.click(*home.place("settings"))
    time.sleep(1.5)
    # The case the switch "Copy every screenshot" is for; with Copy it the switch is greyed out
    choose = "row = app.window.after_row\nanswer = row.values[row.get_selected()]\nrow.set_selected(row.values.index({!r}))"
    before = d.inside(choose.format("mark-up"))
    time.sleep(0.8)
    keep("settings-light", window)
    theme("prefer-dark")
    keep("settings-dark", window)
    hands.click(1782, 940)  # an empty place, then down to the settings for recording
    hands.scroll(40)
    time.sleep(0.8)
    keep("recording-options", window)
    d.inside(choose.format(before))  # what the pictures after these need

    # The editor with every kind of mark.
    left, top, width, height = 2310, 1117, 970, 740
    hands.key("ctrl", "w")
    time.sleep(0.5)
    since = time.monotonic()
    d.app("area")
    d.wait_for("overlay", since)
    time.sleep(0.3)
    hands.drag((left, top), (left + width - 1, top + height - 1))
    path = d.wait_for("saved", since)[1].partition(" ")[2]
    d.activate("mark-up")
    d.wait_for("editor", since)
    time.sleep(1.5)
    place = marking.find(d.look().convert("RGB"), Image.open(path).convert("RGB"), (left, top))
    marking.draw(hands, lambda x, y: (place[0] + x, place[1] + y))
    box = (place[0] - 80, place[1] - 170, width + 160, height + 300)
    hands.click(place[0] + 300, place[1] + 204)  # the box
    time.sleep(1.2)
    keep("editor-dark", box)
    keep("editor-change", (place[0] - 20, place[1] + 120, 760, 260))
    hands.click(place[0] + 300, place[1] + 204, "right")
    time.sleep(0.6)
    keep("editor-menu", (place[0] - 20, place[1] + 120, 760, 420))
    hands.key("esc")
    time.sleep(0.5)
    theme("prefer-light")
    keep("editor-light", box)
    theme("prefer-dark")

    # The message after a shot, as GNOME shows it.
    show.terminate()  # GNOME shows no messages over a window that fills the monitor
    time.sleep(1.5)
    menu()
    keep("tray-menu", (2840, 577, 600, 460))
    hands.key("esc")
    time.sleep(0.5)
    Gio.Settings.new("org.gnome.desktop.notifications").set_boolean("show-banners", True)
    Gio.Settings.sync()
    time.sleep(1)
    hands.move(1700, 1900)
    since = time.monotonic()
    d.app("monitor", "2")
    d.wait_for("saved", since)
    time.sleep(1.5)
    keep("message", (1320, 577, 800, 260))
    hands.move(1720, 660)
    time.sleep(1)
    keep("message-open", (1320, 577, 800, 260))
    hands.move(1700, 1900)
    time.sleep(6)
    d.app()
    time.sleep(2)
    since = time.monotonic()
    d.app("text")
    d.wait_for("overlay", since)
    time.sleep(0.5)
    hands.drag((1838, 1328), (2080, 1378))  # two lines of the window
    d.wait_for("text copied", since)
    time.sleep(1.2)
    keep("message-text", (1320, 577, 800, 260))


if __name__ == "__main__":
    with session.Session() as running:
        main(running)
