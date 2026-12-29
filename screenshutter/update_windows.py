"""Windows side of an update: the checked .msi is handed to Windows Installer.

For the Windows port: `kind()` names the asset (the one `.msi` of the release, with `<name>.msi.sha256`), `install(path)`
gets a file already checked against that checksum. Then ScreenShutter quits, as with Quit."""
from __future__ import annotations

import subprocess
from pathlib import Path


QUIT_AFTER = True


def kind() -> str:
    return "msi"


def install(package: Path) -> None:
    """Starts the installer and returns."""
    subprocess.Popen(["msiexec.exe", "/i", str(package)], close_fds=True)
