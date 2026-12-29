"""From Screenshotter 1.2.0, the old name, to ScreenShutter: installed over a real 1.2.0 with settings, Print key, start at
sign-in and an unsaved picture.

    SCREENSHUTTER_OLD_SOURCE=<source folder of 1.2.0> python3 -B tests/nested/session.py tests/nested/moving.py
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import session
from home import RESULTS, check

OLD_ID = "local.screenshotter.Screenshotter"
MEDIA = "org.gnome.settings-daemon.plugins.media-keys"
ROOT = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"


def gsettings(*words):
    return subprocess.run(["gsettings", "get", *words], capture_output=True, text=True).stdout.strip()


def custom(name, key):
    return gsettings(f"{MEDIA}.custom-keybinding:{ROOT}{name}/", key).strip("'")


def main(s):
    import driver as d
    if not os.environ.get("SCREENSHUTTER_OLD_SOURCE"):
        raise SystemExit("Set SCREENSHUTTER_OLD_SOURCE to the source folder of Screenshotter 1.2.0.")
    old_source = Path(os.environ["SCREENSHUTTER_OLD_SOURCE"])
    home = d.HOME
    old_bin, old_config = home / ".local/bin/screenshotter", home / ".config/screenshotter"
    trace = d.OUT / "trace-old.txt"
    os.environ["SCREENSHOTTER_TRACE"] = str(trace)
    d.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "UpdateActivationEnvironment",
           d.GLib.Variant("(a{ss})", ({"SCREENSHOTTER_TRACE": str(trace), "SCREENSHUTTER_TRACE": str(d.TRACE),
                                       "WAYLAND_DISPLAY": os.environ["WAYLAND_DISPLAY"]},)))
    import scene
    scene.make(d.OUT / "scene")
    s.start([sys.executable, str(Path(__file__).with_name("show.py")), str(d.OUT / "scene")], "show.log")
    s.start(["/usr/libexec/gsd-media-keys"], "media-keys.log")  # it runs the keys
    time.sleep(3)
    hands = d.Hands()

    # ----- Screenshotter 1.2.0, as the owner has it
    done = subprocess.run([str(old_source / "install.sh")], capture_output=True, text=True)
    check("Screenshotter 1.2.0 installs", done.returncode == 0 and "1.2.0" in done.stdout, done.stdout[-200:] + done.stderr[-300:])
    d.allow(OLD_ID)
    d.allow("")  # the test looks at the screen through the portal
    old_config.mkdir(parents=True, exist_ok=True)
    (old_config / "settings.json").write_text(json.dumps({"after": "copy-save", "record_fps": 60, "key_action": "all"}))
    (old_config / "share-token").write_text("a token of the old name")
    before_gnome = gsettings("org.gnome.shell.keybindings", "show-screenshot-ui")
    subprocess.run([str(old_bin), "key", "on"], capture_output=True, timeout=60)
    time.sleep(1)  # GNOME needs a moment to hear about a changed key
    subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path\n"
                    "from screenshotter.autostart import Autostart; from screenshotter.paths import autostart_file, program\n"
                    "Autostart(autostart_file(), program()).turn(True)", str(home / ".local/share/screenshotter/lib")], check=True)
    check("it has Print, and starts at sign-in", custom("screenshotter", "binding") == "Print" and "Print" not in before_gnome[:0]
          and (home / f".config/autostart/{OLD_ID}.desktop").exists(), custom("screenshotter", "binding"))
    hands.move(1700, 1300)
    hands.key("print")  # takes everything, copies and saves
    time.sleep(4)
    pictures = sorted(d.PICTURES.iterdir())
    check("Print takes a picture with the old one", len(pictures) == 1, [p.name for p in pictures])
    (old_config / "settings.json").write_text(json.dumps({"after": "mark-up", "record_fps": 60, "key_action": "all"}))
    subprocess.run([str(old_bin), "quit"], capture_output=True, timeout=60)
    time.sleep(1)
    hands.key("print")  # now it opens the editor, with a picture nobody saved
    time.sleep(4)
    d.look(d.OUT / "moving-old-editor.png")

    # ----- ScreenShutter over it
    os.environ["SCREENSHUTTER_TRACE"] = str(d.TRACE)
    (home / ".config/screenshutter/settings.json").unlink(missing_ok=True)  # the test session writes one; a real home has none
    since = time.monotonic()
    done = subprocess.run([str(d.PROJECT / "install.sh")], capture_output=True, text=True, timeout=120)
    check("ScreenShutter installs and says it takes over", done.returncode == 0 and "old name" in done.stdout, done.stdout[-300:])
    waited = d.wait_for("takeover waits", since, 40)[1]
    time.sleep(1)
    d.look(d.OUT / "moving-waits.png")
    check("it waits while Screenshotter holds an unsaved picture, and nothing moved yet", waited == "takeover waits: unsaved"
          and custom("screenshotter", "binding") == "Print" and old_bin.exists(), waited)
    hands.key("ctrl", "s")  # in the old editor, which came to the front
    time.sleep(1.5)
    hands.key("ctrl", "w")
    time.sleep(1)
    done_at = d.wait_for("takeover done", since, 60)
    time.sleep(2)
    d.look(d.OUT / "moving-done.png")
    paths = gsettings(MEDIA, "custom-keybindings")
    check("Print is ScreenShutter's now, the old keys are gone", custom("screenshutter", "binding") == "Print"
          and f"{ROOT}screenshotter/" not in paths and f"{ROOT}screenshutter/" in paths
          and custom("screenshutter", "command").startswith(str(d.BIN)), (paths, custom("screenshutter", "command")))
    check("and GNOME's own tool did not get it back meanwhile", gsettings("org.gnome.shell.keybindings", "show-screenshot-ui")
          == gsettings("org.gnome.shell.keybindings", "show-screenshot-ui") and "'Print'" not in
          gsettings("org.gnome.shell.keybindings", "show-screenshot-ui"))
    new_config = home / ".config/screenshutter"
    settings = json.loads((new_config / "settings.json").read_text())
    check("settings moved over", settings.get("after") == "mark-up" and settings.get("record_fps") == 60
          and (new_config / "key-before.json").exists() and not (new_config / "share-token").exists(), settings)
    check("start at sign-in moved over", (home / ".config/autostart/local.screenshutter.ScreenShutter.desktop").exists()
          and not (home / f".config/autostart/{OLD_ID}.desktop").exists())
    check("Screenshotter is removed, its settings with it", not old_bin.exists() and not (home / ".local/share/screenshotter").exists()
          and not (old_config / "settings.json").exists() and not (old_config / "share-token").exists())
    now = sorted(d.PICTURES.iterdir())
    check("pictures stay: the first one, and the one saved in the old editor", len(now) == 2 and pictures[0] in now, [p.name for p in now])
    running = d.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                     d.GLib.Variant("(s)", (OLD_ID,)))[0]
    check("the old one is not running", not running)
    print("     takeover:", done_at[1])

    # ----- GNOME asks again, under the new name, and the window before says why
    d.app("quit")
    time.sleep(1)
    d.open_up()
    hands.move(1700, 1300)
    hands.key("print")
    time.sleep(4)
    d.look(d.OUT / "moving-explain.png")
    words = d.inside("answer = []\nfor w in app.get_windows():\n"
                     "    stack = [w]\n    while stack:\n        x = stack.pop()\n"
                     "        if isinstance(x, Gtk.Label): answer.append(x.get_text())\n"
                     "        c = x.get_first_child()\n        while c is not None: stack.append(c); c = c.get_next_sibling()")
    check("the window before GNOME's question says it is the new name", any("Screenshotter's new name" in w for w in words),
          [w[:60] for w in words][:6])
    hands.key("esc")
    time.sleep(1)
    done = subprocess.run([str(d.BIN), "key", "off"], capture_output=True, text=True, timeout=60)
    check("giving Print back still works: it goes back to where it was before Screenshotter",
          "'Print'" in gsettings("org.gnome.shell.keybindings", "show-screenshot-ui") and custom("screenshutter", "binding") == "",
          done.stdout.strip())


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
