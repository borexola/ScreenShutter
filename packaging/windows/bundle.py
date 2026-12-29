#!/usr/bin/env python3
"""Makes build/windows/bundle/ScreenShutter: the program with its own small Python, GTK and GStreamer, for a PC that has
none. Before it: fetch.py. Another build folder: SCREENSHUTTER_WINDOWS_BUILD=<folder>.

    bundle.py [<folder with the screenshutter package>] [--extra <folder>]... [--legal <folder with LICENSE.md>]

Runs on Linux. Only what is named here goes in, plus the DLLs that those files ask for, found by reading them. So a DLL
that is missing stops the build, and not the program on somebody's PC.
"""
from __future__ import annotations

import argparse
import compileall
import json
import os
import py_compile
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OBJ = Path(os.environ.get("SCREENSHUTTER_WINDOWS_BUILD") or REPO / "build/windows").resolve()
ROOT = OBJ / "root/ucrt64"
OUT = OBJ / "bundle/ScreenShutter"
ID = "local.screenshutter.ScreenShutter"

TYPELIBS = """Adw-1 Gdk-4.0 GdkWin32-4.0 GdkPixbuf-2.0 Gio-2.0 GioWin32-2.0 GLib-2.0 GLibWin32-2.0 GModule-2.0 GObject-2.0
 GIRepository-3.0 Graphene-1.0 Gsk-4.0 Gst-1.0 Gtk-4.0 HarfBuzz-0.0 Pango-1.0 PangoCairo-1.0 cairo-1.0 freetype2-2.0
 win32-1.0""".split()
# The same work as on Linux, with the Windows parts for taking the screen, the sound and the graphics card's encoders.
PLUGINS = """coreelements app typefindfunctions playback videoconvertscale videocrop videorate videotestsrc imagefreeze compositor
 audioconvert audioresample audiomixer audiotestsrc audioparsers matroska isomp4 videoparsersbad codecalpha
 d3d11 wasapi2 mediafoundation nvcodec amfcodec qsv openh264 de265 autodetect volume gtk4""".split()
# The first three packages are GPL only, and the program is not. Files we need ask Windows for their DLLs, but for things this
# program never does: running cairo scripts, TIFF pictures with JBIG in them, and pictures with a palette of 256 colours.
# libcurl is not GPL but brings GPL-or-LGPL parts along, and Tesseract uses it only to read a picture from the web.
# So they get a DLL of our own with the same names in it, in which every function only answers "not available".
# {DLL: (the answer, package)}
FONTS = Path("/usr/share/fonts/truetype/ubuntu")
STANDINS = {"liblzo2-2.dll": (-1, "lzo2"), "libjbig-0.dll": (1, "jbigkit"), "libimagequant.dll": (0, "libimagequant"),
            "libcurl-4.dll": (0, "curl")}
# Packages whose licence text names the GPL, and why the files taken from them may be used all the same.
NOT_ONLY_GPL = {
    "gettext-runtime": "only libintl-8.dll is taken, which is LGPL-2.1-or-later; the GPL is for its programs",
    "libiconv": "only libiconv-2.dll is taken, which is LGPL-2.1-or-later; the GPL is for its documentation",
    "libgcc": "GPL with the GCC runtime library exception, which allows use in any program",
    "libstdc++": "GPL with the GCC runtime library exception, which allows use in any program",
    "libgomp": "GPL with the GCC runtime library exception, which allows use in any program",
    "xz": "only liblzma-5.dll is taken, which is 0BSD; the GPL is for its scripts",
    "freetype": "GPL or the FreeType License; used under the FreeType License",
    "zstd": "BSD or GPL; used under the BSD licence",
    "lz4": "only liblz4.dll is taken, which is BSD-2-Clause; the GPL is for its programs"}
# For the packages above whose GPL part is in other files: the only files that may be taken from them.
ONLY_FILES = {"gettext-runtime": {"libintl-8.dll"}, "libiconv": {"libiconv-2.dll"}, "xz": {"liblzma-5.dll"},
              "lz4": {"liblz4.dll"}}
