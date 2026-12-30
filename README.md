<div align="center">

<img src="screenshutter/icons/local.screenshutter.ScreenShutter.svg" width="128" alt="ScreenShutter icon">

# ScreenShutter

**Screenshots, marking up, copying text, measuring and screen recording.**<br>
For GNOME on Wayland, on one monitor or several. Made on Ubuntu 26.04.

</div>

ScreenShutter freezes the screen, and you drag over what you want. Mark it up, copy it, save it, or record it as a video.
It reads text and QR codes from the screen and measures in real pixels. It sits in the top bar and can take the Print key.
Everything happens on your own computer. Screenshotter was its old name.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/main-dark.png">
  <img src="docs/main-light.png" alt="The main window: Area, Monitor, Everything, Copy text, Ruler and Record, the timer, both monitors and recent pictures">
</picture>

<table>
  <tr>
    <td width="20%"><a href="docs/overlay-drag.png"><img src="docs/overlay-drag.png" alt="Dragging an area across two monitors on the frozen screen"></a><br><sub><b>Area</b>: drag, also across monitors</sub></td>
    <td width="20%"><a href="docs/editor-dark.png"><img src="docs/editor-dark.png" alt="Marking up a screenshot with arrows, boxes, text and steps"></a><br><sub><b>Marking up</b>: arrows, boxes, steps, hide</sub></td>
    <td width="20%"><a href="docs/message-text.png"><img src="docs/message-text.png" alt="Text copied from the screen, with a message saying so"></a><br><sub><b>Copy text</b>: words and QR codes</sub></td>
    <td width="20%"><a href="docs/ruler-close.png"><img src="docs/ruler-close.png" alt="The ruler measuring 1202.2 pixels, with a magnifier showing the colour under the pointer"></a><br><sub><b>Ruler</b>: pixels, angle and colour</sub></td>
    <td width="20%"><a href="docs/recording.png"><img src="docs/recording.png" alt="A screen recording running, with pause and stop"></a><br><sub><b>Recording</b>: an area, a monitor or all</sub></td>
  </tr>
</table>

*All screenshots show made-up content.*

## Try it

Install it only for yourself, without `sudo`. It changes no key and does not start with the computer. If you had
Screenshotter, its old name, it takes over that one's Print key and *Start when I sign in* (see *Install*):

```bash
./install.sh
screenshutter
```

`~/.local/share/screenshutter/uninstall.sh` takes it away again. Your pictures and videos stay.

## Install

