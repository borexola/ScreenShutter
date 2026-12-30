"""Copy every screenshot (1.3.1): each shot is on the clipboard at once, pasted by another program, also with Mark up,
after Mark up is closed without saving, and from the tray. The picture still counts as unsaved.

    python3 -B tests/nested/session.py tests/nested/copying.py
"""
import io
import subprocess
import sys
import time

import home
import more
from PIL import Image

check = home.check
WHOLE = 0, 0, 4880, 2560


class Test(more.Test):
    def pasted(self):
        data = self.paste("picture")
        return Image.open(io.BytesIO(data)).convert("RGB") if data else None

    def seen(self, image, box=WHOLE):
        """For the record: what was pasted, against what was on the screen."""
        if image is None:
            return "nothing pasted"
        from PIL import ImageChops
        want = self.whole.crop(box)
        return f"{image.size}, differs in {ImageChops.difference(image, want).getbbox() if image.size == want.size else 'size'}"

    def same(self, image, box=WHOLE):
        return image is not None and image.size == (box[2] - box[0], box[3] - box[1]) and \
            image.tobytes() == self.whole.crop(box).tobytes()

    def editors(self, code):
        return self.d.inside("from screenshutter.editor import Editor\n"
                             f"answer = [{code} for w in app.get_windows() if isinstance(w, Editor)]")

    def shot(self, *words, wanted="copy first", by=None):
        since = time.monotonic()
        (by or self.d.app)(*words)
        found = self.d.wait_for(wanted, since, 20)
        return since, found

    def run(self):
        d, hands = self.d, self.hands
        self.settings(after="mark-up")  # an older settings file: nothing about the switch, so it is on
        d.app("background")
        time.sleep(1.5)
        hands.move(1700, 1900)

        since, found = self.shot("all")  # what the Print key or a command does: no window of ours has the focus
        picked, opened = d.wait_for("picked", since)[0], d.wait_for("editor", since)[0]
        image = self.pasted()
        check("Mark up: another program pastes the shot at once", found[1] == "copy first True" and self.same(image),
              f"{found[1]}, {image.size if image else None}, editor {1000 * (opened - picked):.0f} ms after the shot")
        quit_ = subprocess.run([str(d.BIN), "quit"], capture_output=True, text=True, timeout=30)
        check("and it is still unsaved: quit says no", quit_.returncode == 1 and self.editors("w.history.unsaved") == [True],
              quit_.stdout.strip())
        hands.key("ctrl", "w")
        time.sleep(0.8)
        asked = d.inside("answer = [type(w.get_visible_dialog()).__name__ for w in app.get_windows() if hasattr(w, 'get_visible_dialog') "
                         "and w.get_visible_dialog()]")
        check("closing Mark up still asks", asked == ["AlertDialog"], asked)
        # What a click on Throw away does: the dialog closes, then it answers
        self.d.inside("from screenshutter.editor import Editor\n"
                      "for w in app.get_windows():\n"
                      "    if isinstance(w, Editor) and w.get_visible_dialog():\n"
                      "        found = w.get_visible_dialog(); found.force_close(); found.emit('response', 'discard')\n"
                      "answer = True")
        time.sleep(1)
        image = self.pasted()
        check("closed without saving: the shot is still on the clipboard", not [v for v in self.editors("w.get_visible()") if v]
              and self.same(image), self.seen(image))

        hands.move(1700, 1300)  # Mark up opens on the monitor with the pointer
        since, _found = self.shot("monitor", "1")
        time.sleep(0.5)
        hands.key("x")  # Hide
        hands.drag((900, 1000), (1300, 1200), steps=4)
        time.sleep(1)
        image = self.pasted()
        check("a Hide takes the plain picture off the clipboard", image is None, self.seen(image, (0, 577, 3440, 2017)))
        self.editors("(w.history.keep(), w.close())")
        time.sleep(0.8)

        since, _found = self.shot("monitor", "1")
        time.sleep(0.5)
        hands.key("x")
        other = subprocess.Popen([sys.executable, more.TESTS + "/copyother.py", "copied by another program"],
                                 stdout=subprocess.PIPE, text=True)
        ready = other.stdout.readline().strip()
        time.sleep(0.3)
        hands.key("c")
        told = other.stdout.readline().strip() if ready == "ready" else ready
        time.sleep(0.5)
        before = self.paste("text")  # it really is on the clipboard now
        hands.drag((900, 1000), (1300, 1200), steps=4)  # the click gives Mark up the focus back
        time.sleep(1)
        text = self.paste("text")
        check("but another program's copy in between is left alone", told == "copied" and before == text and text == "copied by another program"
              and len(self.editors("w.hides()")) == 1, (told, before, text, self.events(since)[-3:]))
        other.kill()
        self.editors("(w.history.keep(), w.close())")
        time.sleep(0.8)

        since, _found = self.shot("monitor", "1")
        time.sleep(0.5)
        hands.key("a")
        hands.drag((900, 1000), (1300, 1200), steps=4)
        hands.key("ctrl", "c")
        time.sleep(1.2)
        marked = self.pasted()
        first = (0, 577, 3440, 2017)  # monitor 1 in the scene
        check("Copy in Mark up puts the marked one over it", marked is not None and marked.size == (3440, 1440)
              and not self.same(marked, first), self.seen(marked, first))
        plain = (3440, 0, 4880, 2560)
        hands.key("ctrl", "w")  # copied, so it does not ask
        time.sleep(0.8)
        check("and closing it then does not ask", not [v for v in self.editors("w.get_visible()") if v])
        self.editors("(w.history.keep(), w.close())")
        hands.move(1700, 1900)
        time.sleep(0.5)

        d.app()
        time.sleep(1.5)
        d.inside("answer = app.minimize()")
        time.sleep(0.8)
        since, found = self.shot("all", by=lambda what: d.inside(f"app.from_tray({what!r})"))
        image = self.pasted()
        check("from the tray, with the window in the tray: pasted too", found[1] == "copy first True" and self.same(image),
              f"{found[1]}, {self.seen(image)}")
        self.editors("(w.history.keep(), w.close())")
        time.sleep(0.8)

        d.app()
        time.sleep(1.5)
        row = ("row = app.window.after_row\nrow.set_selected(row.values.index({!r}))\n"
               "answer = [app.window.copy_row.get_sensitive(), app.window.copy_row.get_subtitle()]")
        found = [d.inside(row.format(after)) for after in ("copy", "copy-save", "mark-up")]
        check("the switch is greyed out where the choice copies anyway, at once", found == [
            [False, "Already copied by the choice above"]] * 2 + [[True, "It is on the clipboard at once, ready to paste"]], found)
        hands.key("ctrl", "w")
        time.sleep(0.8)

        self.settings(after="mark-up", copy_always=False)  # 1.3.0 as it was
        d.app("background")
        time.sleep(1.5)
        since = time.monotonic()
        d.app("monitor", "2")
        d.wait_for("editor", since)
        time.sleep(2)
        events = self.events(since)
        check("switched off: Mark up copies nothing by itself", not [e for e in events if e.startswith("copy")], events)
        self.editors("(w.history.keep(), w.close())")
        time.sleep(0.5)

        for after in ("copy-save", "save"):
            self.settings(after=after)
            d.app("background")
            time.sleep(1.5)
            since = time.monotonic()
            d.app("monitor", "2")
            d.wait_for("saved", since)
            time.sleep(1)
            events = self.events(since)
            check(f"{after}: copied once, one message", [e for e in events if e.startswith("copied")] == ["copied True"]
                  and "copy first" not in " ".join(events) and self.same(self.pasted(), plain), events)

        subprocess.run([str(d.BIN), "quit"], capture_output=True, timeout=30)
        time.sleep(1.5)
        image = self.pasted()
        # Wayland: the program that copied serves the paste. Only told here, it is how GNOME works.
        print(f"     after quit (program {'still running' if d.app_running() else 'ended'}): "
              f"{'the picture is still there' if self.same(image, plain) else 'the clipboard is empty'}", flush=True)


if __name__ == "__main__":
    import sys

    import session
    with session.Session() as running:
        try:
            Test(running).run()
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stdout)
            home.RESULTS.append(False)
    print(f"{home.RESULTS.count(True)} of {len(home.RESULTS)} right")
