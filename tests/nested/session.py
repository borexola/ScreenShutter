"""A private GNOME session for the tests: own home, own settings, own D-Bus, two made-up monitors, no window on the
real screen. Nothing of the real desktop is read, shown or changed.

Used by run.sh. The monitors copy a real layout that is awkward on purpose: a wide one, and a taller one turned on
its side next to it, so the picture of "everything" has empty corners.
"""
from __future__ import annotations

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("SCREENSHUTTER_NESTED") or Path.home() / ".cache/screenshutter-tests/nested")  # not /tmp: too small
APP_ID = "local.screenshutter.ScreenShutter"
MIN_AVAILABLE_GIB = 12

# (x, y, width, height of the panel itself, transform, scale); transform 3 = turned 270 degrees
LAYOUT = (
    dict(connector="Meta-0", mode=(3440, 1440), x=0, y=577, transform=0, scale=1.0, primary=True),
    dict(connector="Meta-1", mode=(2560, 1440), x=3440, y=0, transform=3, scale=1.0, primary=False),
)


def available_gib() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 1024 / 1024
    return 0.0


def private_environment(use_gpu: bool = False) -> dict:
    home, runtime = ROOT / "home", ROOT / "run"
    env = {
        "HOME": str(home), "XDG_RUNTIME_DIR": str(runtime), "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"), "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_STATE_HOME": str(home / ".local/state"),
        "XDG_DATA_DIRS": "/usr/share/gnome:/usr/local/share:/usr/share", "XDG_CONFIG_DIRS": "/etc/xdg",
        "XDG_CURRENT_DESKTOP": "GNOME", "XDG_SESSION_TYPE": "wayland", "XDG_SESSION_DESKTOP": "gnome",
        "PATH": f"{home}/.local/bin:/usr/bin:/bin", "LANG": "en_US.UTF-8", "USER": "tester", "LOGNAME": "tester",
        "SHELL": "/bin/sh", "TMPDIR": str(ROOT / "tmp"), "GSK_RENDERER": "cairo", "NO_AT_BRIDGE": "1",
        "GTK_A11Y": "none", "GVFS_DISABLE_FUSE": "1", "PYTHONDONTWRITEBYTECODE": "1", "SCREENSHUTTER_NESTED": str(ROOT),
        # A system bus with nobody on it: the session cannot reach the real power, login or network services.
        "DBUS_SYSTEM_BUS_ADDRESS": f"unix:path={runtime}/system_bus",
        "PULSE_SERVER": f"unix:{runtime}/pulse/native", "PIPEWIRE_RUNTIME_DIR": str(runtime),
        # The update check never reaches GitHub from a test: a stand-in on this computer, or a port where nobody answers.
        "SCREENSHUTTER_UPDATE_TEST": os.environ.get("SCREENSHUTTER_UPDATE_TEST", "http://127.0.0.1:9"),
    }
    if use_gpu:
        env.pop("GSK_RENDERER")
    else:  # software drawing, so a game on the real screen keeps the graphics card to itself
        env.update({"__EGL_VENDOR_LIBRARY_FILENAMES": "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
                    "LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe", "LP_NUM_THREADS": "8"})
    return env


def prepare() -> None:
    if ROOT.exists():
        subprocess.run(["fusermount3", "-uzq", str(ROOT / "run/doc")], stderr=subprocess.DEVNULL)  # of a stopped run
        shutil.rmtree(ROOT)
    for part in ("home/.config", "home/.local/share/applications", "home/.cache", "home/Pictures", "run", "tmp", "out"):
        (ROOT / part).mkdir(parents=True)
    (ROOT / "run").chmod(0o700)
    # Most tests look at the saved file, so they do not use the default, which opens the shot for marking up.
    (ROOT / "home/.config/screenshutter").mkdir()
    (ROOT / "home/.config/screenshutter/settings.json").write_text('{"after": "copy-save"}')
    (ROOT / "home/.config/user-dirs.dirs").write_text('XDG_PICTURES_DIR="$HOME/Pictures"\n')