- **Ubuntu 26.04, for everybody on the computer:** the `.deb` from
  [Releases](https://github.com/borexola/ScreenShutter/releases), from the first release on.

  ```bash
  sudo apt install ./screenshutter_1.3.1_all.deb
  sudo apt remove screenshutter        # takes it away again
  ```

- **Windows 10 and 11 (beta):** the `.msi` from [Releases](https://github.com/borexola/ScreenShutter/releases), from the
  first release on. It was tried only in a virtual machine. Untested there: several monitors, real sound, recording with
  the graphics card, dragging a picture out, installing without administrator rights, and text size on a second monitor.
- **For developers:** `./install.sh` from the source code, as in *Try it*.

If you have both on Ubuntu, your own copy is the one that runs. Installing again updates it. That waits while a picture
is not saved or a recording runs, so nothing gets lost.

Removing it gives the Print key back to what had it before, or to GNOME's own tool. The package can do that only for
people signed in at that moment; others switch *Use Print Screen* off first.

**From Screenshotter:** install ScreenShutter and start it once. It takes over the settings, the Print key and
*Start when I sign in*, then removes Screenshotter. Your pictures stay. If Screenshotter came as a package, it says to
run `sudo apt remove screenshotter`.

## Highlights

- One frozen screen for everything: area, monitor, all monitors, text, ruler or recording.
- Marking up with arrows, boxes, text, numbered steps and *Hide*. Change any mark later.
- Every screenshot is on the clipboard at once, ready to paste, also while you mark it up. *Hide* takes it off again.
- Copy text and tables from the screen. A QR code opens only when you click it.
- The same area again, with its own key.
- Recordings as MP4, with the graphics card when there is one, with or without sound.
- Several monitors of different sizes at once.
- Waits in the top bar; can start when you sign in.

## Using it

The first screenshot and the first recording each bring one question from GNOME. ScreenShutter says beforehand what to
click. After that there are no more questions.

**Print key**: in *Settings*, *Use Print Screen* puts ScreenShutter on it. Turning that off gives the key back to what
had it before, or to GNOME's own screenshot tool if that program is gone.

On the frozen screen:

| | |
| --- | --- |
| drag | take an area, also across monitors |
| click, or `1` `2` … | take that whole monitor |
| `A` | take all monitors |
| `M` | pick a monitor instead of an area |
| `T` | copy text instead of a picture |
| `U` | the ruler |
| `R` | record instead of taking a picture |
| `Enter` | the same area as last time |
| `Ctrl` while letting go | adjust the area first |
| `Esc` or right click | cancel |

![Picking an area across two monitors](docs/overlay-drag.png)

**Adjusting**: pull the edges, or use the arrow keys: one pixel each, with `Shift` they change the size. `Enter` takes it.

![Adjusting an area](docs/overlay-adjust.png)

**Copy text**: drag over words and they are on the clipboard, tables with tabs between the columns. It knows
English only, and very small or pale print comes out less well. A QR code is shown with where it leads to, and only opens
when you click. Addresses that hide where they lead have no button to open them.

![Text copied](docs/message-text.png)
![A QR code](docs/code.png)

**Timer**: *Off*, 3, 5 or 10 seconds. It counts for screenshots and recordings, also with the key, and goes back to *Off*
when you close the window.

**Same area again**: the button beside the timer, `screenshutter again`, or a key of its own in *Settings*. If a monitor
of that area is not connected, it says so and takes nothing.

**Recent**: click a picture to see it large, `←` `→` for the next one. *Copy* takes the picture; the
arrow beside it has *Copy text*, *Copy file* and *Copy path* (the path has your user name in it). You can also drag a
picture into another program, or right-click it.
Pictures can be PNG, JPEG or WebP.

![A recent picture](docs/recent-dark.png)

**Ruler**: drag to measure length, width × height and angle in real pixels. `Shift` keeps it straight or at 45°.

**Recording**: an area, a monitor or everything, as MP4 in `~/Videos/Recordings`. Stop it with the same key, in the top
bar, or in the window. Sound is off until you turn it on in *Settings*. When a command or another program starts a recording, it always
counts down for at least 3 seconds and shows a message with *Cancel*.

### Marking up

A shot opens for marking up, with *Copy* and *Save* (into `~/Pictures/Screenshots`). Saving again without a change makes no
second file. Under *After a screenshot* in
*Settings* it can be copied and saved straight away instead.

![Marking up](docs/editor-dark.png)

Every tool has a one-letter key, shown when you point at it. *Hide* puts plain blocks there; what was below is not in the
saved file.

**Changing what you drew** works with any tool: point at its line and drag, or click it. Then a small bar appears with
duplicate, to the front, to the back and delete; a right click has the same.

| | |
| --- | --- |
| drag its handles | change the size; `Shift` keeps the shape, or 45° |
| click again | the mark below it |
| `Tab`, `Shift+Tab` | go through all of them; `Ctrl+Tab` goes on to the buttons |
| arrow keys, `Delete`, `Ctrl+D` | move, delete, duplicate |
| `Ctrl` held | always draws something new, also on top of another mark |

A colour or thickness changes the selected mark; if its tool is still on, the next one gets it too.

![A selected box](docs/editor-change.png)

### In the top bar

ScreenShutter waits as an icon in the top bar. A double click opens the window, a right click the menu. Minimizing puts
the window away into the icon; closing it does too, and also sets the timer back. *Start when I sign in* in *Settings* is
off until you turn it on. *Quit* ends it.

![The menu](docs/tray-menu.png)
![While recording](docs/tray-menu-recording.png)

### Commands

```
screenshutter                        the main window
screenshutter shot                   what the key does
screenshutter area | all | monitor 2 | again
screenshutter text
screenshutter ruler
screenshutter record area | all | monitor 2 | again | pause | stop
screenshutter key [on | off]         use Print Screen, or give it back
screenshutter background             start it without a window
screenshutter silent-check           try shots without flash here; keeps no picture
screenshutter quit                   not while a marked picture is unsaved
```

### Good to know

- If ScreenShutter is stopped by force in the middle of a shot, GNOME's picture of the whole screen can stay in your Pictures
  folder. The next start removes it when it is certain that it is that picture. Otherwise it tells you and leaves the file.
- **Flash and sound**: GNOME flashes white and plays its shutter sound with every screenshot. *Without flash and sound* in
  *Settings* avoids that by taking one picture of a screen recording instead. It is faster and the same to the pixel, but
  GNOME then shows its orange sharing sign in the top bar for some seconds, and that sign is in the picture. So it is off
  until you turn it on. Only this way can the pointer be in a screenshot.
- One left click on the icon opens the menu after half a second: Ubuntu first waits whether a second click follows.
- `Super+H` minimizes like in every program, but tells ScreenShutter nothing. A double click on the icon brings it back.
- Desktops without icons in the top bar: minimizing works as usual there, and *Open ScreenShutter* is in the applications.
- Playing recordings in the window needs `gstreamer1.0-gtk4`. Without it, *Play* opens your usual player.
- Recordings use the graphics card, or OpenH264 when there is none or it is too slow. *60 pictures a second* works for one
  monitor of 3440 × 1440. Two large monitors together (4880 × 2560) got only 33 to 38 a second in our tests without an
  NVIDIA card; choose 30 for that, which works. With OpenH264 alone such a large video is also made a little smaller.

## Privacy

Pictures, recordings, copied text and settings stay on your computer. Text is read on your computer too.

The only thing that leaves it is the update check. About once a day it asks GitHub whether a newer version is out:
`https://api.github.com/repos/borexola/ScreenShutter/releases/latest`, with no cookies and no ID. GitHub then sees your
IP address and the ScreenShutter version. *Check for updates* in *Settings* turns that off; then nothing at all is sent.

A newer version shows a message with *What's new*. Nothing is downloaded until you click *Update*. Updates are protected
by GitHub's TLS and a checksum from the same release, not by a signature: a download is used only when it matches.

## Project status

ScreenShutter is made and tested on Ubuntu 26.04 with GNOME on Wayland. Other desktops are not tested.

The Windows version is a beta. It has been tried only in a virtual machine, so several monitors, real sound and
graphics-card recording on Windows are untested.

## Licence and commercial use

Free for private and other non-commercial use, source code included. For commercial use, contact Oluwabori Olaleye on GitHub: https://github.com/borexola (`40204337+borexola@users.noreply.github.com`)

The terms are in [LICENSE.md](LICENSE.md): [PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/).

## Credits

ScreenShutter uses GTK, libadwaita, GStreamer, Tesseract and other parts by others. They are listed, with their
licences, in [THIRD-PARTY.md](THIRD-PARTY.md).

## Making the package, and tests

```bash
packaging/build-deb.sh                            # dist/screenshutter_1.3.1_all.deb
python3 -B -m unittest discover -s tests -t .     # these need no screen
```

The other tests run in a private, invisible GNOME session: see `tests/nested/session.py`. They never reach the internet.
