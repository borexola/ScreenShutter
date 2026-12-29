"""Started by ScreenShutter.exe. Python runs isolated, so the program's own folder has to be named here."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("GSK_RENDERER", "")
if not os.environ["GSK_RENDERER"]:
    del os.environ["GSK_RENDERER"]
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"  # there is none on Windows, and GLib would look for its program
if os.environ.get("LOCALAPPDATA"):  # GStreamer's list of its parts: with our other files, so it can go with them
    os.environ["GST_REGISTRY"] = os.path.join(os.environ["LOCALAPPDATA"], "screenshutter", "gstreamer.bin")
if sys.stdout is None:  # a program without a console has no place to write to
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

if os.environ.get("SCREENSHUTTER_RUN"):  # the tests run their own scripts with this same Python
    import runpy
    runpy.run_path(os.environ["SCREENSHUTTER_RUN"], run_name="__main__")
elif sys.argv[1:] in (["--removed"], ["--forget"]):  # from the installer
    from screenshutter.windows.setup import WORK
    raise SystemExit(WORK[sys.argv[1]]())
else:
    from screenshutter.__main__ import main
    raise SystemExit(main(sys.argv[1:]))
