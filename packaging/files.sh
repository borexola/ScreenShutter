# The small files around the program, the same for install.sh (one person) and build-deb.sh (everybody).
# Needs: ID, BIN (the command as it will be called), LIB (the folder with start.py, as it will be when installed).

START='import os
import sys

# With -I Python looks for modules only where it is told: nothing that lies in the current folder is ever run.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from screenshutter.__main__ import main

raise SystemExit(main(sys.argv[1:]))'

# A home folder can have a quote mark in its name, and each of these files has its own way to write one.
sh_quote() { printf "'%s'" "${1//\'/\'\"\'\"\'}"; }  # for a shell, and for D-Bus, which reads it the same way
desktop_quote() {  # for Exec= of a desktop file: once for its quotes, and once more for its text
  local text=$1 sign
  for sign in '"' '`' '$'; do text=${text//"$sign"/"\\\\$sign"}; done
  printf '"%s"' "${text//%/%%}"
}

write_command() {
  cat > "$1" <<EOF
#!/bin/sh
# ScreenShutter. The everyday commands go straight to the program in the background; everything else, and the case
# that there is none, is for start.py.
ask() {
  gdbus call --session --timeout 25 --dest $ID --object-path /${ID//.//} \\
    --method org.freedesktop.Application.ActivateAction "\$1" "\$2" \\
    "{'activation-token': <'\${XDG_ACTIVATION_TOKEN:-}'>}" >/dev/null 2>&1
}
case "\$*" in
  shot|ruler) ask "\$1" "@av []" && exit 0 ;;
  area|all|monitor|text|again) ask take "[<'\$1'>]" && exit 0 ;;
esac
exec /usr/bin/python3 -I $(sh_quote "$LIB/start.py") "\$@"
EOF
  chmod 0755 "$1"
}

write_service() {
  cat > "$1" <<EOF
[D-BUS Service]
Name=$ID
Exec=/usr/bin/python3 -I $(sh_quote "$LIB/start.py") --service
EOF
}

write_desktop() {
  cat > "$1" <<EOF
[Desktop Entry]
Type=Application
Name=ScreenShutter
GenericName=Screenshots and recordings
Comment=Take, mark up and measure screenshots, and record the screen, on one or several monitors
Exec=$(desktop_quote "$BIN")
Icon=$ID
Terminal=false
Categories=Utility;
Keywords=screenshot;screen;capture;record;ruler;annotate;monitor;ocr;text;qr;
StartupNotify=true
DBusActivatable=true
X-GNOME-UsesNotifications=true
Actions=pick-area;choose-record;copy-text;ruler;

[Desktop Action pick-area]
Name=Take a screenshot
Exec=$(desktop_quote "$BIN") area

[Desktop Action choose-record]
Name=Record the screen
Exec=$(desktop_quote "$BIN") record

[Desktop Action copy-text]
Name=Copy text from the screen
Exec=$(desktop_quote "$BIN") text

[Desktop Action ruler]
Name=Ruler
Exec=$(desktop_quote "$BIN") ruler
EOF
}
