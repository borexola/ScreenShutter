import os
import sys
import tempfile

from . import limits

# No unit test reaches GitHub: the update check goes to a port on this computer where nobody answers.
os.environ.setdefault("SCREENSHUTTER_UPDATE_TEST", "http://127.0.0.1:9")
# Temporary files on the home disk: /tmp is small and shared here, and filled up during tests (RUNBOOK 9).
TEMP = os.environ.get("SCREENSHUTTER_TEST_TMP") or os.path.join(os.path.expanduser("~"), ".cache", "screenshutter-tests", "tmp")
os.makedirs(TEMP, exist_ok=True)
for name in ("TMPDIR", "TEMP", "TMP"):
    os.environ[name] = TEMP
tempfile.tempdir = TEMP
limits.confine(limits.UNIT_GB, limits.UNIT_SECONDS, sys.orig_argv)
