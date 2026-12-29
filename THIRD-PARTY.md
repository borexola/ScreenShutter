# Parts by others

ScreenShutter itself is under the [PolyForm Noncommercial License 1.0.0](LICENSE.md). The parts below belong to others and
keep their own licences, which also allow commercial use.

## Comes with ScreenShutter

| Part | What for | Licence |
| --- | --- | --- |
| English data of [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) (`screenshutter/data/tessdata/`) | reading text | Apache-2.0, text beside it |

The icons were drawn for ScreenShutter.

## Used when it is on your computer

None of this comes with ScreenShutter. Your system installs and updates it.

| Part | What for | Licence |
| --- | --- | --- |
| Python | runs the program | PSF |
| PyGObject | GTK and GStreamer from Python | LGPL-2.1 or later |
| pycairo, cairo | drawing | LGPL-2.1 or MPL-1.1 |
| GTK 4, GLib | windows | LGPL-2.1 or later |
| libadwaita | windows | LGPL-2.1 or later |
| Pango | text in pictures | LGPL-2 or later |
| Pillow | pictures | MIT-CMU (HPND) |
| libdbusmenu | the menu in the top bar | LGPL-2.1 or LGPL-3 |
| Tesseract | reading text | Apache-2.0 |
| Leptonica | used by Tesseract | BSD-2-Clause |
| ZBar | reading QR codes | LGPL-2.1 or later |
| GStreamer and its plugins | recording and playing | LGPL-2 or later, some plugins under other licences |
| PipeWire | the picture of the screen | MIT, its GStreamer plugin also |
| OpenH264 | H.264 video | BSD-2-Clause |
| VisualOn AAC encoder | sound in recordings | Apache-2.0 |

## Used only when there is nothing else

| Part | What for | Licence |
| --- | --- | --- |
| x264, in `gstreamer1.0-plugins-ugly` | video when no graphics card can do it and the picture is too large or too fast for OpenH264 | GPL-2 or later |
| FFmpeg, in `gstreamer1.0-libav` | playing recordings, and sound when the VisualOn encoder is missing | LGPL-2.1 or GPL-2 or later, depending on how it was built |

ScreenShutter does not contain these two, does not need them and does not install them. The package only suggests FFmpeg.

H.264, H.265 and AAC are covered by patents in some countries. For private use that is normally no concern; whoever
offers videos or encoders commercially should look into it.
