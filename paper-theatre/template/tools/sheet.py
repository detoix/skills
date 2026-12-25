#!/usr/bin/env python3
"""Moments of the film on one sheet, to look at staging and movement.

  python tools/sheet.py 1.5,7,12.2                                 the feature, out/sheet.png
  python tools/sheet.py 0,.5,1,1.5 --short letter --cols 6         a vertical film
  python tools/sheet.py 40,40.1,40.2,40.3 --out out/review/step.jpg
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent


def stills(times, page, folder):
    """PNG frames in the order of time, drawn by the film's own page."""
    gpu = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))["release"].get("gpu", "on")
    result = subprocess.run(["node", "tools/render.mjs", "--page", page, "--stills", times, "--stills-dir", str(folder),
                             "--prefix", "t", "--gpu", gpu], cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        sys.exit(result.stderr[-2000:] or result.stdout[-2000:])
    return sorted(Path(folder).glob("t_*.png"), key=lambda p: float(p.stem[2:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("times", help="seconds, separated by commas")
    parser.add_argument("--short", metavar="EXPORT", help="a vertical film built by build_shorts.py, e.g. letter_social")
    parser.add_argument("--cols", type=int, default=4)
    parser.add_argument("--width", type=int, default=1920, help="width of the whole sheet")
    parser.add_argument("--out", default="out/sheet.png")
    a = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        files = stills(a.times, f"short.html?name={a.short}" if a.short else "index.html", folder)
        cell = a.width // a.cols
        images = [Image.open(f).convert("RGB") for f in files]
        height = round(cell * images[0].height / images[0].width)
        sheet = Image.new("RGB", (cell * a.cols, height * -(-len(images) // a.cols)), (20, 20, 24))
        draw = ImageDraw.Draw(sheet)
        for i, (f, im) in enumerate(zip(files, images)):
            x, y = i % a.cols * cell, i // a.cols * height
            sheet.paste(im.resize((cell - 2, height - 2), Image.LANCZOS), (x, y))
            draw.rectangle((x, y, x + 58, y + 16), fill=(0, 0, 0))
            draw.text((x + 4, y + 3), f"{float(f.stem[2:]):.2f}", fill=(255, 220, 90))
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    print(out, sheet.size)


if __name__ == "__main__":
    main()
