#!/usr/bin/env python3
"""Covers drawn with the film's own sets, figures and type.

  python tools/covers.py           the feature and every short with a cover
  python tools/covers.py letter    only this short

The feature is film/thumb.html, saved as release.cover in film.json, out/thumb.jpg by default, 1280 x 720.
A short is cover() in film/shorts/shorts.js, saved as its own "cover" in film.json, 1080 x 1920.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlencode

from PIL import Image

import sheet

ROOT = Path(__file__).resolve().parent.parent


def render(page, out, size):
    with tempfile.TemporaryDirectory() as folder:
        still, = sheet.stills("0", page, folder)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.open(still).convert("RGB").resize(size, Image.LANCZOS).save(out, quality=93)
    return out


def main():
    cfg = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))
    shorts = {name: s for name, s in cfg["shorts"].items() if s.get("cover")}
    names = sys.argv[1:]
    if unknown := set(names) - set(shorts):
        sys.exit("No cover in film.json for: " + ", ".join(sorted(unknown)))
    jobs = [(f"short.html?{urlencode({'cover': name, 'title': s['title']})}", ROOT / "film" / s["cover"], (1080, 1920))
            for name, s in shorts.items() if not names or name in names]
    if not names:
        jobs.append(("thumb.html", ROOT / cfg["release"].get("cover", "out/thumb.jpg"), (1280, 720)))
    with ThreadPoolExecutor(4) as pool:
        for out in pool.map(lambda job: render(*job), jobs):
            print(out)


if __name__ == "__main__":
    main()
