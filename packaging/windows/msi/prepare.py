#!/usr/bin/env python3
"""Everything the MSI needs besides the bundle, in build/windows/msi: actions.dll, the licence as RTF (the installer shows only RTF),
its two pictures, and the WiX source with its build script. Runs on Linux, like bundle.py.

    prepare.py [<folder with LICENSE.md>]
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from bundle import OBJ, OUT, REPO, build  # noqa: E402

MSI = OBJ / "msi"
FONT = Path("/usr/share/fonts/truetype/ubuntu")


def rtf(markdown: str) -> str:
    """Headings bold, links as their text, paragraphs kept; nothing else of Markdown is used in the licence."""
    def escape(text):
        text = text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        return "".join(c if ord(c) < 128 else f"\\u{ord(c) if ord(c) < 32768 else ord(c) - 65536}?" for c in text)
    out = []
    for block in re.split(r"\n\s*\n", markdown.strip()):
        block = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", block)
        block = re.sub(r"<(https?://[^>]+)>", r"\1", block).replace("`", "")
        if block.startswith("#"):
            out.append("{\\b " + escape(block.lstrip("# ").strip()) + "}\\par\\par")
        elif block.strip() == "---":
            continue
        else:
            out.append(escape(" ".join(line.strip().lstrip("> ") for line in block.splitlines())) + "\\par\\par")
    return "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fnil\\fcharset0 Segoe UI;}}\\fs17\n" + "\n".join(out) + "\n}"


def pictures():
    """The banner on top of the pages (493 x 58) and the picture on the first and last one (493 x 312)."""
    icon = Image.open(OUT / "bin/ScreenShutter.png").convert("RGBA")
    font = ImageFont.truetype(str(next(FONT.glob("UbuntuSans[[]*.ttf"))), 30)
    try:
        font.set_variation_by_name("Bold")
    except (OSError, ValueError):
        pass
    banner = Image.new("RGB", (493, 58), "white")
    banner.paste(icon.resize((40, 40), Image.LANCZOS), (440, 9), icon.resize((40, 40), Image.LANCZOS))
    banner.save(MSI / "banner.bmp")
    dialog = Image.new("RGB", (493, 312), "white")
    side = Image.new("RGB", (164, 312), (108, 76, 230))  # the left part, where the text is not
    top = Image.new("RGB", (164, 312), (78, 52, 196))
    side.paste(top, (0, 0), Image.linear_gradient("L").resize((164, 312)))
    dialog.paste(side, (0, 0))
    big = icon.resize((96, 96), Image.LANCZOS)
    plate = Image.new("RGBA", (112, 112), (0, 0, 0, 0))
    ImageDraw.Draw(plate).rounded_rectangle((0, 0, 111, 111), 22, fill="white")
    dialog.paste(plate, (26, 40), plate)
    dialog.paste(big, (34, 48), big)
    ImageDraw.Draw(dialog).text((82, 190), "Screen\nShutter", font=font, fill="white", anchor="ma", align="center")
    dialog.save(MSI / "dialog.bmp")


def main():
    legal = Path(sys.argv[1]) if sys.argv[1:] else REPO
    shutil.rmtree(MSI, ignore_errors=True)
    work = MSI / "actions"
    work.mkdir(parents=True)
    shutil.copy2(HERE / "actions.c", work)
    build(work, "x86_64-w64-mingw32ucrt-gcc -shared -Os -s -Wall -Wextra -Werror -municode -static-libgcc "
                "actions.c -o actions.dll -lmsi")
    shutil.move(work / "actions.dll", MSI / "actions.dll")
    shutil.rmtree(work)
    (MSI / "licence.rtf").write_text(rtf((legal / "LICENSE.md").read_text("utf-8")), "ascii")
    pictures()
    for name in ("ScreenShutter.wxs", "build-msi.ps1"):
        shutil.copy2(HERE / name, MSI / name)
    print(f"{MSI}: " + ", ".join(sorted(p.name for p in MSI.iterdir())))


if __name__ == "__main__":
    main()
