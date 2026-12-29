#!/bin/bash
# Makes the package for everybody on a computer: ./packaging/build-deb.sh [folder]   (default: dist)
# Needs only dpkg-deb. No administrator rights, and nothing on this computer is changed.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$HERE/dist}
ID=local.screenshutter.ScreenShutter
BIN=/usr/bin/screenshutter
LIB=/usr/share/screenshutter
. "$HERE/packaging/files.sh"

value() { python3 -I -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import screenshutter as s; print(getattr(s, sys.argv[2]))' "$HERE" "$1"; }
VERSION=$(value VERSION)
# A beta build (CI on the beta branch) says 1.4.0-beta.12. Debian sorts 1.4.0~beta.12 before 1.4.0, so the release replaces it.
PACKAGE_VERSION=${VERSION/-beta./\~beta.}
case $PACKAGE_VERSION in *-*) echo "VERSION $VERSION is neither X.Y.Z nor X.Y.Z-beta.N" >&2; exit 1 ;; esac
TERMS=$(value TERMS)
MAINTAINER="$(value CONTACT_NAME) <$(value CONTACT_ADDRESS)>"

ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT
chmod 0755 "$ROOT"
umask 022
DOC=$ROOT/usr/share/doc/screenshutter
mkdir -p "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT$LIB" "$ROOT/usr/share/applications" "$ROOT/usr/share/dbus-1/services" \
  "$ROOT/usr/share/icons/hicolor/scalable/apps" "$ROOT/usr/share/man/man1" "$DOC"

# Not windows/: the parts for Windows, which this package never loads.
(cd "$HERE" && find screenshutter -type f ! -path '*/__pycache__/*' ! -name '*.pyc' ! -path 'screenshutter/windows/*' -print0 | sort -z \
  | xargs -0 cp --parents --no-preserve=mode,ownership -t "$ROOT$LIB")
printf '%s\n' "$START" > "$ROOT$LIB/start.py"
write_command "$ROOT$BIN"
write_service "$ROOT/usr/share/dbus-1/services/$ID.service"
write_desktop "$ROOT/usr/share/applications/$ID.desktop"
cp --no-preserve=mode,ownership "$HERE/screenshutter/icons/$ID.svg" "$ROOT/usr/share/icons/hicolor/scalable/apps/"
cp --no-preserve=mode,ownership "$HERE/LICENSE.md" "$HERE/THIRD-PARTY.md" "$DOC/"
{
  echo "ScreenShutter"
  echo
  sed -n 's/^Required Notice: \(Copyright 20.*\)/\1/p' "$HERE/LICENSE.md"
  echo
  echo "$TERMS"
  echo
  echo "The terms are the PolyForm Noncommercial License 1.0.0 below."
  echo
  echo "$LIB/screenshutter/data/tessdata/eng.traineddata comes from the project tessdata_fast and is under the"
  echo "Apache License 2.0, see /usr/share/common-licenses/Apache-2.0. All parts by others: THIRD-PARTY.md."
  echo
  cat "$HERE/LICENSE.md"
} > "$DOC/copyright"
WHEN=${SOURCE_DATE_EPOCH:-$(stat -c %Y "$HERE/packaging/changelog")}
{
  if [ "$PACKAGE_VERSION" != "$VERSION" ]; then
    printf 'screenshutter (%s) unstable; urgency=medium\n\n  * Test build from the beta branch.\n\n -- %s  %s\n\n' \
      "$PACKAGE_VERSION" "$MAINTAINER" "$(LC_ALL=C date -u -R -d "@$WHEN")"
  else
    head -n 1 "$HERE/packaging/changelog" | grep -qF "($VERSION)" || { echo "packaging/changelog has nothing about $VERSION" >&2; exit 1; }
  fi
  cat "$HERE/packaging/changelog"
  echo
  echo " -- $MAINTAINER  $(LC_ALL=C date -u -R -d "@$WHEN")"
} | gzip -9n > "$DOC/changelog.gz"
sed "s/@VERSION@/$VERSION/" "$HERE/packaging/screenshutter.1" | gzip -9n > "$ROOT/usr/share/man/man1/screenshutter.1.gz"
cp --no-preserve=mode,ownership "$HERE"/packaging/{postinst,prerm,postrm} "$ROOT/DEBIAN/"
chmod 0755 "$ROOT"/DEBIAN/{postinst,prerm,postrm}

# Only what Ubuntu 26.04 has was tried, so older versions are not promised.
cat > "$ROOT/DEBIAN/control" <<EOF
Package: screenshutter
Version: $PACKAGE_VERSION
Architecture: all
Section: non-free/graphics
Priority: optional
Maintainer: $MAINTAINER
Installed-Size: $(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)
Depends: python3 (>= 3.13), python3-gi (>= 3.50), python3-gi-cairo, python3-pil, gir1.2-gtk-4.0 (>= 4.22), gir1.2-adw-1 (>= 1.9), gir1.2-pango-1.0, gir1.2-dbusmenu-glib-0.4, gir1.2-gstreamer-1.0, gstreamer1.0-pipewire, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, gstreamer1.0-plugins-bad, libglib2.0-bin, libtesseract5, libzbar0t64, xdg-desktop-portal
Recommends: gstreamer1.0-gtk4, gstreamer1.0-plugins-extra, xdg-desktop-portal-gnome
Suggests: gstreamer1.0-libav
Description: screenshots and recordings on one monitor or several
 Take an area, a monitor or everything, mark it up, hide what nobody should
 see, copy the text or a QR code out of it, measure in real pixels, and record
 the screen as a video. Made for GNOME on Wayland. Everything stays on this
 computer.
 .
$(fold -s -w 76 <<< "$TERMS" | sed 's/ *$//; s/^/ /')
EOF
(cd "$ROOT" && find usr -type f -print0 | sort -z | xargs -0 md5sum > DEBIAN/md5sums)
find "$ROOT" -exec touch -h -d "@$WHEN" {} +
mkdir -p "$OUT"
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$OUT/screenshutter_${PACKAGE_VERSION}_all.deb"
