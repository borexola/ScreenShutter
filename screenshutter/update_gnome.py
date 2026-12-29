"""Linux side of an update: the package goes to the system's software installer, an own copy gets the release page."""
from __future__ import annotations

from pathlib import Path

from gi.repository import Gio

from . import handover, paths


def kind() -> str:
    """"deb" for the package for everybody, "own" for a copy from install.sh, which is updated the same way."""
    return "deb" if paths.program() == paths.FOR_EVERYBODY else "own"


def open_page(url: str) -> None:
    Gio.AppInfo.launch_default_for_uri(url, handover.launch())


def install(package: Path) -> None:
    """Opened with the program that installs packages here (App Center, GNOME Software). It asks for the password itself."""
    found = Gio.AppInfo.get_default_for_type("application/vnd.debian.binary-package", False)
    if found is None:
        raise OSError("No program here installs packages. The file is in " + str(package.parent))
    found.launch([Gio.File.new_for_path(str(package))], handover.launch())