# No real microphone, speaker or camera: only a made-up speaker and a made-up microphone that are silent.
SOUND = {
    "pipewire/pipewire.conf.d/test.conf": """context.objects = [
      { factory = adapter args = { factory.name = support.null-audio-sink node.name = test-speaker
          media.class = Audio/Sink audio.position = [ FL FR ] monitor.channel-volumes = false } }
      { factory = adapter args = { factory.name = support.null-audio-sink node.name = test-microphone
          media.class = Audio/Source/Virtual audio.position = [ FL FR ] } }
    ]""",
    "wireplumber/wireplumber.conf.d/test.conf": """wireplumber.profiles = { main = {
      hardware.audio = disabled hardware.bluetooth = disabled hardware.video-capture = disabled } }""",
}


class Session:
    """Runs inside dbus-run-session. Starts the Shell, waits for it, sets the monitors up, and stops it all again."""

    def __init__(self, layout=LAYOUT):
        self.layout = layout
        self.processes: list[subprocess.Popen] = []

    def start(self, argv, log: str, **extra) -> subprocess.Popen:
        handle = open(ROOT / "out" / log, "ab")
        process = subprocess.Popen(argv, stdout=handle, stderr=handle, start_new_session=True, **extra)
        self.processes.append(process)
        return process

    def __enter__(self):
        from gi.repository import Gio, GLib
        self.start(["dbus-daemon", "--session", "--nofork", f"--address={os.environ['DBUS_SYSTEM_BUS_ADDRESS']}"],
                   "system-bus.log")
        for name, text in SOUND.items():
            path = ROOT / "home/.config" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        for program in ("pipewire", "wireplumber", "pipewire-pulse"):
            self.start([program], program + ".log")
            if program == "pipewire":
                self.wait_until((ROOT / "run/pipewire-0").exists, 10, "PipeWire")
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        quiet = {"org.gnome.desktop.interface": {"color-scheme": "'prefer-dark'", "font-name": "'Ubuntu Sans 11'"},
                 "org.gnome.shell": {"welcome-dialog-last-shown-version": "'99'", "disable-user-extensions": "false",
                                     "enabled-extensions": "['ubuntu-appindicators@ubuntu.com']"},
                 "org.gnome.desktop.screensaver": {"lock-enabled": "false"},
                 "org.gnome.desktop.lockdown": {"disable-lock-screen": "true"},
                 "org.gnome.desktop.notifications": {"show-banners": "false"},  # GNOME's own at the start
                 "org.gnome.desktop.session": {"idle-delay": "uint32 0"}}
        for schema, keys in quiet.items():
            settings = Gio.Settings.new(schema)
            for key, value in keys.items():
                settings.set_value(key, GLib.Variant.parse(None, value))
        Gio.Settings.sync()
        argv = ["gnome-shell", "--headless", "--wayland", "--no-x11", "--wayland-display=screenshutter-test",
                "--force-animations"]
        for monitor in self.layout:
            argv += ["--virtual-monitor", "{}x{}".format(*monitor["mode"])]
        self.start(argv, "shell.log")
        os.environ["WAYLAND_DISPLAY"] = "screenshutter-test"
        self.wait_for_name(bus, "org.gnome.Mutter.DisplayConfig")
        self.wait_for_name(bus, "org.gnome.Shell.Screenshot")
        self.arrange(self.layout)
        self.wait_until(lambda: self.shell_ready(bus), 30, "the Shell to finish starting")
        return self

    @staticmethod
    def wait_until(check, seconds: float, what: str):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            value = check()
            if value:
                return value
            time.sleep(0.05)
        raise TimeoutError(f"waited {seconds} s for {what}")

    def wait_for_name(self, bus, name: str, seconds: float = 40):
        from gi.repository import Gio, GLib
        self.wait_until(lambda: bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
            GLib.Variant("(s)", (name,)), None, Gio.DBusCallFlags.NONE, 2000, None).unpack()[0], seconds, name)

    @staticmethod
    def shell_ready(bus) -> bool:
        from gi.repository import Gio, GLib
        try:
            bus.call_sync("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Get",
                          GLib.Variant("(ss)", ("org.gnome.Shell", "ShellVersion")), None,
                          Gio.DBusCallFlags.NONE, 2000, None)
            return True
        except GLib.Error:
            return False

    @staticmethod
    def arrange(layout) -> None:
        """Position, turn and scale the monitors, the way the Displays page does it."""
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)

        def call(method, parameters=None):
            return bus.call_sync("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
                                 "org.gnome.Mutter.DisplayConfig", method, parameters, None,
                                 Gio.DBusCallFlags.NONE, 10000, None)

        serial, monitors, _, _ = call("GetCurrentState").unpack()
        modes = {names[0]: next(mode[0] for mode in available if mode[6].get("is-current") or True)
                 for names, available, _ in monitors}
        wanted = [(m["x"], m["y"], m["scale"], m["transform"], m["primary"], [(m["connector"], modes[m["connector"]], {})])
                  for m in layout]
        call("ApplyMonitorsConfig", GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, wanted, {})))
        time.sleep(0.5)

    def __exit__(self, *_):
        for process in reversed(self.processes):
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        for process in reversed(self.processes):
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)


