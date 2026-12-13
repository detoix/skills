#!/usr/bin/env python3
"""Which syllable of a spoken acronym carries the stress? A rough acoustic check for choosing a spelling by measurement.

    python3 tools/stress_check.py <lines.json> <takes dir> [--word DNA]

For every take (output_NNN.wav in list order) the recogniser's word times locate the acronym; inside it the three
strongest energy peaks stand for the syllable nuclei (de · en · a). Each nucleus gets its level (dB), pitch (semitones
re 100 Hz) and length (time above peak − 6 dB). Reported: last minus middle syllable for each measure and a combined
score (dB + semitones + 20 × seconds); above zero means the last syllable is the prominent one, as in Polish "de-en-A".
It ranks candidates; the ear decides.
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import asr  # noqa: E402

from take_qa import nuclei
from pronunciation import base_language


def locate(words, word, language):
    tokens = [re.sub(r"\W", "", w["w"]).casefold() for w in words]
    forms = {(word.casefold(),)}
    if base_language(language) == "pl" and word.casefold() == "dna":
        forms.update({("deena",), ("deenaa",), ("de", "en", "a"), ("dee", "en", "a")})
    for i in range(len(tokens)):
        for form in forms:
            if tuple(tokens[i:i+len(form)]) == form:
                return words[i:i+len(form)]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lines")
    ap.add_argument("folder")
    ap.add_argument("--word", default="DNA")
    a = ap.parse_args()
    language = asr.language()
    lines = json.loads(Path(a.lines).read_text(encoding="utf-8"))
    paths = [Path(a.folder) / f"output_{i:03d}.wav" for i in range(1, len(lines) + 1)]
    results, _ = asr.transcribe(paths, verbose=False)
    report = []
    for line, path, res in zip(lines, paths, results):
        words = res["words"]
        run = locate(words, a.word, language)
        if not run:
            report.append({"id": line["id"], "heard": " ".join(w["w"] for w in words), "error": "acronym not found"})
            continue
        s, e = run[0]["s"] - 0.05, run[-1]["e"] + 0.08
        x, sr = sf.read(path, dtype="float32", always_2d=True)
        x = x.mean(1)[max(0, int(s * sr)):int(e * sr)]
        nu = nuclei(x, sr)
        entry = {"id": line["id"], "heard": " ".join(w["w"] for w in run), "nuclei": len(nu)}
        if len(nu) != 3:
            entry["error"] = "three syllables not resolved"
        elif not all(np.isfinite(v["st"]) for v in nu[-2:]):
            entry["error"] = "unreliable pitch"
        else:
            last, mid = nu[-1], nu[-2]
            d_st = last["st"] - mid["st"]
            entry.update({"d_db": round(last["db"] - mid["db"], 1), "d_st": round(d_st, 1), "d_len": round(last["len"] - mid["len"], 2)})
            entry["score"] = round(entry["d_db"] + entry["d_st"] + 20 * entry["d_len"], 1)
        report.append(entry)
    for r in report:
        print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
