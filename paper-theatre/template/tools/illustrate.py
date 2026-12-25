#!/usr/bin/env python3
"""Order the illustrations listed in prompts/assets.txt and save them in raw/.

  python tools/illustrate.py                     what is still missing, set by set. Orders nothing
  python tools/illustrate.py --order             every missing image, with ImageGen through the Codex CLI
  python tools/illustrate.py --order crew deck   only these sets
  python tools/illustrate.py --order deck --agy  backdrops with the Antigravity CLI instead

prompts/assets.txt has one block per set. A set is one order, so its images share the style and the note.

  # crew cutout
  ! The same two sailors in every image.
  sailor_rows | the older sailor rowing, seen from the side, facing right | 1.2
  sailor_sleeps | the younger one asleep on a coil of rope
  # portraits cutout sailor_rows research/ref/captain.jpg
  captain | head and shoulders of the captain from the second reference | 0.8
  # deck backdrop
  deck_dawn | an empty wooden deck at dawn, the mast on the left, a calm sea

After the set's name comes its kind, which names the style in prompts/_<kind>.txt, then any references: images in raw/
by name, other files by path. A set waits until its references exist. The last field is the width divided by the height.
Backdrops arrive in raw/plan/, everything else in raw/. A file that exists is never ordered again. Move it away to order
another. Logs are in work/illustrate/.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
RAW, PROMPTS, LOGS = ROOT / "raw", ROOT / "prompts", ROOT / "work/illustrate"
BRAIN = Path.home() / ".gemini/antigravity-cli/brain"
CODEX = """Use the imagegen skill with the built-in image_gen tool. Make one image_gen call per asset. After each image \
is generated, copy the PNG from the Codex generated_images folder into this workspace at the exact path given (create \
folders if needed). Do not post-process, resize or recompress the images. Do not create any other files. Do not read \
other files in this workspace. At the end, print for every asset: the saved path, pixel size and PIL image mode."""
AGY = """Generate ONE image with your image generation tool. Name the image file {name}. Do not write any other files, \
do not edit files, do not run commands. After the image is generated, stop."""
LIMIT = re.compile(r"usage limit|hit your|quota|rate.?limit|billing|resource_exhausted|exhausted your|\b429\b", re.I)


def read_list():
    path = PROMPTS / "assets.txt"
    if not path.is_file():
        sys.exit("List the images in prompts/assets.txt first. The format is in tools/illustrate.py --help")
    sets, names = [], set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line, where = line.strip(), f"prompts/assets.txt, line {number}"
        if line.startswith("#"):
            fields = line[1:].split()
            if len(fields) < 2 or any(s["name"] == fields[0] for s in sets):
                sys.exit(f"{where}: expected # set kind [reference ...], each set once")
            name, kind, *refs = fields
            if not (PROMPTS / f"_{kind}.txt").is_file():
                sys.exit(f"{where}: no style prompts/_{kind}.txt")
            sets.append({"name": name, "kind": kind, "refs": refs, "note": "", "items": []})
        elif line and not sets:
            sys.exit(f"{where}: start with a set, e.g. # crew cutout")
        elif line.startswith("!"):
            sets[-1]["note"] = line[1:].strip()
        elif line:
            name, brief, *ratio = (part.strip() for part in line.split("|"))
            if not re.fullmatch(r"[\w-]+", name) or name in names or not brief:
                sys.exit(f"{where}: expected a new name | description | width/height")
            names.add(name)
            sets[-1]["items"].append({"name": name, "brief": brief, "ratio": ratio[0] if ratio else ""})
    return sets


def folder(kind):
    return RAW / "plan" if kind == "backdrop" else RAW


def arrived(kind, name):
    return next((p for p in (folder(kind) / (name + ext) for ext in (".png", ".jpg")) if p.is_file()), None)


def reference(name):
    if "/" in name or "." in name:
        path = ROOT / name
        return path if path.is_file() else None
    return arrived("cutout", name) or arrived("backdrop", name)


def missing(s):
    return [item for item in s["items"] if not arrived(s["kind"], item["name"])]


def brief(s, item):
    shape = item["ratio"] and f" About {item['ratio']} times as wide as tall."
    return item["brief"] + (shape or (" Aspect 16:9." if s["kind"] == "backdrop" else ""))


def style(s):
    text = (PROMPTS / f"_{s['kind']}.txt").read_text(encoding="utf-8").strip()
    return "STYLE, the same across the whole film: " + text + (f"\n\nNOTE FOR THIS SET: {s['note']}" if s["note"] else "")


def run(command, log, **options):
    """The log is the only evidence of a limit, so it is kept whatever happens."""
    LOGS.mkdir(parents=True, exist_ok=True)
    with (LOGS / f"{log}.log").open("w", encoding="utf-8") as out:
        try:
            subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **options)
        except subprocess.TimeoutExpired:
            out.write("\ntimed out\n")
    return bool(LIMIT.search((LOGS / f"{log}.log").read_text(encoding="utf-8", errors="replace")))


def with_codex(s):
    where = folder(s["kind"]).relative_to(ROOT)
    order = [CODEX, "", style(s), ""]
    order += [f"{n}. {where}/{item['name']}.png: {brief(s, item)}" for n, item in enumerate(missing(s), 1)]
    command = ["codex", "exec", "--effort", "low", "-s", "workspace-write", "--skip-git-repo-check", "-C", str(ROOT),
               "\n".join(order)]
    for name in s["refs"]:
        command += ["-i", str(reference(name))]
    return run(command, s["name"])


def with_agy(s):
    """Antigravity keeps its images in its own folder, so each one is ordered under a name we can find there."""
    for item in missing(s):
        name = "paper" + re.sub(r"[^a-z0-9]", "", item["name"].lower())
        order = f"{AGY.format(name=name)}\n\nSUBJECT: {brief(s, item)}\n\n{style(s)}"
        start = time.time()
        with tempfile.TemporaryDirectory() as empty:
            limited = run(["agy", "-p", order, "--mode", "accept-edits", "--print-timeout", "180s"],
                          f"{s['name']}_{item['name']}", cwd=empty, timeout=200)
        images = [p for p in BRAIN.rglob(name + "*") if p.suffix in {".jpg", ".jpeg", ".png"}
                  and "tempmedia" not in str(p) and p.stat().st_mtime >= start - 1]
        if images:
            newest = max(images, key=lambda p: p.stat().st_mtime)
            RAW.joinpath("plan").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(newest, RAW / "plan" / (item["name"] + (".png" if newest.suffix == ".png" else ".jpg")))
        elif limited:
            return True
    return False


def faults(s):
    """What a look at the files can tell. Judge the picture itself on tools/raw_sheet.py."""
    notes = []
    for item in s["items"]:
        path = arrived(s["kind"], item["name"])
        if not path:
            notes.append(f"{item['name']} did not arrive")
        elif s["kind"] != "backdrop":
            with Image.open(path) as im:
                if im.mode != "RGBA" or im.getchannel("A").getextrema()[0] > 0:
                    notes.append(f"{item['name']} has no transparent background")
    return notes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sets", nargs="*", help="set names, all by default")
    parser.add_argument("--order", action="store_true", help="order the missing images. This uses the account's allowance")
    parser.add_argument("--agy", action="store_true", help="order backdrops with the Antigravity CLI")
    parser.add_argument("--jobs", type=int, default=4, help="sets ordered at the same time")
    a = parser.parse_args()
    sets = read_list()
    if unknown := set(a.sets) - {s["name"] for s in sets}:
        parser.error("no such set: " + ", ".join(sorted(unknown)))
    sets = [s for s in sets if not a.sets or s["name"] in a.sets]
    if not a.order:
        for s in sets:
            gone = [item["name"] for item in missing(s)]
            print(f"{s['name']:14s} {s['kind']:10s} {len(s['items']) - len(gone)}/{len(s['items'])}  {' '.join(gone)}")
        return 0
    todo = [s for s in sets if missing(s)]
    if a.agy and any(s["kind"] != "backdrop" or s["refs"] for s in todo):
        parser.error("Antigravity orders are for backdrops without references. Name those sets")
    limited = False

    def order(s):
        nonlocal limited
        if limited:
            return f"{s['name']}: not ordered"
        stop = (with_agy if a.agy else with_codex)(s)
        notes = faults(s)
        limited = limited or bool(stop and missing(s))
        return f"{s['name']}: " + (", ".join(notes) + f". See work/illustrate/{s['name']}*.log" if notes else "ready")

    with ThreadPoolExecutor(1 if a.agy else a.jobs) as pool:
        while ready := [s for s in todo if all(map(reference, s["refs"]))]:
            todo = [s for s in todo if s not in ready]
            for line in pool.map(order, ready):
                print(line, flush=True)
    for s in todo:
        print(f"{s['name']}: waits for " + ", ".join(r for r in s["refs"] if not reference(r)))
    if limited:
        print("Usage limit reached. Run the same command again after it renews.")
        return 3
    return int(any(missing(s) for s in sets))


if __name__ == "__main__":
    sys.exit(main())
