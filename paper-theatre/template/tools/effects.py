#!/usr/bin/env python3
"""Recorded effects: fetch them with their licences, cut out single events and set their level.

  python tools/effects.py fetch   recordings missing from audio/effects/sources/, with the licence stated on each page
  python tools/effects.py cut     audio/effects/cuts/*.wav, their "sounds" in film.json and credits in research/effects.md

audio/effects/effects.json lists what the film uses:

  {"sword": {"use": "two swords meeting", "page": "https://freesound.org/people/NAME/sounds/NUMBER/", "cut": "hits", "count": 2},
   "leaf": {"use": "a dry leaf torn off", "page": "...", "cut": "rustles", "count": 3, "seconds": 0.7, "db": -4},
   "door": {"use": "a heavy door", "page": "...", "cut": "hit", "seconds": 3},
   "coins": {"use": "coins poured out", "file": "audio/effects/sources/coins.wav", "page": "https://...",
             "author": "...", "licence": "...", "cut": "run", "seconds": 5, "fades": [0.05, 0.8]}}

"hit" is the strongest strike with its natural tail, "hits" are several separate strikes, "rustles" longer soft gestures,
"run" is the passage as recorded. Several events of one name play in turn. "from" skips the first seconds, "db" corrects the level. Freesound recordings come from
the public preview under CC0 or CC BY. Anything else needs its own file, author and licence. Settings you add to a sound
in film.json, such as pan or gain_db, stay.
"""
import argparse
import html
import io
import json
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.request

import numpy as np
from scipy import signal
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
FOLDER, FILM = ROOT / "audio/effects", ROOT / "film.json"
SOURCES, CUTS, LICENCES = FOLDER / "sources", FOLDER / "cuts", FOLDER / "licences.json"
SR, HOP = 48000, 240
LICENCE = {"publicdomain/zero": "CC0", "licenses/by": "CC BY"}


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def get(url):
    for wait in (20, 40, 80, 0):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; sound-licence-check/1.0)"})
            with urllib.request.urlopen(request, timeout=30) as reply:
                return reply.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 or not wait:
                raise
            time.sleep(wait)


def fetch(effects, licences):
    SOURCES.mkdir(parents=True, exist_ok=True)
    for name, e in effects.items():
        if "file" in e or name in licences and licences[name]["page"] == e["page"] and (ROOT / licences[name]["file"]).is_file():
            continue
        number = re.fullmatch(r"https://freesound\.org/people/[^/]+/sounds/(\d+)/?", e["page"])
        if not number:
            raise SystemExit(f"{name}: save the recording yourself and add its file, author and licence")
        page = get(e["page"]).decode("utf-8", "replace")
        text = lambda key: html.unescape(re.search(rf'property="og:audio:{key}" content="([^"]*)"', page)[1])
        preview = re.search(rf"https://cdn\.freesound\.org/previews/\d+/{number[1]}_\d+-hq\.mp3", page)
        terms = set(re.findall(r"creativecommons\.org/([a-z]+/[a-z+-]+)/", page))
        if len(terms) != 1 or not terms <= set(LICENCE) or not preview:
            raise SystemExit(f"{name}: not CC0 or CC BY ({', '.join(sorted(terms)) or 'no licence found'}). Choose another recording")
        path = SOURCES / f"{name}_{number[1]}.mp3"
        time.sleep(1.5)
        path.write_bytes(get(preview[0]))
        licences[name] = {"page": e["page"], "title": text("title"), "author": text("artist"), "licence": LICENCE[terms.pop()],
                          "file": path.relative_to(ROOT).as_posix()}
        write(LICENCES, licences)
        print(f"{name}: {licences[name]['title']} by {licences[name]['author']}, {licences[name]['licence']}", flush=True)
        time.sleep(1.5)


def decode(path):
    wav = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ar", str(SR), "-ac", "1", "-f", "wav", "-c:a", "pcm_f32le", "-"],
                         capture_output=True, check=True).stdout
    x, _ = sf.read(io.BytesIO(wav), dtype="float32")
    return signal.sosfiltfilt(signal.butter(2, 40, "highpass", fs=SR, output="sos"), x).astype("float32")


def envelope(x, smooth=3):
    n = len(x) // HOP
    return np.convolve(np.sqrt(np.square(x[:n * HOP]).reshape(n, HOP).mean(axis=1) + 1e-12), np.ones(smooth) / smooth, "same")


def hits(x, count, longest):
    """From just before each attack until it has died away or the next one comes."""
    level = envelope(x)
    peaks, _ = signal.find_peaks(np.r_[0, level, 0], distance=round(0.3 * SR / HOP), height=level.max() * 0.06)
    peaks = sorted(sorted(peaks - 1, key=lambda i: -level[i])[:count])
    spans = []
    for p, following in zip(peaks, [*peaks[1:], len(level) + 8]):
        a = b = p
        while a and p - a < 60 and level[a - 1] > level[p] * 0.1:
            a -= 1
        while b < min(following - 8, p + longest * SR / HOP) - 1 and (b - p < 32 or level[b:b + 12].max() > level[p] * 0.012):
            b += 1
        spans.append((max(0, a * HOP - 480), (b + 1) * HOP))
    return spans


