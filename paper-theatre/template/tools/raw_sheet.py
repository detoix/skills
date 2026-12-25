#!/usr/bin/env python3
"""Contact sheets of the raw images on a mid-grey board, to check style, transparency and likeness.

  python tools/raw_sheet.py                                         everything, out/raw_sheet.png
  python tools/raw_sheet.py queen guard --cell 700 --cols 3         a close look at a few

Images listed in prompts/refs.json ({"queen": ["research/ref/coin.jpg"]}) also go beside their references on
out/ref_sheet.png, to compare them with the person, place, object or species they show.
"""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
BOARD = (92, 104, 118)


def grid(files, cell, cols):
    sheet = Image.new("RGB", (cols * cell, -(-len(files) // cols) * (cell + 24)), BOARD)
    draw = ImageDraw.Draw(sheet)
    for i, f in enumerate(files):
        im = Image.open(f)
        size, im = im.size, im.convert("RGBA")
        clear = im.getchannel("A").histogram()[0] / (size[0] * size[1])
        im.thumbnail((cell - 16, cell - 16), Image.LANCZOS)
        x, y = i % cols * cell, i // cols * (cell + 24)
        sheet.paste(im, (x + (cell - im.width) // 2, y + (cell - im.height) // 2), im)
        draw.text((x + 6, y + cell + 4), f"{f.stem}  {size[0]}x{size[1]}  empty {clear:.0%}", fill=(255, 255, 255))
    return sheet


def beside_references(files, refs, height=300):
    strips = []
    for f in files:
        if f.stem not in refs:
            continue
        images = []
        for path in [f] + [ROOT / r for r in refs[f.stem]]:
            im = Image.open(path).convert("RGBA")
            im = im.resize((max(1, im.width * height // im.height), height), Image.LANCZOS)
            board = Image.new("RGB", im.size, BOARD)
            board.paste(im, (0, 0), im)
            images.append(board)
        strip = Image.new("RGB", (sum(im.width + 12 for im in images), height + 22), "white")
        x = 0
        for im in images:
            strip.paste(im, (x, 0))
            x += im.width + 12
        ImageDraw.Draw(strip).text((4, height + 4), f"{f.stem}  vs  " + ", ".join(Path(r).name for r in refs[f.stem]), fill=(0, 0, 0))
        strips.append(strip)
    if not strips:
        return None
    sheet = Image.new("RGB", (max(s.width for s in strips), sum(s.height for s in strips)), "white")
    y = 0
    for s in strips:
        sheet.paste(s, (0, y))
        y += s.height
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help="images from raw/, all by default")
    parser.add_argument("--cell", type=int, default=240)
    parser.add_argument("--cols", type=int, default=10)
    parser.add_argument("--out", default="out/raw_sheet.png")
    a = parser.parse_args()
    files = [p for p in sorted(RAW.glob("*.png")) + sorted((RAW / "plan").glob("*")) if p.suffix in {".png", ".jpg"}]
    if unknown := set(a.names) - {p.stem for p in files}:
        parser.error("not in raw/: " + ", ".join(sorted(unknown)))
    files = [p for p in files if not a.names or p.stem in a.names]
    if not files:
        sys.exit("raw/ is empty: nothing to put on a sheet yet")
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    sheets = [(out, grid(files, a.cell, min(a.cols, len(files))))]
    refs = ROOT / "prompts/refs.json"
    if refs.is_file() and (sheet := beside_references(files, json.loads(refs.read_text(encoding="utf-8")))):
        sheets.append((out.with_name("ref_sheet.png"), sheet))
    for path, sheet in sheets:
        sheet.save(path)
        print(path, sheet.size)


if __name__ == "__main__":
    main()