# Copy text and QR codes. Tesseract's ICU is for its training tools only, which are not taken, so ICU does not come along.
READERS = ("libtesseract-5.5.dll", "libzbar-0.dll")
# Python's own library, without what a program like this never uses.
NOT_PYTHON = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "site-packages", "venv",
              "sqlite3", "dbm", "curses", "wsgiref", "xmlrpc", "unittest", "_pyrepl", "__pycache__", "distutils", "lib-dynload",
              "mailbox.py", "turtle.py", "pydoc.py", "doctest.py", "pdb.py", "smtplib.py", "imaplib.py", "poplib.py",
              "ftplib.py", "tarfile.py", "webbrowser.py", "optparse.py", "nntplib.py", "telnetlib.py"}
# _ssl stays: the update check asks GitHub over HTTPS (OpenSSL, Apache-2.0; Windows' own certificates).
NOT_DYNLOAD = re.compile(r"_(tkinter|sqlite3|curses.*|dbm|gdbm|test.*|ctypes_test|xxtestfuzz|lzma|zstd|bz2|remote_debugging"
                         r"|interp.*|decimal|codecs_(cn|hk|iso2022|jp|kr|tw)|multibytecodec|hashlib|uuid)\b|xx|readline")
SYSTEM = re.compile(r"^(api-ms-|ext-ms-)")


def imports(path: Path) -> set[str]:
    """The DLLs a program file asks for, also the ones it loads only when needed."""
    data = path.read_bytes()
    header = struct.unpack_from("<I", data, 0x3C)[0]
    sections, optional = struct.unpack_from("<H12xH", data, header + 6)
    start = header + 24
    if struct.unpack_from("<H", data, start)[0] != 0x20B:
        raise SystemExit(f"Not a 64-bit file: {path}")
    table = [struct.unpack_from("<8sIIII", data, start + optional + 40 * i) for i in range(sections)]

    def place(address):
        for _name, size, virtual, raw_size, raw in table:
            if virtual <= address < virtual + max(size, raw_size):
                return address - virtual + raw
        raise ValueError(address)

    def text(address):
        at = place(address)
        return data[at:data.index(b"\0", at)].decode("ascii").lower()
    found = set()
    for number, size, name_at in ((1, 20, 12), (13, 32, 4)):  # ordinary imports, delayed imports
        address = struct.unpack_from("<I", data, start + 112 + 8 * number)[0]
        at = place(address) if address else 0
        while address and struct.unpack_from("<I", data, at + name_at)[0]:
            found.add(text(struct.unpack_from("<I", data, at + name_at)[0]))
            at += size
    return found


def close_over(files) -> tuple[dict, set]:
    """({DLL name: path} of everything needed from MSYS2, names that Windows has to have)."""
    ours = {path.name.lower(): path for path in (ROOT / "bin").glob("*.dll")}
    needed, windows, queue = {}, set(), list(files)
    while queue:
        for name in imports(queue.pop()):
            if name in STANDINS:
                continue
            if name in ours and name not in needed:
                needed[name] = ours[name]
                queue.append(ours[name])
            elif name not in ours and not SYSTEM.match(name):
                windows.add(name)
    return needed, windows


def symbols(path: Path, wanted: str) -> set[str]:
    """What a program file uses from one DLL."""
    text = subprocess.run(["x86_64-linux-gnu-objdump", "-p", path], check=True, capture_output=True, text=True).stdout
    part = re.search(rf"DLL Name: {re.escape(wanted)}\n(.*?)\n\n", text, re.S | re.I)
    return set(re.findall(r"^\s+[0-9a-f]{6,}\s+\S+\s+[0-9a-f]+\s+([A-Za-z_]\w*)\s*$", part[1], re.M)) if part else set()


def standins(files):
    """Makes the DLLs of STANDINS, with the functions that `files` ask for."""
    work = OBJ / "standins"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    commands = []
    for name, (answer, _package) in STANDINS.items():
        used = sorted(set().union(*(symbols(path, name) for path in files if name in imports(path))))
        if not used:
            raise SystemExit(f"nothing uses {name} any more: take it out of STANDINS")
        else:
            (work / f"{name}.c").write_text("".join(f"__declspec(dllexport) long long {function}(void) {{ return {answer}; }}\n"
                                                    for function in used))
            commands.append(f"x86_64-w64-mingw32ucrt-gcc -shared -Os -s -fno-builtin -nostartfiles -Wl,-e,0 {name}.c -o {name}")
            print(f"stand-in {name}: {len(used)} functions")
    build(work, "\n".join(commands))
    for path in work.glob("*.dll"):
        copy(path, OUT / "bin" / path.name)


