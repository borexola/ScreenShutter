import faulthandler, os, sys
here = os.path.dirname(os.environ.pop("SCREENSHUTTER_RUN")); sys.path.insert(0, os.path.join(here, "unit"))  # no child runs it again
import unittest, PIL
os.add_dll_directory(os.path.join(here, "unit", "pil")); PIL.__path__.append(os.path.join(here, "unit", "pil"))  # only the tests draw text with it
# A test that hangs shows where, and the run ends (the Linux limits of tests/limits.py do not exist here).
faulthandler.dump_traceback_later(int(os.environ.get("SCREENSHUTTER_UNIT_SECONDS", "900")), exit=True)
sys.argv = ["unittest", "discover", "-v", "-s", os.path.join(here, "unit", "tests"), "-t", os.path.join(here, "unit")]
unittest.main(module=None)
