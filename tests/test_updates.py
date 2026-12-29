"""The update check against a stand-in for GitHub on this computer. Nothing here reaches the internet."""
import hashlib
import http.server
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from screenshutter import VERSION, menu, updates
from screenshutter.settings import Settings


class StandIn(http.server.BaseHTTPRequestHandler):
    """Answers like GitHub, from `routes`: path -> (status, headers, body), or a callable."""
    routes, seen = {}, []

    def do_GET(self):
        type(self).seen.append((self.path, dict(self.headers)))
        answer = self.routes.get(self.path, (404, {}, b"{}"))
        if callable(answer):
            answer = answer(self)
        status, headers, body = answer
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def log_message(self, *_):
        pass


LATEST = f"/repos/{updates.REPOSITORY}/releases/latest"


def files(tag=None):
    """Where GitHub keeps the files of a release."""
    return f"/{updates.REPOSITORY}/releases/download/{tag or 'v' + NEWER}/"
NEWER = "9.8.7"
PACKAGE = b"a package" * 1000


class Updates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {updates.TEST: self.base}))
        StandIn.routes, StandIn.seen = {}, []
        self.memory = updates.Remembered()
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def release(self, tag=f"v{NEWER}", **more):
        name = f"screenshutter_{tag.lstrip('v')}_all.deb"
        data = {"tag_name": tag, "draft": False, "prerelease": False, "body": "Faster.\n<b>bold</b> [link](https://x.example)",
                "html_url": f"https://github.com/{updates.REPOSITORY}/releases/tag/{tag}",
                "assets": [{"name": name, "browser_download_url": f"{self.base}{files(tag)}{name}"},
                           {"name": name + ".sha256", "browser_download_url": f"{self.base}{files(tag)}{name}.sha256"},
                           {"name": "ScreenShutter.msi", "browser_download_url": f"{self.base}{files(tag)}ScreenShutter.msi"},
                           {"name": "ScreenShutter.msi.sha256", "browser_download_url": f"{self.base}{files(tag)}ScreenShutter.msi.sha256"}]}
        data.update(more)
        StandIn.routes[LATEST] = (200, {"ETag": '"one"'}, json.dumps(data).encode())
        sum_ = hashlib.sha256(PACKAGE).hexdigest()
        for file in (name, "ScreenShutter.msi"):
            StandIn.routes[f"{files(tag)}{file}"] = (200, {}, PACKAGE)
            StandIn.routes[f"{files(tag)}{file}.sha256"] = (200, {}, f"{sum_}  {file}\n".encode())
        return name

    def checked(self):
        return updates.check(self.memory, now=1000.0)

    def test_versions(self):
        for found, current, answer in (("1.2.1", "1.2.0", True), ("v1.10.0", "1.9.9", True), ("1.2", "1.2.0", False),
                                       ("1.2.0", "1.2.0", False), ("1.1.9", "1.2.0", False), ("1.3.0-beta", "1.2.0", False),
                                       ("2", "1.2.0", False), ("1.2.0.300", "1.2.0", True), ("", "1.2.0", False),
                                       ("1.4.0", "1.4.0-beta.12", True), ("1.4.1", "1.4.0-beta.12", True),
                                       ("1.3.9", "1.4.0-beta.12", False), ("1.4.0-beta.13", "1.4.0-beta.12", False),
                                       ("1.4.0", "1.4.0-beta.x", False)):
            self.assertEqual(updates.newer(found, current), answer, (found, current))

    def test_newer(self):
        self.release()
        self.assertEqual(self.checked(), "newer")
        found = self.memory.found()
        self.assertEqual(found.version, NEWER)
        self.assertIn("<b>bold</b>", found.notes, "plain text: shown as it is, never as markup")
        path, headers = StandIn.seen[0]
        self.assertEqual(headers.get("User-Agent"), f"ScreenShutter/{VERSION}")
        self.assertFalse({"Cookie", "Authorization"} & set(headers))

    def test_same_and_older(self):
        for tag in (f"v{VERSION}", "v0.9.0"):
            self.release(tag)
            self.assertEqual(self.checked(), "none", tag)
            self.assertIsNone(self.memory.found())

    def test_draft_and_pre_release(self):
        for more in ({"draft": True}, {"prerelease": True}, {"tag_name": "v9.9.9-rc1"}, {"draft": None}):
            self.release(**more)
            self.assertEqual(self.checked(), "none", more)

    def test_bad_and_huge_answers(self):
        StandIn.routes[LATEST] = (200, {}, b"{not json")
        self.assertRaises(updates.Refused, self.checked)
        StandIn.routes[LATEST] = (200, {}, b"[" * 100000 + b"]" * 100000)
        self.assertRaises(updates.Refused, self.checked)
        StandIn.routes[LATEST] = (200, {}, b" " * (updates.REPLY_MOST + 10))
        self.assertRaises(updates.Refused, self.checked)
        StandIn.routes[LATEST] = (200, {}, json.dumps({"tag_name": 5, "draft": False, "prerelease": False, "assets": "x"}).encode())
        self.assertEqual(self.checked(), "none")

    def test_slow_answer(self):
        def slow(_handler):
            time.sleep(1.5)
            return 200, {}, b"{}"
        StandIn.routes[LATEST] = slow
        with mock.patch.object(updates, "TIMEOUT", 0.5):
            self.assertRaises(OSError, self.checked)

    def test_rate_limit_and_etag(self):
        StandIn.routes[LATEST] = (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "5000"}, b"{}")
        self.assertEqual(self.checked(), "wait")
        self.assertEqual(self.memory.wait_until, 5000)
        self.assertEqual(updates.check(self.memory, now=2000.0), "wait")
        self.assertEqual(len(StandIn.seen), 1, "not asked again before GitHub said")
        self.assertFalse(self.memory.due(4000) or not self.memory.due(1000 + updates.DAY + 5000))
        self.release()
        self.assertEqual(updates.check(self.memory, now=6000.0), "newer")
        StandIn.routes[LATEST] = (304, {}, b"")
        self.assertEqual(updates.check(self.memory, now=7000.0), "newer", "unchanged: what was known stays")
        self.assertEqual(StandIn.seen[-1][1].get("If-None-Match"), '"one"')

    def test_skip_this_version(self):
        self.release()
        self.checked()
        self.memory.skipped = NEWER
        self.assertIsNone(self.memory.found())
        file = self.folder / "updates.json"
        self.memory.save(file)
        self.assertEqual(updates.Remembered.load(file).skipped, NEWER)

    def test_download_checked(self):
        self.release()
        self.checked()
        for kind in ("deb", "msi"):
            path = updates.download(self.memory.found(), kind, self.folder)
            self.assertEqual(path.read_bytes(), PACKAGE)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["ScreenShutter.msi", f"screenshutter_{NEWER}_all.deb"])

    def test_bad_checksum(self):
        name = self.release()
        StandIn.routes[f"{files()}{name}.sha256"] = (200, {}, ("0" * 64 + f"  {name}\n").encode())
        self.checked()
        with self.assertRaisesRegex(updates.Refused, "did not match"):
            updates.download(self.memory.found(), "deb", self.folder)
        self.assertEqual(list(self.folder.iterdir()), [], "nothing is left")
        StandIn.routes[f"{files()}{name}.sha256"] = (200, {}, b"nothing")
        with self.assertRaisesRegex(updates.Refused, "could not be read"):
            updates.download(self.memory.found(), "deb", self.folder)

    def test_missing_files(self):
        self.release()
        self.checked()
        release = self.memory.found()
        name = f"screenshutter_{NEWER}_all.deb"
        for gone in (name, name + ".sha256"):
            partial = updates.Release(release.version, "", release.page, {k: v for k, v in release.assets.items() if k != gone})
            self.assertRaises(updates.Refused, updates.download, partial, "deb", self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_redirect_to_another_host_is_refused(self):
        name = self.release()
        port = self.server.server_address[1]
        for elsewhere in (f"http://127.0.0.2:{port}{files()}{name}", f"https://evil.example/{name}", f"http://localhost:{port}/x"):
            StandIn.routes[f"{files()}{name}"] = (302, {"Location": elsewhere}, b"")
            self.checked()
            with self.assertRaisesRegex(updates.Refused, "another place"):
                updates.download(self.memory.found(), "deb", self.folder)
        self.assertNotIn("/x", [path for path, _ in StandIn.seen])

    def test_only_github_over_https(self):
        with mock.patch.dict(os.environ, {updates.TEST: ""}):
            self.assertEqual(updates.latest_url(), updates.LATEST)
            for url, answer in (("https://api.github.com/repos/x", True), ("https://github.com/a/b/releases/download/v1/x", True),
                                ("https://release-assets.githubusercontent.com/x", True), ("https://objects.githubusercontent.com/x", True),
                                ("http://github.com/x", False), ("https://github.com.evil.example/x", False),
                                ("https://{}@github.com/x".format("user"), False), ("https://github.com:8443/x", False),
                                ("file:///etc/passwd", False), (self.base + "/x", False)):
                self.assertEqual(updates.allowed(url), answer, url)
        with mock.patch.dict(os.environ, {updates.TEST: "http://192.0.2.1:80"}):
            self.assertEqual(updates.latest_url(), updates.LATEST, "a stand-in only on this computer")

    def test_assets_elsewhere_are_dropped(self):
        self.release(assets=[{"name": "screenshutter_9.8.7_all.deb", "browser_download_url": "https://evil.example/x.deb"}],
                     html_url="https://evil.example/")
        self.checked()
        found = self.memory.found()
        self.assertEqual((found.assets, found.page), ({}, updates.PAGE + "latest"))

    def test_only_files_of_this_release(self):
        """Another tag's file, another repository's, or a checksum from elsewhere: never used."""
        name = self.release()
        moved = json.loads(StandIn.routes[LATEST][2])
        for asset, url in ((0, f"{self.base}{files('v0.0.1')}{name}"), (1, f"{self.base}/someone/else/releases/download/v{NEWER}/{name}.sha256"),
                           (0, f"{self.base}{files()}other.deb"), (1, f"https://github.com{files()}{name}.sha256")):
            data = json.loads(json.dumps(moved))
            data["assets"][asset]["browser_download_url"] = url
            StandIn.routes[LATEST] = (200, {}, json.dumps(data).encode())
            self.memory = updates.Remembered()
            self.checked()
            with self.assertRaises(updates.Refused, msg=url):
                updates.download(self.memory.found(), "deb", self.folder)
        found = updates.Release(NEWER, "", "", {name: f"{self.base}{files()}{name}", name + ".sha256": f"{self.base}{files('v1')}{name}.sha256"},
                                f"v{NEWER}")
        self.assertRaisesRegex(updates.Refused, "not both from this release", updates.files_for, found, "deb")

    def test_versions_are_ascii_digits_only(self):
        for text in ("\u0661.\u0662.\u0663", "1.\u0662.0", "\uff11.2.0", "v1.2.\u09e9"):
            self.assertIsNone(updates.version(text), ascii(text))
            self.assertFalse(updates.newer(text, "1.0.0"), ascii(text))
        self.assertFalse(updates.newer("1.4.0", "1.4.0-beta.\u0661"))

    def test_the_wait_is_at_most_a_day_and_check_now_always_asks(self):
        StandIn.routes[LATEST] = (403, {"X-RateLimit-Reset": "99999999999", "Retry-After": "999999999"}, b"{}")
        self.assertEqual(self.checked(), "wait")
        self.assertEqual(self.memory.wait_until, 1000.0 + updates.DAY)
        self.assertTrue(self.memory.due(1000.0 + updates.DAY + 1))
        self.release()
        self.assertEqual(updates.check(self.memory, now=2000.0), "wait", "not by itself")
        self.assertEqual(updates.check(self.memory, now=2000.0, by_hand=True), "newer", "Check now asks")
        self.memory.wait_until, self.memory.checked = 1e12, 1e12  # a changed file, or a clock set back
        self.assertTrue(self.memory.due(5000.0))

    def test_the_download_folder_is_private_and_links_are_not_followed(self):
        name = self.release()
        self.checked()
        victim = self.folder / "victim"
        victim.write_bytes(b"keep")
        (self.folder / "dl").mkdir(mode=0o777)
        os.chmod(self.folder / "dl", 0o777)
        (self.folder / "dl" / (name + ".part")).symlink_to(victim)
        path = updates.download(self.memory.found(), "deb", self.folder / "dl")
        self.assertEqual((victim.read_bytes(), path.read_bytes(), oct((self.folder / "dl").stat().st_mode & 0o777)),
                         (b"keep", PACKAGE, "0o700"))
        (self.folder / "link").symlink_to(self.folder / "dl")
        self.assertRaisesRegex(updates.Refused, "not a plain folder", updates.download, self.memory.found(), "deb", self.folder / "link")

    def test_notes_are_plain(self):
        self.assertEqual(updates.plain("a\x1b[31mb\u202ec\r\nd"), "a[31mbc\nd")
        self.assertTrue(updates.plain("x" * 9000).endswith(" …"))


class Systems(unittest.TestCase):
    def test_which_installer(self):
        from screenshutter import paths, update_windows
        self.assertEqual(update_windows.kind(), "msi")
        try:
            from screenshutter import update_gnome
        except (ImportError, ValueError):
            self.skipTest("no GTK here")
        with mock.patch.object(paths, "program", return_value=paths.FOR_EVERYBODY):
            self.assertEqual(update_gnome.kind(), "deb")
        with mock.patch.object(paths, "program", return_value=Path.home() / ".local/bin/screenshutter"):
            self.assertEqual(update_gnome.kind(), "own", "a copy from install.sh gets the release page")


class Switch(unittest.TestCase):
    def test_on_by_default_and_remembered(self):
        self.assertTrue(Settings().check_updates)
        self.assertFalse(Settings.from_dict({"check_updates": False}).check_updates)
        self.assertTrue(Settings.from_dict({"check_updates": "no"}).check_updates)

    def test_the_tray_menu_says_it_quietly(self):
        self.assertIn("ScreenShutter 9.8.7 is out", [entry.text for entry in menu.entries(update="9.8.7")])
        self.assertFalse([entry for entry in menu.entries() if entry.action == "update"])


if __name__ == "__main__":
    unittest.main()