def hit(x, _, longest):
    (a, _), = hits(x, 1, longest)
    return [(a, a + round(longest * SR))]


def rustles(x, count, longest):
    """Stretches above the noise of the recording, joined across short gaps."""
    level = np.convolve(envelope(x), np.ones(9) / 9, "same")
    loud = np.flatnonzero(level > max(level.max() * 0.08, np.percentile(level, 25) * 2.2))
    groups = [g for g in np.split(loud, np.flatnonzero(np.diff(loud) > 24) + 1) if len(g) and g[-1] - g[0] > 12]
    groups = sorted(sorted(groups, key=lambda g: -np.square(level[g[0]:g[-1] + 6]).sum())[:count], key=lambda g: g[0])
    return [(max(0, g[0] * HOP - 240), min(g[0] * HOP + round(longest * SR), (g[-1] + 7) * HOP)) for g in groups]


def run(x, _, longest):
    level = envelope(x)
    a = max(0, int(np.argmax(level > level.max() * 0.04)) * HOP - 960)
    return [(a, a + round(longest * SR))]


# how to cut, the longest event in seconds, its fades, the window for its loudness
CUTTERS = {"hit": (hit, 9, (0.004, 0.25), 0.1), "hits": (hits, 0.8, (0.003, 0.06), 0.1),
           "rustles": (rustles, 1.3, (0.003, 0.06), 0.1), "run": (run, 60, (0.03, 0.6), 0.4)}


def shape(x, fades, target, window, ceiling=-3.0):
    """Fade the edges, bring the loudest window to target and round off peaks above the ceiling."""
    x = x.astype("float64")
    a, b = (max(1, min(len(x) // 2, round(t * SR))) for t in fades)
    x[:a] *= np.linspace(0, 1, a)
    x[-b:] *= np.cos(np.linspace(0, np.pi / 2, b)) ** 2
    n, total = min(len(x) - 1, round(window * SR)), np.cumsum(np.r_[0, np.square(x)])
    loudest = 10 * np.log10(((total[n:] - total[:-n]) / n).max() + 1e-12)
    peak = 20 * np.log10(np.abs(x).max() + 1e-9)
    y = x * 10 ** (min(target - loudest, ceiling - peak + 7) / 20)
    half = 10 ** (ceiling / 20) / 2
    return np.where(np.abs(y) > half, np.sign(y) * half * (1 + np.tanh(np.abs(y) / half - 1)), y)


def cut(effects, licences):
    CUTS.mkdir(parents=True, exist_ok=True)
    film, written, rows = read(FILM), {}, []
    for name, e in effects.items():
        source = e if "file" in e else licences.get(name)
        if not source or not (ROOT / source["file"]).is_file():
            raise SystemExit(f"{name}: no recording yet, run fetch")
        if not source.get("author") or not source.get("licence"):
            raise SystemExit(f"{name}: add the author and licence")
        cutter, longest, fades, window = CUTTERS[e["cut"]]
        x = decode(ROOT / source["file"])[round(e.get("from", 0) * SR):]
        files = []
        for i, (a, b) in enumerate(cutter(x, e.get("count", 1), e.get("seconds", longest)), 1):
            path = CUTS / f"{name}_{i}.wav"
            y = shape(x[a:b], e.get("fades", fades), -13 + e.get("db", 0), window)
            sf.write(path, y, SR, subtype="PCM_24")
            files.append(path.relative_to(ROOT).as_posix())
            print(f"{name}_{i}  {len(y) / SR:.2f} s")
        if len(files) < e.get("count", 1):
            print(f"{name}: found {len(files)} of {e['count']}")
        written[name] = files
        title = source.get("title", Path(source["file"]).name).replace("|", "/")
        rows.append(f"| {e['use']} | [{title}]({source.get('page', '')}) | {source['author']} | {source['licence']} |")
    ours = lambda sound: any(str(f).startswith("audio/effects/cuts/") for f in np.atleast_1d(sound.get("file", "")))
    sounds = {k: v for k, v in film["sounds"].items() if k in written or not ours(v)}
    for name, files in written.items():
        sounds[name] = {**sounds.get(name, {}), "file": files if len(files) > 1 else files[0]}
    film["sounds"] = sounds
    write(FILM, film)
    kept = {f for files in written.values() for f in files}
    for path in CUTS.glob("*.wav"):
        if path.relative_to(ROOT).as_posix() not in kept:
            path.unlink()
    (ROOT / "research/effects.md").write_text("# Sound recordings\n\n| Use | Recording | Author | Licence |\n|---|---|---|---|\n"
                                              + "\n".join(rows) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("fetch", "cut"))
    a = parser.parse_args()
    effects = read(FOLDER / "effects.json")
    if not effects:
        parser.error("list the recordings in audio/effects/effects.json first, see --help")
    {"fetch": fetch, "cut": cut}[a.action](effects, read(LICENCES, {}))


if __name__ == "__main__":
    main()
