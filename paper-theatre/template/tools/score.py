#!/usr/bin/env python3
"""Music of the film's own: generate takes with the ace-music skill, find their bars, cut four-bar phrases.

  python tools/score.py generate [mood ...]   audio/music/takes/<mood>_<seed>/audio.wav. Finished takes are kept
  python tools/score.py measure [mood ...]    bar, first downbeat, level of each phrase, any singing recognised
  python tools/score.py cut                   audio/music/cuts/*.wav and their entries in film.json

audio/music/score.json holds the briefs and the choices:

  {"style": "Film underscore under a narrator, intimate acoustic recording, clear downbeats, no vocals.",
   "moods": {"harbour": {"caption": "A harbour at dawn, 84 bpm 4/4 D dorian, plucked lyre and low cellos.",
                         "bpm": 84, "seconds": 84, "seeds": [101, 102]}},
   "cuts": {"harbour": {"take": "harbour_102", "start": 0.29, "bar": 2.858, "bars": 28},
            "farewell": {"take": "harbour_101", "start": 40.3}}}

ace-music writes a plan before it plays and prints it in generation.log as ace_music.plan. A mood with "plan" gets that text as
the finished plan, with its bpm and key. Take the plan of a piece that works, leave out what calls for attention, such as a solo,
a drum groove or a climax, and the new piece stays in the same family but behind the narrator:

  "intrigue": {"plan": "An instrumental chamber piece with a quiet, mysterious feel. ...", "bpm": 72, "key": "D minor",
               "seconds": 96, "seeds": [201]}

"like": "opening" names the cut that already sits well under the narrator. Pieces with a plan are then set to sound as loud
to the ear as that one, through "mood_db" in film.json.

The style ends every caption. Copy start and bar of a chosen take from measure into cuts. Each cut is a mood for "plan" in
film.json and plays its phrases in order. "intro": 0.3 turns the music from that second to the first downbeat into the mood's
entry. A cut without a bar plays once, from start to its natural end.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter1d
import soundfile as sf

from music import BARS_PER_PHRASE, JOIN, ROOT, SR

FILM, FOLDER = ROOT / "film.json", ROOT / "audio/music"
TAKES, CUTS = FOLDER / "takes", FOLDER / "cuts"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-9)


def load(path):
    x, rate = sf.read(path, dtype="float32", always_2d=True)
    if rate != SR:
        x = signal.resample_poly(x, SR, rate, axis=0).astype("float32")
    return x[:, :2] if x.shape[1] > 1 else np.repeat(x, 2, axis=1)


def request(score, mood, seed):
    if "plan" not in mood:
        return {"caption": f"{mood['caption']} {score.get('style', '')}".strip(), "duration_sec": mood["seconds"], "seed": seed}
    return {"caption": mood["plan"], "plan_caption": mood["plan"], "bpm": mood["bpm"], "keyscale": mood["key"],
            "timesignature": mood.get("meter", 4), "duration_sec": mood["seconds"], "seed": seed}


def generate(score, names):
    ace = Path(os.environ.get("ACE_SKILL", Path.home() / ".codex/skills/ace-music")).expanduser() / "scripts/ace.py"
    failed = False
    TAKES.mkdir(parents=True, exist_ok=True)
    for name in names:
        mood = score["moods"][name]
        for seed in mood["seeds"]:
            out = TAKES / f"{name}_{seed}"
            if (out / "audio.wav").exists():
                continue
            brief = TAKES / f"{out.name}.json"
            brief.write_text(json.dumps(request(score, mood, seed), ensure_ascii=False), encoding="utf-8")
            done = subprocess.run([sys.executable, str(ace), "generate", "--request", str(brief), "--out-dir", str(out),
                                   "--backend", os.environ.get("ACE_BACKEND", "vulkan"), "--threads", "4"], capture_output=True, text=True)
            brief.unlink()   # ace-music keeps its own copy with the take
            failed |= bool(done.returncode)
            print(out.name, "ready" if not done.returncode else done.stderr[-600:], flush=True)
    return int(failed)


def bars(x, bpm, meter):
    """Bar length in seconds, first downbeat, and how clearly that beat leads the others.

    The pulse is the comb of beats that best fits the onsets within 7% of bpm. The downbeat is the one where the bass
    enters, the harmony changes and the attack is strongest."""
    mono, hop, win = x.mean(axis=1), 480, 2048
    n, fps = (len(mono) - win) // hop, SR / hop
    spectrum = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(mono, win)[::hop][:n] * np.hanning(win), axis=1))
    freq = np.fft.rfftfreq(win, 1 / SR)
    band = lambda lo, hi: (freq > lo) & (freq < hi)
    rise = lambda v: np.maximum(0, np.diff(v, axis=0, prepend=v[:1]))
    onset = rise(np.log1p(60 * spectrum))[:, band(60, 9000)].sum(axis=1)
    onset = np.maximum(0, onset - np.convolve(onset, np.ones(81) / 81, "same"))
    bass = rise(np.log1p(40 * spectrum[:, band(30, 180)].sum(axis=1)))
    tones = band(110, 2000)
    pitch = np.round(12 * np.log2(freq[tones] / 440)).astype(int) % 12
    chroma = np.stack([spectrum[:, tones][:, pitch == k].sum(axis=1) for k in range(12)], axis=1)
    chroma /= np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-9
    best = (-1, 0, 0)
    for tempo in np.arange(bpm * 0.93, bpm * 1.07, bpm / 3000):
        period = fps * 60 / tempo
        phases = np.arange(0, period)
        beats = phases[:, None] + period * np.arange(int(n / period) - 1)
        fit = np.interp(beats.ravel(), np.arange(n), onset).reshape(beats.shape).mean(axis=1)
        best = max(best, (fit.max(), period, phases[fit.argmax()]))
    _, period, phase = best
    beats = phase + period * np.arange(int((n - phase) / period))
    marks = []
    for first in range(meter):
        at = [int(b) for b in beats[first::meter] if 30 < b < n - 60]
        marks.append((np.mean([bass[b - 2:b + 4].max() for b in at]),
                      np.mean([1 - chroma[b - 24:b - 4].mean(axis=0) @ chroma[b + 4:b + 24].mean(axis=0) for b in at]),
                      np.mean([onset[b - 2:b + 4].max() for b in at])))
    marks = np.array(marks) / (np.max(marks, axis=0) + 1e-9) @ [0.35, 0.45, 0.2]
    lead = np.sort(marks)[-1] - np.sort(marks)[-2] if meter > 1 else 0
    return period * meter / fps, (beats[marks.argmax()] + win / 2 / hop) / fps, lead


def measure(score, names):
    import asr
    for name in names:
        mood = score["moods"][name]
        for path in sorted(TAKES.glob(f"{name}_*/audio.wav")):
            x = load(path)
            bar, start, lead = bars(x, mood["bpm"], mood.get("meter", 4))
            whole = int((len(x) / SR - start) / bar)
            levels = [db(x[round((start + bar * b) * SR):round((start + bar * (b + BARS_PER_PHRASE)) * SR)])
                      for b in range(0, whole - BARS_PER_PHRASE + 1, BARS_PER_PHRASE)]
            (heard,), _ = asr.transcribe([path], verbose=False)
            print(f'{path.parent.name}: {len(x) / SR:.1f} s, "start": {start:.2f}, "bar": {bar:.3f}, "bars": {whole}, downbeat lead {lead:.2f}, '
                  f"phrases {' '.join(f'{v:.0f}' for v in levels)} dB, singing: {heard['text'][:80] or 'none'}", flush=True)
    return 0


def ride(x, target=-18.0, strength=0.6):
    """A slow hand on the fader: quiet phrases a little up, loud ones a little down, over many seconds."""
    hop = SR // 10
    n = len(x) // hop
    power = np.square(x[:n * hop]).reshape(n, -1).mean(axis=1)
    level = 10 * np.log10(gaussian_filter1d(power, 40, mode="nearest") + 1e-9)
    gain = np.interp(np.arange(len(x)), (np.arange(n) + 0.5) * hop, np.clip((target - level) * strength, -8, 8))
    y = x * (10 ** (gain / 20)).astype("float32")[:, None]
    return y * min(1.0, 0.89 / np.abs(y).max())


def lift(x, corner=300.0, floor=-20.0, limit=-8):
    """A dark take vanishes on a phone. Turn its lows down until enough of it sits above 500 Hz. Other takes stay as they are."""
    upper = signal.butter(4, 500, "high", fs=SR, output="sos")
    share = lambda y: db(signal.sosfilt(upper, y, axis=0)) - db(y)
    gain, y = 0, x
    while share(y) < floor and gain > limit:
        gain -= 1
        a, w = 10 ** (gain / 40), 2 * np.pi * corner / SR
        c, k = np.cos(w), np.sqrt(2 * a) * np.sin(w)
        top = np.array([a * (a + 1 - (a - 1) * c + k), 2 * a * (a - 1 - (a + 1) * c), a * (a + 1 - (a - 1) * c - k)])
        low = np.array([a + 1 + (a - 1) * c + k, -2 * (a - 1 + (a + 1) * c), a + 1 + (a - 1) * c - k])
        y = signal.lfilter(top / low[0], low / low[0], x, axis=0).astype("float32")
    return y, gain


def heard(x):
    """How much quieter a piece sounds than it measures: the ear hardly hears soft lows (A-weighting)."""
    w = 2 * np.pi * np.array([20.6, 20.6, 107.7, 737.9, 12194, 12194])
    curve = signal.zpk2sos(*signal.bilinear_zpk(np.zeros(4), -w, 1.2589 * w[4] ** 2, SR))
    return db(signal.sosfilt(curve, x, axis=0)) - db(x)


def cut(score, _):
    """Consecutive phrases of one take. Each keeps a short overlap for the crossfade on the bar line."""
    overlap, lead = round(JOIN * SR), round(0.01 * SR)
    modules, order, once, levels = {}, {}, [], {}
    CUTS.mkdir(parents=True, exist_ok=True)

    def save(mood, kind, label, x):
        path = CUTS / f"{mood}_{label}.wav"
        sf.write(path, x, SR, subtype="PCM_24")
        modules[f"{mood}/{kind}"] = path.relative_to(ROOT).as_posix()

    for name, c in score["cuts"].items():
        x, lows = lift(ride(load(TAKES / c["take"] / "audio.wav")))
        first = max(0, round(c["start"] * SR) - lead)
        if "plan" in score["moods"][c["take"].rsplit("_", 1)[0]]:
            levels[name] = heard(x[first:first + round(c.get("bars", 1e6) * c.get("bar", 1) * SR)])
        if "bar" not in c:
            save(name, "petla", "end", x[first:])
            once.append(name)
            print(f"{name}: {len(x[first:]) / SR:.1f} s to the natural end")
            continue
        size = lambda count: round(count * c["bar"] * SR)
        if first + size(c["bars"]) > len(x):
            raise SystemExit(f"{name}: {c['take']} is too short for {c['bars']} bars")
        if "intro" in c:
            save(name, "wejscie", "intro", x[round(c["intro"] * SR):first + overlap])
        letters = order[name] = list(LETTERS[:-(-c["bars"] // BARS_PER_PHRASE)])
        for i, letter in enumerate(letters):
            begin, count = first + i * size(BARS_PER_PHRASE), min(BARS_PER_PHRASE, c["bars"] - i * BARS_PER_PHRASE)
            save(name, {"A": "petla", "B": "wariant"}.get(letter, letter), letter, x[begin:begin + size(count) + overlap])
        print(f"{name}: {c['bars']} bars, {c['bars'] * c['bar']:.1f} s, phrases {''.join(letters)}" + (f", lows {lows} dB" if lows else ""))
    for path in CUTS.glob("*.wav"):
        if path.relative_to(ROOT).as_posix() not in modules.values():
            path.unlink()
    film = json.loads(FILM.read_text(encoding="utf-8"))
    music = film["music"]
    if "like" in score:
        c = score["cuts"][score["like"]]
        x = ride(load(TAKES / c["take"] / "audio.wav"))
        model = heard(x[round(c["start"] * SR):round((c["start"] + c["bars"] * c["bar"]) * SR)])
        music["mood_db"] = {name: round(float(model - own), 1) for name, own in levels.items()}
        print("mood_db", music["mood_db"])
    ours = {key.split("/")[0] for key, path in music["modules"].items() if path.startswith("audio/music/cuts/")} | set(score["cuts"])
    others = lambda names: [n for n in names if n not in ours]
    music.update(modules={k: v for k, v in music["modules"].items() if k.split("/")[0] not in ours} | modules,
                 phrase_order={k: music["phrase_order"][k] for k in others(music["phrase_order"])} | order,
                 variants_safe=others(music["variants_safe"]) + sorted(order), once=others(music.get("once", [])) + once)
    FILM.write_text(json.dumps(film, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("generate", "measure", "cut"))
    parser.add_argument("moods", nargs="*")
    a = parser.parse_args()
    path = FOLDER / "score.json"
    if not path.is_file():
        parser.error("write audio/music/score.json first, see --help")
    score = json.loads(path.read_text(encoding="utf-8"))
    if unknown := set(a.moods) - set(score["moods"]):
        parser.error("no such mood: " + ", ".join(sorted(unknown)))
    return {"generate": generate, "measure": measure, "cut": cut}[a.action](score, a.moods or list(score["moods"]))


if __name__ == "__main__":
    raise SystemExit(main())
