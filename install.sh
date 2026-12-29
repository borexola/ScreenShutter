#!/bin/bash
# Installs ScreenShutter for this user only: everything goes under ~/.local, no administrator rights are needed.
# It does not touch any shortcut key, does not start with the computer, and changes no other program. Over Screenshotter,
# the old name, it starts once: then ScreenShutter takes over that one's settings, keys and start at sign-in.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ID=local.screenshutter.ScreenShutter
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
LIB="$DATA/screenshutter/lib"
BIN="$HOME/.local/bin/screenshutter"
. "$HERE/packaging/files.sh"
if [[ "$DATA$HOME" == *[\\[:cntrl:]]* ]]; then
  echo "The name of your home folder has a sign in it that the desktop cannot use in commands. Nothing was installed." >&2
  exit 1
fi

/usr/bin/python3 -I - <<'PY' || { echo "Something ScreenShutter needs is missing (see above). Nothing was installed."; exit 1; }
import gi
for name, version, package in (("Gtk", "4.0", "gir1.2-gtk-4.0"), ("Adw", "1", "gir1.2-adw-1"),
                               ("PangoCairo", "1.0", "gir1.2-pango-1.0")):
    try:
        gi.require_version(name, version)
    except ValueError:
        raise SystemExit(f"Missing: {package}")
try:
    gi.require_version("cairo", "1.0")
    import cairo, PIL
    from gi.repository import cairo as _
except (ImportError, ValueError) as error:
    raise SystemExit(f"Missing: python3-pil, python3-gi-cairo ({error})")
PY

# A version that is still running has to end first. Nothing that is not saved is thrown away for that.
refuse() { echo "Not installed, nothing was changed: $1" >&2; exit 1; }
ask() { gdbus call --session --timeout 10 --dest "$1" --object-path "$2" --method "$3" "$4" 2>/dev/null || true; }
was_running=no
if [ "$(ask org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner "$ID")" = "(true,)" ]; then
  was_running=yes  # then it runs again afterwards
  case "$(ask "$ID" "/${ID//.//}" org.gtk.Actions.Describe recording)" in
    *"[<true>]"*) recording=yes ;;
    *"[<false>]"*) recording=no ;;
    *) recording=$([ -f "${XDG_STATE_HOME:-$HOME/.local/state}/screenshutter/recording.json" ] && echo yes || echo no) ;;  # 1.1
  esac
  if [ "$recording" = yes ]; then
    refuse "a recording is running or being saved. Stop it first (screenshutter record stop), then try again."
  fi
  if [[ "$(ask "$ID" "/${ID//.//}" org.gtk.Actions.Describe quit)" == *"[<"* ]]; then
    "$BIN" quit || refuse "see above."
  else  # version 1.0 throws unsaved pictures away without a word, so none of its windows may be open
    if gdbus introspect --session --dest "$ID" --object-path "/${ID//.//}/window" 2>/dev/null | grep -Eq 'node [0-9]+ '; then
      refuse "ScreenShutter has a window open. Save your picture and close its windows, then try again.
If you see no window: open ScreenShutter from the applications, close it again, then try again."
    fi
    "$BIN" quit >/dev/null 2>&1 || true
  fi
fi
rm -rf "$LIB"
mkdir -p "$LIB" "$(dirname "$BIN")" "$DATA/applications" "$DATA/dbus-1/services" "$DATA/icons/hicolor/scalable/apps"
cp -r "$HERE/screenshutter" "$LIB/"
cp "$HERE/uninstall.sh" "$HERE/LICENSE.md" "$HERE/THIRD-PARTY.md" "$DATA/screenshutter/"
rm -rf "$LIB/screenshutter/__pycache__" "$LIB/screenshutter/windows"  # windows/: never loaded on Linux
printf '%s\n' "$START" > "$LIB/start.py"
/usr/bin/python3 -I -m compileall -q "$LIB"
install -m 0644 "$HERE/screenshutter/icons/$ID.svg" "$DATA/icons/hicolor/scalable/apps/$ID.svg"

write_command "$BIN"
write_service "$DATA/dbus-1/services/$ID.service"
write_desktop "$DATA/applications/$ID.desktop"

# Only refreshed when there is one already: a new one would hide icons that other programs add later.
if [ -f "$DATA/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null; then
  gtk-update-icon-cache -q -f -t "$DATA/icons/hicolor" 2>/dev/null || true
fi
# The session's D-Bus reads its list of services when it starts; this makes it look again.
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
  --method org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
echo "Installed $("$BIN" --version)."
echo "Open it from the applications, or run: screenshutter"
if [ -f "$DATA/screenshotter/uninstall.sh" ] || [ -d "${XDG_CONFIG_HOME:-$HOME/.config}/screenshotter" ]; then
  echo "Screenshotter is its old name. ScreenShutter now takes over its settings, keys and start at sign-in, then removes it."
  "$BIN" background >/dev/null 2>&1 || true
elif [ "$was_running" = yes ]; then
  "$BIN" background >/dev/null 2>&1 || true  # as at sign-in: in the top bar, without a window
  echo "It was running before, so it runs again in the background."
fi
