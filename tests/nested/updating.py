"""The update check in the running program, against a stand-in for GitHub on this computer: the mark in the window and
the tray menu, What's new as plain text, Skip, the switch, and Update for an own copy (the release page in a pretend browser).

    python3 -B tests/nested/session.py tests/nested/updating.py
"""
import http.server
import json
import os
import sys
import threading
import time

import session
from home import CORNER, RESULTS, check

REPOSITORY = "borexola/ScreenShutter"
NOTES = "Faster saving.\n<b>not bold</b> <a href='https://x.example'>not a link</a>"


class StandIn(http.server.BaseHTTPRequestHandler):
    asked = []
    answer = {"tag_name": "v9.8.7", "draft": False, "prerelease": False, "body": NOTES,
              "html_url": f"https://github.com/{REPOSITORY}/releases/tag/v9.8.7", "assets": []}

    def do_GET(self):
        type(self).asked.append(self.path)
        body = json.dumps(self.answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def main(s):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    import driver as d
    d.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "UpdateActivationEnvironment",
           d.GLib.Variant("(a{ss})", ({"SCREENSHUTTER_UPDATE_TEST": base},)))
    asked = d.OUT / "asked-browser.txt"
    script = d.OUT / "browser.sh"
    script.write_text(f'#!/bin/sh\necho "$1" >> {asked}\n')
    script.chmod(0o755)
    (d.HOME / ".local/share/applications/browser.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName=Browser\nExec={script} %u\nMimeType=x-scheme-handler/https;\n")
    (d.HOME / ".config/mimeapps.list").write_text("[Default Applications]\nx-scheme-handler/https=browser.desktop\n")
    d.install()
    d.open_up()
    d.allow("")
    d.allow(session.APP_ID)
    hands = d.Hands()
    since = time.monotonic()
    d.app("background")
    d.wait_for("update check: newer", since, 30)
    check("asked once, at the stand-in, a moment after the start", StandIn.asked == [f"/repos/{REPOSITORY}/releases/latest"], StandIn.asked)
    entries = d.inside("from screenshutter import menu\nanswer = [e.text for e in menu.entries(update=app.updater.found.version)]")
    check("the tray menu says it", "ScreenShutter 9.8.7 is out" in entries)
    hands.move(1700, 1900)
    d.app()
    time.sleep(2)
    image = d.look(d.OUT / "update-window.png")
    banner = d.inside("answer = [app.window.update_banner.get_revealed(), app.window.update_banner.get_title()]")
    check("the window shows a quiet mark", banner == [True, "ScreenShutter 9.8.7 is out"], banner)
    image.crop((*CORNER, CORNER[0] + 1050, CORNER[1] + 950)).save(d.OUT / "update-banner.png")
    d.inside("app.activate_action('update-show', None)")
    time.sleep(1.5)
    d.look(d.OUT / "update-dialog.png")
    labels = d.inside("answer = []\nfor w in app.get_windows():\n    stack = [w]\n    while stack:\n        x = stack.pop()\n"
                      "        if isinstance(x, Gtk.Label) and x.get_text(): answer.append([x.get_text(), x.get_use_markup()])\n"
                      "        c = x.get_first_child()\n        while c is not None: stack.append(c); c = c.get_next_sibling()")
    check("What's new shows the notes as plain text", [NOTES, False] in labels, [l for l in labels if "Faster" in l[0]])
    hands.click(*d.spot("Update", CORNER))
    time.sleep(2)
    got = asked.read_text().split() if asked.exists() else []
    check("Update, for a copy from install.sh: the release page opens", got == [f"https://github.com/{REPOSITORY}/releases/tag/v9.8.7"], got)
    d.inside("app.activate_action('update-show', None)")
    time.sleep(1.2)
    hands.click(*d.spot("Skip this version", CORNER))
    time.sleep(1)
    remembered = json.loads((d.HOME / ".local/state/screenshutter/updates.json").read_text())
    banner = d.inside("answer = app.window.update_banner.get_revealed()")
    check("Skip this version: the mark is gone and it is remembered", not banner and remembered["skipped"] == "9.8.7", remembered["skipped"])

    # Switched off: not a single request, also after a start.
    d.inside("app.window.updates_row.set_active(False)")
    time.sleep(0.5)
    hands.key("ctrl", "w")
    StandIn.asked.clear()
    d.app("quit")
    (d.HOME / ".local/state/screenshutter/updates.json").unlink()
    since = time.monotonic()
    d.app("background")
    time.sleep(8)
    settings = json.loads((d.HOME / ".config/screenshutter/settings.json").read_text())
    check("switched off: nothing is asked, also after a start", StandIn.asked == [] and settings["check_updates"] is False, StandIn.asked)
    d.inside("app.settings.check_updates = True\napp.updater.switched()")
    d.inside("app.activate_action('update-check', None)")
    time.sleep(2)
    check("on again, Check now asks at once", len(StandIn.asked) == 1, StandIn.asked)
    server.shutdown()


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
