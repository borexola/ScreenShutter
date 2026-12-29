"""Taking over Print Screen from another program and giving it back, with GNOME's own key service; then uninstalling.

    python3 -B tests/nested/session.py tests/nested/keys.py
"""
import subprocess
import sys
import time

import home
import session
from gi.repository import Gio

RESULTS = []
ROOT = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"


def check(name, right, detail=""):
    RESULTS.append(bool(right))
    print(f"{'ok  ' if right else 'FAIL'} {name}{'   ' + str(detail) if detail != '' else ''}", flush=True)


def dump():
    """Everything about keys. (GNOME itself also notes under notifications which programs have ever shown one.)"""
    parts = ("/org/gnome/settings-daemon/", "/org/gnome/shell/keybindings/", "/org/gnome/desktop/wm/", "/org/gnome/mutter/")
    return "\n".join(subprocess.run(["dconf", "dump", part], capture_output=True, text=True).stdout for part in parts)


def main(s):
    import driver as d
    marker = d.OUT / "other-program"
    custom = {"flameshot": ("Flameshot", f"touch {marker}", "Print"), "resources": ("Resources", "true", "<Control><Shift>Escape"),
              "brightness-up": ("Brightness up", "true", "XF86MonBrightnessUp")}
    for name, (title, command, key) in custom.items():
        item = Gio.Settings.new_with_path(SCHEMA + ".custom-keybinding", ROOT + name + "/")
        item.set_string("name", title), item.set_string("command", command), item.set_string("binding", key)
    Gio.Settings.new(SCHEMA).set_strv("custom-keybindings", [ROOT + name + "/" for name in custom])
    Gio.Settings.new("org.gnome.shell.keybindings").set_strv("show-screenshot-ui", ["<Super>Print"])
    Gio.Settings.sync()
    before = dump()
    files = sorted(str(p) for p in d.HOME.rglob("*") if p.is_file() and ".cache" not in p.relative_to(d.HOME).parts)
    d.install()
    check("installing changes no key", dump() == before)
    d.allow("")
    d.allow(session.APP_ID)
    s.start([sys.executable, __file__.replace("keys.py", "show.py"), "pattern"], "show.log")
    s.start(["/usr/libexec/gsd-media-keys"], "media-keys.log")
    time.sleep(3)
    hands = d.Hands()

    def press():
        marker.unlink(missing_ok=True)
        since = time.monotonic()
        hands.key("print")
        time.sleep(2.5)
        ours = any(event == "overlay" for when, event in d.events() if when > since)
        if ours:
            hands.key("esc")
            time.sleep(0.8)
        return marker.exists(), ours

    print(d.app("key").strip())
    check("before: Print opens the other program", press() == (True, False))
    print(d.app("key", "on").strip())
    time.sleep(1)  # GNOME needs a moment to hear about a changed key
    check("switched on: Print opens ScreenShutter, and only that", press() == (False, True))
    time.sleep(1)
    since = time.monotonic()
    hands.key("print")
    print(f"     from the key to the overlay: {d.wait_for('overlay', since)[0] - since:.2f} s")
    time.sleep(0.4)
    hands.key("1")
    check("the frozen screen has the keyboard at once (key 1 takes monitor 1)", "3440x1440" in d.wait_for("picked", since)[1])
    d.wait_for("saved", since)
    # The second key, chosen in the window: the same area again.
    time.sleep(1)
    since = time.monotonic()
    d.app("area")
    d.wait_for("overlay", since)
    time.sleep(0.4)
    hands.drag((500, 900), (776, 1110))
    d.wait_for("saved", since)
    time.sleep(1)
    d.app()
    time.sleep(2)
    hands.click(*home.place("settings"))
    time.sleep(1)
    hands.click(home.CORNER[0] + 747, home.CORNER[1] + 334)
    time.sleep(1)
    hands.key("ctrl", "shift", "s")
    time.sleep(1)
    print(d.app("key").strip())
    hands.key("ctrl", "w")
    time.sleep(1)
    from PIL import Image
    since = time.monotonic()
    hands.key("ctrl", "shift", "s")
    path = d.wait_for("saved", since)[1].partition(" ")[2]
    check("a second key takes the same area again at once", Image.open(path).size == (277, 211)
          and not any(event == "overlay" for when, event in d.events() if when > since), path)
    time.sleep(1)
    check("and Print still opens ScreenShutter", press() == (False, True))
    print(d.app("key", "off").strip())
    time.sleep(1)
    check("switched off: every setting is exactly as before", dump() == before)
    check("and Print opens the other program again", press() == (True, False))
    d.app("key", "on")
    time.sleep(1)
    removed = subprocess.run([str(d.HOME / ".local/share/screenshutter/uninstall.sh"), "--settings"], capture_output=True, text=True)
    print(removed.stdout.strip(), removed.stderr.strip())
    time.sleep(1)
    check("uninstalling gives the key back", dump() == before and press() == (True, False))
    left = [p for p in sorted(str(p) for p in d.HOME.rglob("*") if p.is_file() and ".cache" not in p.relative_to(d.HOME).parts)
            if p not in files]  # the test home itself may lie under ~/.cache
    left = [p[len(str(d.HOME)) + 1:] for p in left]
    left = [p for p in left if not p.startswith((".local/share/gnome-shell/", ".local/share/flatpak/", ".local/state/wireplumber/",
                                                 ".local/share/gvfs-metadata/"))]  # GNOME's, also with 1.2.0
    check("only the shots are left behind", len(left) == 3 and all(p.endswith(".png") for p in left), left)
    check("the background program has ended", not d.app_running())


with session.Session() as running:
    try:
        main(running)
    except Exception:
        import traceback
        traceback.print_exc(file=sys.stdout)
        RESULTS.append(False)
print(f"{RESULTS.count(True)} of {len(RESULTS)} right")
sys.exit(0 if all(RESULTS) else 1)
