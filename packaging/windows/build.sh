#!/usr/bin/env bash
# The Windows program, made on Linux: the MSYS2 packages (checked), the bundle (with the GPL guard), the MSI's own files and
# the unit tests for Windows, all in build/windows (or $SCREENSHUTTER_WINDOWS_BUILD). The MSI itself is made on Windows by
# msi/build-msi.ps1. Needs Python 3.14, Pillow, PyGObject with Rsvg, docker, zstd, gpgv, glib-compile-schemas, objdump.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
docker image inspect screenshutter-win-build >/dev/null 2>&1 || docker build -q -t screenshutter-win-build .
[ "${FETCH:-1}" = 0 ] || python3 fetch.py
python3 bundle.py | { grep -v "^asked\|^largest" || true; }
python3 msi/prepare.py
python3 unit.py
