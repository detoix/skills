#!/usr/bin/env python3
"""Prepare raw images for the stage: whatever is newer than its result, or the names you give.

  python tools/prep_images.py [name ...]

  raw/<name>.png             film/fig/<name>.png     cut-out: clean alpha, trimmed, longest side capped
  raw/plan/<name>.png|.jpg   film/plan/<name>.jpg    backdrop: enlarged to stay sharp under a moving camera
  photos in film.json        film/photo/<name>.jpg   photograph, at most cropped

film.json holds the exceptions. A crop is left, top, width, height in fractions of the picture.
  "figures": {"max_side": {"crowd": 1800}, "big": ["temple"]}
  "plates": {"harbour": {"crop": [0.02, 0.02, 0.96, 0.96]}}
  "photos": {"bust": {"file": "research/bust.jpg", "crop": [0, 0, 1, 0.9]}}
"""
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RAW, FILM, CONFIG = ROOT / "raw", ROOT / "film", ROOT / "film.json"
CFG = json.loads(CONFIG.read_text(encoding="utf-8"))
MAX_SIDE, BIG = CFG["figures"]["max_side"], set(CFG["figures"]["big"])
PLATES, PHOTOS = CFG.get("plates", {}), CFG.get("photos", {})
DEFAULT_MAX, BIG_MAX, PLATE_WIDTH = 1100, 1536, 2508
PAD = 6


def clean_alpha(im):
    """Snap near-opaque and near-transparent pixels, so edges stay crisp and the background empty."""
    r, g, b, a = im.split()
    a = a.point(lambda v: 255 if v >= 246 else (0 if v <= 6 else v))
    return Image.merge("RGBA", (r, g, b, a))


def crop(im, spec):
    left, top, width, height = spec.get("crop", [0, 0, 1, 1])
    if not (left >= 0 and top >= 0 and width > 0 and height > 0 and left + width <= 1.0001 and top + height <= 1.0001):
        raise ValueError(f"Expected a crop as left, top, width, height within the picture: {spec['crop']}")
    return im.crop([round(v) for v in (im.width * left, im.height * top, im.width * (left + width), im.height * (top + height))])


def figure(src, dst):
    im = clean_alpha(Image.open(src).convert("RGBA"))
    box = im.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    if not box:
        raise ValueError(f"{src}: nothing but transparent pixels")
    x0, y0, x1, y1 = box
    im = im.crop((max(0, x0 - PAD), max(0, y0 - PAD), min(im.width, x1 + PAD), min(im.height, y1 + PAD)))
    cap = MAX_SIDE.get(src.stem, BIG_MAX if src.stem.startswith("map_") or src.stem in BIG else DEFAULT_MAX)
    if max(im.size) > cap:
        k = cap / max(im.size)
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    im.save(dst)
    return im.size


def backdrop(src, dst):
    im = crop(Image.open(src).convert("RGB"), PLATES.get(src.stem, {}))
    if im.width < PLATE_WIDTH:
        im = im.resize((PLATE_WIDTH, round(im.height * PLATE_WIDTH / im.width)), Image.LANCZOS)
        im = im.filter(ImageFilter.UnsharpMask(1.6, 45, 2))
    im.save(dst, quality=92, subsampling=0)
    return im.size


def photograph(src, dst):
    im = crop(Image.open(src).convert("RGB"), PHOTOS[dst.stem])
    im.save(dst, quality=94, subsampling=0)
    return im.size


def main():
    plates = [p for p in sorted((RAW / "plan").glob("*")) if p.suffix in {".png", ".jpg"}]
    jobs = [(figure, p, FILM / "fig" / p.name, p.stem in BIG or p.stem in MAX_SIDE) for p in sorted(RAW.glob("*.png"))]
    jobs += [(backdrop, p, FILM / "plan" / (p.stem + ".jpg"), p.stem in PLATES) for p in plates]
    jobs += [(photograph, ROOT / spec["file"], FILM / "photo" / (name + ".jpg"), True) for name, spec in PHOTOS.items()]
    names = set(sys.argv[1:])
    if unknown := names - {dst.stem for _, _, dst, _ in jobs}:
        sys.exit("No source for: " + ", ".join(sorted(unknown)))

    def due(src, dst, configured):
        changed = max(src.stat().st_mtime, CONFIG.stat().st_mtime if configured else 0)
        return dst.stem in names if names else not dst.is_file() or dst.stat().st_mtime < changed

    jobs = [(make, src, dst) for make, src, dst, configured in jobs if due(src, dst, configured)]
    with ProcessPoolExecutor() as pool:
        results = []
        for make, src, dst in jobs:
            dst.parent.mkdir(parents=True, exist_ok=True)
            results.append((dst, pool.submit(make, src, dst)))
        for dst, size in results:
            print(f"{dst.relative_to(FILM)}  {size.result()[0]}x{size.result()[1]}")
    if not jobs:
        print("Everything is up to date.")


if __name__ == "__main__":
    main()
