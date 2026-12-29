"""What the installer leaves to the program itself, run hidden by the MSI on a real uninstall (not on an upgrade):

    ScreenShutter.com --removed   gives Print Screen back as it was, removes the start at sign-in and what Windows keeps
                                  about the program's messages, and the last update's download. Pictures,
                                  recordings and settings stay.
    ScreenShutter.com --forget    the settings too, only when the owner chose that.

The MSI itself makes and removes the files, the Start menu entry, the Path entry and the one under Installed apps
(packaging/windows/msi/ScreenShutter.wxs). Everything is for this user only."""
from __future__ import annotations

import os
import shutil
import winreg
from pathlib import Path

from .. import APP_ID, APP_NAME
from .. import settings as options
from .shortcut import Shortcut
from .start import again_path, record_path


def removed() -> int:
    Shortcut(again_path(), None, number=2).turn_off()
    shortcut = Shortcut(record_path(), None)  # it does not ask whether the owner wants the start at sign-in: it goes
    shortcut.turn_off()
    shortcut.update_start()
    for place in (r"Software\Classes\AppUserModelId", r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings",
                  r"Software\Microsoft\Windows\CurrentVersion\PushNotifications\Backup"):
        try:  # who sends the messages, and what Windows remembers about them
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{place}\{APP_ID}")
        except OSError:
            pass
    try:  # Windows' note that it told about a new program starting at sign-in
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\RunNotification", 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, f"StartupTNoti{APP_NAME}")
    except OSError:
        pass
    shutil.rmtree(options.state_dir(), ignore_errors=True)
    from gi.repository import GLib
    shutil.rmtree(Path(GLib.get_user_cache_dir()) / "screenshutter", ignore_errors=True)  # the update's download
    return 0


def forget() -> int:
    folder = options.config_dir()
    for name in ("settings.json", "settings.json.new", "key-before.json", "key-again-before.json",
                 "start-at-sign-in.json", "areas.json"):
        (folder / name).unlink(missing_ok=True)
    try:
        os.rmdir(folder)
    except OSError:
        pass
    return 0


WORK = {"--removed": removed, "--forget": forget}
