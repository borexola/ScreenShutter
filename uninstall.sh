#!/bin/bash
# Takes ScreenShutter away again. A shortcut key it uses is given back to what had it before.
# Your screenshots and recordings stay. Settings stay too, unless you add: --settings
set -euo pipefail
ID=local.screenshutter.ScreenShutter
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/screenshutter"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/screenshutter"
BIN="$HOME/.local/bin/screenshutter"

# Only the program itself knows: a note about a recording also stays behind after the computer lost its power.
if gdbus call --session --timeout 10 --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
    --method org.freedesktop.DBus.NameHasOwner "$ID" 2>/dev/null | grep -q true \
    && gdbus call --session --timeout 10 --dest "$ID" --object-path "/${ID//.//}" \
    --method org.gtk.Actions.Describe recording 2>/dev/null | grep -qF "[<true>]"; then
  echo "A recording is still running or being saved. Stop it first (screenshutter record stop), then try again."
  exit 1
fi
if [ -x "$BIN" ]; then
  "$BIN" quit >/dev/null || { echo "Nothing was removed."; exit 1; }
  if [ -f "$CONFIG/key-before.json" ] || [ -f "$CONFIG/key-again-before.json" ]; then "$BIN" key off || true; fi
fi
rm -f "$BIN" "$DATA/dbus-1/services/$ID.service" "$DATA/applications/$ID.desktop" \
  "$DATA/icons/hicolor/scalable/apps/$ID.svg"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$ID.desktop"  # from the switch "Start when I sign in"
if grep -qsF "$BIN" "$AUTOSTART"; then rm -f "$AUTOSTART"; fi
rm -rf "$DATA/screenshutter/lib"
rm -f "$DATA/screenshutter/uninstall.sh" "$DATA/screenshutter/LICENSE.md" "$DATA/screenshutter/THIRD-PARTY.md"
if [ -f "$STATE/recording.json" ]; then
  echo "A recording that was cut short stays as it is, an MKV in your folder for recordings. It can be played."
fi
rm -f "$STATE/recording.json" "$STATE/capture.json" "$STATE/updates.json"
rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/screenshutter/updates"  # downloaded updates
rmdir "$DATA/screenshutter" "$STATE" "$DATA/dbus-1/services" "$DATA/dbus-1" 2>/dev/null || true  # only empty ones
if [ "${1:-}" = "--settings" ]; then
  rm -f "$CONFIG/settings.json" "$CONFIG/share-token" "$CONFIG/key-before.json" "$CONFIG/areas.json" \
    "$CONFIG/key-again-before.json"
  rmdir "$CONFIG" 2>/dev/null || true
fi
# Only refreshed when there is one already: a new one would hide icons that other programs add later.
if [ -f "$DATA/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null; then
  gtk-update-icon-cache -q -f -t "$DATA/icons/hicolor" 2>/dev/null || true
fi
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
  --method org.freedesktop.DBus.ReloadConfig >/dev/null 2>&1 || true
echo "ScreenShutter is removed. Your pictures and videos are still there."
