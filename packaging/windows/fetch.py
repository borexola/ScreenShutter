#!/usr/bin/env python3
"""Downloads the MSYS2 packages the Windows bundle is made of, with everything they depend on, into build/windows/packages,
and unpacks them into build/windows/root, where bundle.py takes its files from.

The package list is checked against MSYS2's signature, and every package against the SHA-256 in that list.
    fetch.py            what is in packages.lock (the same files every time); makes that file when there is none
    fetch.py --update   takes the newest versions and writes packages.lock again
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from bundle import OBJ, ROOT  # noqa: E402
MIRROR = "https://mirror.msys2.org/mingw/ucrt64/"
KEYRING = "https://raw.githubusercontent.com/msys2/MSYS2-keyring/master/msys2.gpg"
PREFIX = "mingw-w64-ucrt-x86_64-"
WANTED = ("gtk4", "libadwaita", "adwaita-icon-theme", "python", "python-gobject", "python-cairo", "python-pillow",
          "gstreamer", "gst-plugins-base", "gst-plugins-good", "gst-plugins-bad", "gst-plugins-rs", "tesseract-ocr", "zbar")
# Not followed. Each is something the program does not use; bundle.py checks afterwards that no DLL is missing.
SKIP = {PREFIX + name for name in ("python-setuptools", "python-pip", "tcl", "tk", "shared-mime-info")}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "curl/8"}), timeout=120) as answer:
        return answer.read()


def database() -> dict:
    """{name: {"FILENAME", "SHA256SUM", "DEPENDS", ...}}, after the signature was checked."""
    folder = OBJ / "msys2"
    folder.mkdir(parents=True, exist_ok=True)
    for name, url in (("ucrt64.db", MIRROR + "ucrt64.db"), ("ucrt64.db.sig", MIRROR + "ucrt64.db.sig"),
                      ("msys2.gpg", KEYRING)):
        (folder / name).write_bytes(get(url))
    subprocess.run(["gpg", "--batch", "--yes", "--dearmor", "-o", folder / "keys.gpg", folder / "msys2.gpg"], check=True)
    subprocess.run(["gpgv", "--keyring", folder / "keys.gpg", folder / "ucrt64.db.sig", folder / "ucrt64.db"], check=True)
    plain = subprocess.run(["zstd", "-dc", folder / "ucrt64.db"], check=True, capture_output=True).stdout
    found = {}
    with tarfile.open(fileobj=io.BytesIO(plain)) as archive:
        for item in archive:
            if item.name.endswith("/desc"):
                fields, key = {}, ""
                for line in archive.extractfile(item).read().decode().splitlines():
                    if line.startswith("%") and line.endswith("%"):
                        key = line.strip("%")
                        fields[key] = []
                    elif line:
                        fields[key].append(line)
                found[fields["NAME"][0]] = fields
    return found


def resolve(known: dict) -> list[dict]:
    offers = {}
    for name, fields in known.items():
        for other in fields.get("PROVIDES", []):
            offers.setdefault(other.split("=")[0], name)
    queue, done = [PREFIX + name for name in WANTED], {}
    while queue:
        name = queue.pop()
        name = name if name in known else offers.get(name, name)
        if name in done or name in SKIP:
            continue
        fields = known[name]
        done[name] = dict(name=name, version=fields["VERSION"][0], file=fields["FILENAME"][0],
                          sha256=fields["SHA256SUM"][0], licence=fields.get("LICENSE", []), url=fields.get("URL", [""])[0])
        queue += [text.split(">")[0].split("=")[0].split("<")[0] for text in fields.get("DEPENDS", [])]
    return [done[name] for name in sorted(done)]


def download(package: dict) -> Path:
    path = OBJ / "packages" / package["file"]
    if not (path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == package["sha256"]):
        data = get(MIRROR + package["file"].replace("~", "%7E"))
        if hashlib.sha256(data).hexdigest() != package["sha256"]:
            raise SystemExit(f"Wrong checksum: {package['file']}")
        path.write_bytes(data)
    return path


def main() -> None:
    lock = HERE / "packages.lock"
    if "--update" in sys.argv or not lock.exists():
        lock.write_text(json.dumps(resolve(database()), indent=1) + "\n", encoding="utf-8")
    packages = json.loads(lock.read_text(encoding="utf-8"))
    (OBJ / "packages").mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        files = list(pool.map(download, packages))
    print(f"{len(files)} packages, {sum(f.stat().st_size for f in files) / 1e6:.0f} MB, all checksums right")
    shutil.rmtree(ROOT.parent, ignore_errors=True)
    ROOT.parent.mkdir(parents=True)
    for path in files:  # MSYS2's own files beside ucrt64/ (.BUILDINFO and the like) are not used
        subprocess.run(["tar", "--zstd", "-xf", path, "-C", ROOT.parent, "--exclude=.*"], check=True)
    print(f"unpacked into {ROOT}")


if __name__ == "__main__":
    main()
