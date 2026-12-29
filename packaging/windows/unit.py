#!/usr/bin/env python3
"""The unit tests for Windows, beside the bundle but not in it: build/windows/unit/unit with the tests (tests/), Python's
unittest (the bundle leaves it out) and the two parts of Pillow that only the tests use to draw text. Run on Windows with
the bundle's own Python (unit-run.py, copied there as unit.py):

    set SCREENSHUTTER_RUN=<this folder>\\unit.py
    <bundle>\\bin\\ScreenShutter.com
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from bundle import OBJ, REPO, ROOT  # noqa: E402

UNIT = OBJ / "unit"


def main():
    shutil.rmtree(UNIT, ignore_errors=True)
    inner = UNIT / "unit"
    shutil.copytree(REPO / "tests", inner / "tests", ignore=shutil.ignore_patterns("__pycache__", "nested"))
    shutil.copytree(ROOT / "lib/python3.14/unittest", inner / "unittest", ignore=shutil.ignore_patterns("__pycache__"))
    (inner / "pil").mkdir()
    for part in (*(ROOT / "lib/python3.14/site-packages/PIL").glob("_imagingft.cp*.pyd"), ROOT / "bin/libraqm-0.dll"):
        shutil.copy2(part, inner / "pil")
    shutil.copy2(HERE / "unit-run.py", UNIT / "unit.py")
    shutil.copy2(REPO / "README.md", inner / "README.md")  # test_terms compares it with the program
    print(f"{UNIT}: {sum(1 for _ in inner.rglob('test_*.py'))} test files")


if __name__ == "__main__":
    main()