def main() -> int:
    """session.py <script> [arguments]: run a test script inside a fresh private session."""
    sys.path.insert(1, str(Path(__file__).resolve().parents[1]))
    import limits
    limits.confine(limits.SESSION_GB, 0, [sys.executable, "-B", *sys.argv])  # its time limit starts when its turn comes, below
    if available_gib() < MIN_AVAILABLE_GIB:
        print(f"Not started: only {available_gib():.0f} GiB of memory is available, {MIN_AVAILABLE_GIB} is the limit.")
        return 3
    ROOT.parent.mkdir(parents=True, exist_ok=True)
    only_one = open(ROOT.with_name(ROOT.name + ".lock"), "w")  # two at once would wipe each other's folder
    fcntl.flock(only_one, fcntl.LOCK_EX)
    prepare()
    env = private_environment(use_gpu=os.environ.get("SCREENSHUTTER_TEST_GPU") == "1")
    for name in ("SCREENSHUTTER_TEST_GPU", "SCREENSHUTTER_KEEP", "SCREENSHUTTER_DOCS", "SCREENSHUTTER_OLD", "SCREENSHUTTER_PACKAGE", "SCREENSHUTTER_PROJECT", "SCREENSHUTTER_OLD_SOURCE",
                 "TIMES", "CUDA_VISIBLE_DEVICES"):
        if name in os.environ:
            env[name] = os.environ[name]
    process = subprocess.Popen(["dbus-run-session", "--", sys.executable, "-B", *sys.argv[1:]], env=env,
                               start_new_session=True, cwd=str(ROOT))
    try:
        return process.wait(float(os.environ.get("SCREENSHUTTER_TIMEOUT", "300")))
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        print("The test took too long and was stopped.")
        return 4
    finally:
        # Everything started in here carries the private runtime folder in its environment; stop only those.
        mark = f"XDG_RUNTIME_DIR={ROOT / 'run'}".encode()
        for sig in (signal.SIGTERM, signal.SIGKILL):
            left = [int(p.name) for p in Path("/proc").iterdir() if p.name.isdigit() and int(p.name) != os.getpid()
                    and mark in _environ(p)]
            for pid in left:
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
            if left:
                time.sleep(1)


def _environ(process: Path) -> list:
    try:
        return (process / "environ").read_bytes().split(b"\0")
    except OSError:
        return []


if __name__ == "__main__":
    raise SystemExit(main())
