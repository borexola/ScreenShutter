"""Whether a newer ScreenShutter is out, and fetching it. Plain Python, the same on every system.

Only https to GitHub: the API for the newest release, github.com for its files, and GitHub's download hosts behind that.
No cookies, no ID, nothing about the person; a plain User-Agent. Nothing is downloaded without a click, and a file is used
only when its checksum from the same release matches."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import REPOSITORY, VERSION

LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
PAGE = f"https://github.com/{REPOSITORY}/releases/"
# release-assets.githubusercontent.com is where GitHub sends downloads now (2026); objects.githubusercontent.com before.
HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
DOWNLOAD_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}  # where a download is sent on
TEST = "SCREENSHUTTER_UPDATE_TEST"  # tests only: a stand-in on this computer, http://127.0.0.1:<port>
DAY = 24 * 3600
FIRST = 180  # seconds after the start: the network may not be up at sign-in
REPLY_MOST = 1 << 20  # bytes of the API's answer
FILE_MOST = 400 << 20  # bytes of a download
NOTES_MOST = 6000  # letters of the release notes shown
TIMEOUT = 15


class Refused(Exception):
    """Why an update cannot be used: said to the person as it is."""


def version(text) -> tuple[int, ...] | None:
    """"v1.10.2" is (1, 10, 2). Anything else, like "1.3.0-beta", is None: only plain releases count."""
    match = re.fullmatch(r"v?([0-9]{1,4}(?:\.[0-9]{1,4}){1,3})", str(text).strip(), re.ASCII)
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def newer(found: str, current: str = VERSION) -> bool:
    """`current` may be a test build, "1.4.0-beta.12": its release 1.4.0 counts as newer. `found` must be a release."""
    base, beta, _number = str(current).partition("-beta.")
    if beta and re.fullmatch(r"[0-9]{1,9}", _number, re.ASCII) and version(base) is not None and version(found) == version(base):
        return True
    mine, theirs = version(base if beta else current), version(found)
    if mine is None or theirs is None:
        return False
    width = max(len(mine), len(theirs))
    return theirs + (0,) * (width - len(theirs)) > mine + (0,) * (width - len(mine))


def plain(text, most: int = NOTES_MOST) -> str:
    """Release notes as plain text: no control characters, no markup meaning, cut to length."""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", str(text or "")).replace("\r", "")
    return text[:most] + (" …" if len(text) > most else "")


def _test_base() -> str:
    """The stand-in's address, only when it is on this computer."""
    base = os.environ.get(TEST, "")
    parts = urlsplit(base)
    return base.rstrip("/") if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost") else ""


def latest_url() -> str:
    base = _test_base()
    return f"{base}/repos/{REPOSITORY}/releases/latest" if base else LATEST


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    base = _test_base()
    if base and f"{parts.scheme}://{parts.netloc}" == base:
        return True
    return parts.scheme == "https" and parts.hostname in HOSTS and parts.port in (None, 443) and not parts.username


def asset_url(tag: str, name: str) -> str:
    """The only address a file of release `tag` may have."""
    return f"{_test_base() or 'https://github.com'}/{REPOSITORY}/releases/download/{tag}/{name}"


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        parts = urlsplit(new_url)
        base = _test_base()
        to_download = parts.scheme == "https" and parts.hostname in DOWNLOAD_HOSTS and parts.port in (None, 443)
        if not (to_download and not parts.username) and not (base and f"{parts.scheme}://{parts.netloc}" == base):
            raise Refused(f"The download was sent to another place ({urlsplit(new_url).hostname}), so it was stopped.")
        return super().redirect_request(request, file, code, message, headers, new_url)


def _opener():
    # Only these handlers: no cookies, no proxy login, no file:// or ftp://.
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(),
                    _Redirects(), urllib.request.HTTPErrorProcessor(), urllib.request.HTTPDefaultErrorHandler()):
        opener.add_handler(handler)
    return opener


def _request(url, headers=None):
    if not allowed(url):
        raise Refused(f"Not a place updates come from: {urlsplit(url).hostname}")
    return urllib.request.Request(url, headers={"User-Agent": f"ScreenShutter/{VERSION}", **(headers or {})})


@dataclass
class Release:
    version: str = ""
    notes: str = ""
    page: str = ""
    assets: dict = field(default_factory=dict)  # name -> download address
    tag: str = ""  # as GitHub has it, "v1.3.0"


@dataclass
class Remembered:
    """`updates.json` in the state folder."""
    etag: str = ""
    checked: float = 0.0
    wait_until: float = 0.0  # GitHub said: not before this
    release: dict | None = None
    skipped: str = ""
    told: str = ""  # the version a message was shown for

    @classmethod
    def load(cls, path: Path) -> "Remembered":
        from .settings import read_json
        data, new = read_json(path), cls()
        if isinstance(data, dict):
            for name in ("etag", "skipped", "told"):
                if isinstance(data.get(name), str):
                    setattr(new, name, data[name][:200])
            for name in ("checked", "wait_until"):
                if isinstance(data.get(name), (int, float)) and not isinstance(data[name], bool):
                    setattr(new, name, float(data[name]))
            if isinstance(data.get("release"), dict):
                new.release = data["release"]
        return new

    def save(self, path: Path) -> None:
        from .settings import write_json
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, asdict(self))

    def due(self, now: float) -> bool:
        """A wait or a last check in the future (a clock set back, a changed file) counts for one day at most."""
        waiting = self.wait_until if self.wait_until <= now + DAY else 0.0
        return now >= waiting and (now - self.checked >= DAY - 600 or self.checked > now + 600)

    def found(self) -> Release | None:
        """The newer release known from the last check, unless it was skipped."""
        try:
            release = Release(**self.release) if self.release else None
        except TypeError:
            return None
        if release is None or not newer(release.version) or release.version == self.skipped:
            return None
        return release