def build(work: Path, commands: str):
    subprocess.run(["docker", "run", "--rm", "--network=none", f"--user={os.getuid()}:{os.getgid()}", "-v", f"{work}:/work",
                    "-w", "/work", "screenshutter-win-build", "sh", "-ec", commands], check=True)


def copy(source: Path, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def python_library(target: Path):
    source = ROOT / "lib/python3.14"
    for path in sorted(source.rglob("*")):
        parts = path.relative_to(source).parts
        if path.is_file() and path.suffix in (".py", ".pyd", ".txt") and not NOT_PYTHON & set(parts[:1]) \
                and "__pycache__" not in parts and "tests" not in parts:
            copy(path, target.joinpath(*parts))
    for path in (source / "lib-dynload").glob("*.pyd"):
        if not NOT_DYNLOAD.match(path.name):
            copy(path, target / "lib-dynload" / path.name)
    if not list((target / "lib-dynload").glob("_ssl.*.pyd")):
        raise SystemExit("no _ssl: the update check could not reach GitHub")
    for name in ("gi", "cairo", "PIL"):
        for path in (source / "site-packages" / name).rglob("*"):
            if path.suffix in (".py", ".pyd") and "__pycache__" not in path.parts \
                    and not re.match(r"_(avif|imagingcms|imagingtk|imagingft)|_gi_gst", path.name):
                copy(path, target / "site-packages" / path.relative_to(source / "site-packages"))


def icons():
    """The symbolic icons GTK and libadwaita use themselves and the ones the program names, not all 700."""
    used = set(re.findall(r'"([a-z0-9-]+-symbolic)"', "".join(p.read_text("utf-8") for p in (OUT / "app/screenshutter").rglob("*.py"))))
    source = ROOT / "share/icons/Adwaita"
    copy(source / "index.theme", OUT / "share/icons/Adwaita/index.theme")
    for path in source.rglob("*.svg"):
        if path.stem in used or path.parent.name in ("ui",):
            copy(path, OUT / "share/icons/Adwaita" / path.relative_to(source))
    (OUT / "share/icons/hicolor").mkdir(parents=True)  # our own list: the usual one is GPL
    (OUT / "share/icons/hicolor/index.theme").write_text(
        "[Icon Theme]\nName=Hicolor\nComment=For programs' own icons\nDirectories=scalable/apps\n\n"
        "[scalable/apps]\nSize=128\nMinSize=8\nMaxSize=512\nType=Scalable\nContext=Applications\n")
    copy(OUT / f"app/screenshutter/icons/{ID}.svg", OUT / f"share/icons/hicolor/scalable/apps/{ID}.svg")


def launcher():
    """screenshutter.exe for the desktop and screenshutter.com for the command line, made in a container."""
    work = OBJ / "launcher"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    for name in ("launcher.c", "launcher.rc", "launcher.manifest"):
        shutil.copy2(HERE / name, work / name)
    make_icon(OUT / f"app/screenshutter/icons/{ID}.svg", work / "screenshutter.ico")
    compiler = "x86_64-w64-mingw32ucrt-"
    build(work, f"{compiler}windres launcher.rc -O coff -o launcher.res\n"
          f"{compiler}gcc -Os -s -Wall -Wextra -municode -mwindows launcher.c launcher.res -o ScreenShutter.exe\n"
          f"{compiler}gcc -Os -s -Wall -Wextra -municode -DCONSOLE launcher.c launcher.res -o screenshutter-console.exe")
    copy(work / "ScreenShutter.exe", OUT / "bin/ScreenShutter.exe")
    copy(work / "screenshutter-console.exe", OUT / "bin/ScreenShutter.com")
    copy(work / "screenshutter.ico", OUT / "bin/ScreenShutter.ico")
    copy(work / "screenshutter.png", OUT / "bin/ScreenShutter.png")


def make_icon(svg: Path, target: Path):
    """With PyGObject's Rsvg where this Python has it, otherwise with rsvg-convert (CI: librsvg2-bin)."""
    import io

    from PIL import Image
    pictures = []
    for size in (256, 128, 64, 48, 40, 32, 24, 20, 16):
        pictures.append(_render(svg, size) or Image.open(io.BytesIO(subprocess.run(
            ["rsvg-convert", "-w", str(size), "-h", str(size), svg], check=True, capture_output=True).stdout)).convert("RGBA"))
    pictures[0].save(target.with_suffix(".png"))
    pictures[0].save(target, "ICO", sizes=[p.size for p in pictures], append_images=pictures[1:])


def _render(svg: Path, size: int):
    try:
        import gi
        gi.require_version("Rsvg", "2.0")
        import cairo
        from gi.repository import Rsvg
    except (ImportError, ValueError):
        return None
    from PIL import Image
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    area = Rsvg.Rectangle()
    area.x = area.y = 0
    area.width = area.height = size
    Rsvg.Handle.new_from_file(str(svg)).render_document(cairo.Context(surface), area)
    surface.flush()
    return Image.frombuffer("RGBa", (size, size), bytes(surface.get_data()), "raw", "BGRa", surface.get_stride(), 1).convert("RGBA")


def licences(files):
    """The licence of every package that something was taken from, where its source is, and which files those are. Stops the
    build when a package is GPL only."""
    owners = {}
    for package in json.loads((HERE / "packages.lock").read_text("utf-8")):
        folder = package["name"].removeprefix("mingw-w64-ucrt-x86_64-")
        listing = subprocess.run(["tar", "--zstd", "-tf", OBJ / "packages" / package["file"]], check=True, capture_output=True,
                                 text=True).stdout.splitlines()
        owners |= {name: (package, folder) for name in listing if not name.endswith("/")}
    used = {}
    for path in files:
        package, folder = owners[path.relative_to(ROOT.parent).as_posix()]
        used.setdefault(folder, (package, set()))[1].add(path)
    refused = [name for name, (package, _files) in used.items() if name not in NOT_ONLY_GPL
               and re.search(r"(?<![AL])GPL", " ".join(package["licence"]))]
    if refused:
        raise SystemExit(f"GPL, and not in NOT_ONLY_GPL: {refused}")
    extra = {name: sorted(path.name for path in taken - {p for p in taken if p.name in ONLY_FILES[name]})
             for name, (_package, taken) in used.items() if name in ONLY_FILES}
    if any(extra.values()):
        raise SystemExit(f"files that are not allowed from these packages: {extra}")
    if any(name.startswith("icu") for name in used):
        raise SystemExit("ICU came in: something needs it now; look before taking its 33 MB")
    lines = ["ScreenShutter comes with parts of these packages, unchanged, as built by MSYS2 (https://www.msys2.org).",
             "Every one is a file of its own in this folder and can be replaced by another build of it.",
             "Their source and build files: https://packages.msys2.org/base/<package> and https://repo.msys2.org/mingw/sources/", ""]
    table = ["| Package | Version | Licence, as the package says | Source | Files |", "| --- | --- | --- | --- | --- |"]
    for name, (package, taken) in sorted(used.items()):
        licence = " / ".join(text.replace("spdx:", "") for text in package["licence"])
        why = f" ({NOT_ONLY_GPL[name]})" if name in NOT_ONLY_GPL else ""
        lines.append(f"{name} {package['version']}: {licence}{why}  {package['url']}")
        programs = sorted(path.name for path in taken if path.suffix in (".dll", ".exe", ".pyd"))
        others = len(taken) - len(programs)
        names = ", ".join(programs) + (f"{' and ' if programs else ''}{others} other files" if others else "")
        table.append(f"| {name} | {package['version']} | {licence}{why} | {package['url']} | {names} |")
        folder = ROOT / "share/licenses" / name
        found = [path for path in folder.rglob("*") if path.is_file()] if folder.is_dir() else []
        for path in found:
            copy(path, OUT / "licences" / name / path.name)
        if not found:
            lines.append("    (the package has no licence file)")
    (OUT / "licences").mkdir(exist_ok=True)
    (OUT / "licences/README.txt").write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    (OBJ / "licences.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    (OUT / "THIRD-PARTY.md").write_text("\n".join([
        "# Parts by others", "",
        "ScreenShutter itself is under the PolyForm Noncommercial License 1.0.0 (LICENSE.md). For Windows it comes with the",
        "parts below, unchanged, as built by MSYS2 (https://www.msys2.org). They keep their own licences, which also allow",
        "commercial use. Each is a file of its own in this folder and can be replaced by another build of it; the licence",
        "texts are in `licences/`. None of them is under the GPL alone. Their source:",
        "https://packages.msys2.org/base/<package> and https://repo.msys2.org/mingw/sources/", "",
        "The font is Ubuntu Sans (Ubuntu Font Licence 1.0, `licences/ubuntu-font/`).", "",
        "H.264 and AAC are covered by patents in some countries. Cisco's patent licence for OpenH264 covers only the",
        "binaries Cisco itself hands out, not this build. For private use that is normally no concern.", "",
        *table, ""]), encoding="utf-8")
    return used


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, nargs="?", default=REPO / "screenshutter")
    parser.add_argument("--extra", type=Path, action="append", default=[], help="more packages to put beside it")
    parser.add_argument("--legal", type=Path, default=REPO, help="the folder with LICENSE.md")
    options = parser.parse_args()
    shutil.rmtree(OUT, ignore_errors=True)
    for folder in (options.source, *options.extra):
        shutil.copytree(folder, OUT / "app" / folder.name, ignore=shutil.ignore_patterns("__pycache__"))
    (OUT / "app/start.py").write_text((HERE / "start.py").read_text("utf-8"), encoding="utf-8")
    python_library(OUT / "lib/python3.14")
    for name in TYPELIBS:
        copy(ROOT / f"lib/girepository-1.0/{name}.typelib", OUT / f"lib/girepository-1.0/{name}.typelib")
    for name in PLUGINS:
        copy(ROOT / f"lib/gstreamer-1.0/libgst{name}.dll", OUT / f"lib/gstreamer-1.0/libgst{name}.dll")
    copy(ROOT / "libexec/gstreamer-1.0/gst-plugin-scanner.exe", OUT / "libexec/gstreamer-1.0/gst-plugin-scanner.exe")
    started = [ROOT / path.relative_to(OUT) for path in OUT.rglob("*") if path.suffix in (".pyd", ".dll", ".exe")]
    started += [ROOT / "bin" / name for name in ("libpython3.14.dll", "libadwaita-1-0.dll", "libgirepository-2.0-0.dll", *READERS)]
    needed, windows = close_over(started)
    for path in {*needed.values(), *(p for p in started if p.parent == ROOT / "bin")}:
        copy(path, OUT / "bin" / path.name)
    schemas = OUT / "share/glib-2.0/schemas"
    for pattern in ("org.gtk.gtk4.Settings.*.xml",):
        for path in (ROOT / "share/glib-2.0/schemas").glob(pattern):
            copy(path, schemas / path.name)
    subprocess.run(["glib-compile-schemas", schemas], check=True)
    icons()
    for path in FONTS.glob("UbuntuSans[[]*.ttf"):
        copy(path, OUT / "share/fonts" / re.sub(r"\[.*\]", "", path.name))
    copy(Path("/usr/share/doc/fonts-ubuntu/copyright"), OUT / "licences/ubuntu-font/copyright.txt")
    standins({*needed.values(), *started})
    # What was copied, by where it came from: the bundle has the same folders as the package.
    taken = {ROOT / path.relative_to(OUT) for path in OUT.rglob("*") if path.is_file()}
    used = licences({path for path in taken if path.exists() and path.name not in STANDINS and "hicolor" not in path.parts})
    launcher()
    copy(options.legal / "LICENSE.md", OUT / "LICENSE.md")
    (OUT / "command").mkdir()
    (OUT / "command/screenshutter.cmd").write_text('@"%~dp0..\\bin\\ScreenShutter.com" %*\r\n', newline="")
    if sys.version_info[:2] != (3, 14):  # the .pyc files are for the bundle's Python, so this one has to be the same
        raise SystemExit(f"bundle.py needs Python 3.14 to compile for the bundle, not {sys.version.split()[0]}")
    compileall.compile_dir(OUT / "app", quiet=1, stripdir=str(OUT), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    compileall.compile_dir(OUT / "lib/python3.14", quiet=1, stripdir=str(OUT),
                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    files = [p for p in OUT.rglob("*") if p.is_file()]
    print(f"{OUT}: {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB, from {len(used)} packages")
    print("asked of Windows:", " ".join(sorted(windows)))
    largest = sorted(files, key=lambda p: -p.stat().st_size)[:14]
    print("largest:", ", ".join(f"{p.name} {p.stat().st_size / 1e6:.1f}" for p in largest))


if __name__ == "__main__":
    main()