def read_release(data) -> Release | None:
    """From the API's answer; None for a draft, a pre-release, or anything that does not look right."""
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        return None
    tag = data.get("tag_name")
    if version(tag) is None:
        return None
    page = data.get("html_url") if isinstance(data.get("html_url"), str) else ""
    if not page.startswith(PAGE) or not allowed(page):
        page = PAGE + "latest"
    assets = {}
    for asset in data.get("assets") if isinstance(data.get("assets"), list) else []:
        if isinstance(asset, dict) and isinstance(asset.get("name"), str) and isinstance(asset.get("browser_download_url"), str):
            name = asset["name"]
            # Only files of this very release of this repository: never another tag's, another repository's or host's.
            if re.fullmatch(r"[A-Za-z0-9._+-]{1,120}", name, re.ASCII) and asset["browser_download_url"] == asset_url(tag, name):
                assets[name] = asset["browser_download_url"]
    return Release(str(tag).lstrip("v"), plain(data.get("body")), page, assets, str(tag))


def check(memory: Remembered, now: float | None = None, opener=None, by_hand=False) -> str:
    """Asks GitHub once. Changes `memory`; gives "newer", "none" or "wait" (rate limit). Refused or OSError on trouble.
    `by_hand` (Check now) always asks."""
    now = time.time() if now is None else now
    if now < min(memory.wait_until, now + DAY) and not by_hand:
        return "wait"
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if memory.etag:
        headers["If-None-Match"] = memory.etag
    memory.checked = now
    try:
        with (opener or _opener()).open(_request(latest_url(), headers), timeout=TIMEOUT) as answer:
            body = answer.read(REPLY_MOST + 1)
            etag = answer.headers.get("ETag", "")
    except urllib.error.HTTPError as error:
        if error.code == 304:
            return "newer" if memory.found() else "none"
        if error.code in (403, 429):
            reset = error.headers.get("X-RateLimit-Reset", "")
            later = float(reset) if reset.isascii() and reset.isdigit() and len(reset) < 12 else now + 3600
            retry = error.headers.get("Retry-After", "")
            wait = max(later, now + (int(retry) if retry.isascii() and retry.isdigit() else 0), now + 600)
            memory.wait_until = min(wait, now + DAY)  # never longer than a day
            return "wait"
        if error.code == 404:  # no release yet
            memory.release = None
            return "none"
        raise Refused(f"GitHub answered {error.code}") from None
    if len(body) > REPLY_MOST:
        raise Refused("GitHub's answer was too large")
    try:
        release = read_release(json.loads(body))
    except (ValueError, RecursionError):
        raise Refused("GitHub's answer could not be read") from None
    memory.etag = etag[:200] if release else ""
    memory.release = asdict(release) if release else None
    return "newer" if memory.found() else "none"


def files_for(release: Release, kind: str) -> tuple[str, str]:
    """The installer for "deb" or "msi", and its checksum file, both from this release."""
    if kind == "deb":
        name = f"screenshutter_{release.version}_all.deb"
    else:
        names = [n for n in release.assets if n.lower().endswith(".msi")]
        name = names[0] if len(names) == 1 else ""
    if not name or name not in release.assets:
        raise Refused(f"This release has no {'package' if kind == 'deb' else 'installer'} for this computer.")
    if name + ".sha256" not in release.assets:
        raise Refused("This release has no checksum for its installer, so it is not used.")
    if not release.tag or any(release.assets[n] != asset_url(release.tag, n) for n in (name, name + ".sha256")):
        raise Refused("The installer and its checksum are not both from this release, so they are not used.")
    return name, name + ".sha256"


def private_folder(folder: Path) -> Path:
    """Made only for this person; refused when it is a link, or someone else can write into it."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    seen = os.lstat(folder)
    import stat
    if stat.S_ISLNK(seen.st_mode) or not stat.S_ISDIR(seen.st_mode):
        raise Refused("The folder for downloads is not a plain folder, so nothing was downloaded.")
    if hasattr(os, "getuid"):
        if seen.st_uid != os.getuid():
            raise Refused("The folder for downloads belongs to someone else, so nothing was downloaded.")
        if seen.st_mode & 0o077:
            os.chmod(folder, 0o700)
    return folder


def download(release: Release, kind: str, folder: Path, opener=None) -> Path:
    """The installer, checked against the checksum of the same release. Refused when anything does not match."""
    name, check_name = files_for(release, kind)
    opener = opener or _opener()
    with opener.open(_request(release.assets[check_name]), timeout=TIMEOUT) as answer:
        text = answer.read(4097).decode("ascii", "replace")
    match = re.match(r"\s*([0-9a-fA-F]{64})\b", text)
    if not match:
        raise Refused("The checksum file of this release could not be read, so the installer is not used.")
    wanted = match.group(1).lower()
    private_folder(folder)
    target, partial = folder / name, folder / (name + ".part")
    digest, size = hashlib.sha256(), 0
    partial.unlink(missing_ok=True)  # one from before, or a link someone put there
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        with opener.open(_request(release.assets[name]), timeout=TIMEOUT) as answer, \
                os.fdopen(os.open(partial, flags, 0o600), "wb") as file:
            while chunk := answer.read(1 << 16):
                size += len(chunk)
                if size > FILE_MOST:
                    raise Refused("The installer was larger than any ScreenShutter can be, so it was stopped.")
                digest.update(chunk)
                file.write(chunk)
        if digest.hexdigest() != wanted:
            raise Refused("The installer did not match its checksum, so it was thrown away. Nothing was changed.")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return target
