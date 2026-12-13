#!/usr/bin/env python3
"""Checks narration takes word by word: what the recogniser heard (tools/asr.py, through its cache) against the
text to be spoken (audio/narration.json → say).

- For Polish the comparison accepts cautious spelling equivalents (ó/u, ch/h, final devoicing, ą as om/on before a
  consonant, final ę/e).
- Words recognised in their caption form (a number in digits, a foreign name in its own spelling) count for their
  span of the text. A number recognised in digits is still flagged for listening: digits do not prove the inflected
  spoken form. The recognised words stay literal in the report.
- This is evidence for listening, not a verdict: a difference does not prove a pronunciation error (audio reference).
- The recognition is cached per file hash, and tools/build_audio.py reads the same cache for the word timings.

Report: audio/check.json (or check.json in the checked folder) and a summary on screen. Usage:
  python3 tools/check_takes.py                                          all current takes
  python3 tools/check_takes.py --takes audio/retakes_2 --against audio/takes
      retakes, each next to the take it would replace; writes audio/retakes_2/comparison.wav (old, then new, per line)
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import asr  # noqa: E402

from pronunciation import compare_line
from take_qa import TakeHistory
from take_selection import assess, load_profile, measurements

ROOT = asr.ROOT


def compare(line, heard_words):
    heard = " ".join(w["w"] for w in heard_words)
    result = compare_line(line, heard, asr.language())
    edits = [{"op": {"replace": "replace", "missing": "delete", "extra": "insert"}[d["kind"]],
              "expected": d["expected"], "heard": d["actual"], "index": d["expected_index"]}
             for d in result["word_differences"]]
    n = result["expected_word_count"]
    first_ok = bool(result["word_alignment"]) and result["word_alignment"][0]["kind"] in (
        "exact", "phonetic", "word_boundary")
    return {"words": n, "S": sum(e["op"] == "replace" for e in edits),
            "D": sum(e["op"] == "delete" for e in edits), "I": sum(e["op"] == "insert" for e in edits),
            "wer": round(len(edits) / max(n, 1), 3), "first_word_ok": first_ok,
            "edits": edits, "display_matches": result["display_matches"]}


def check(takes_dir="audio/takes", verbose=True, report_path=None, against=None):
    t0 = time.perf_counter()
    narr = json.loads((ROOT / "audio/narration.json").read_text(encoding="utf-8"))
    paths = [ROOT / takes_dir / f"output_{k + 1:03d}.wav" for k in range(len(narr))]
    have = [(l, p) for l, p in zip(narr, paths) if p.exists()]
    results, stats = asr.transcribe([p for _, p in have], verbose=verbose)
    lines, tot = [], {"words": 0, "S": 0, "D": 0, "I": 0}
    history = TakeHistory()
    config = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))
    library = config.get("voice_library")
    profile = load_profile(ROOT / library if library else None, asr.language())
    folder = ROOT / takes_dir
    prov = (ROOT / "audio" if folder == ROOT / "audio/takes" else folder) / "provenance.json"
    records = json.loads(prov.read_text(encoding="utf-8"))["takes"] if prov.is_file() else {}
    by_hash = {r["sha256"]: r.get("generation") or {} for r in records.values()}
    for (l, p), r in zip(have, results):
        if against:
            old = ROOT / against / p.name
            if old.is_file():
                history.add(l["say"], old, asr.sha256(old))
        qa = history.inspect(l["say"], p, r["sha256"])
        c = compare(l, r["words"])
        gen = by_hash.get(r["sha256"], {})
        c.update(mood=gen.get("prompt_mood"), prompt_sha256=gen.get("prompt_sha256"))
        c.update(measurements(p, l["say"], r["words"]))
        c["prosody"] = assess(c, profile)
        for k in tot:
            tot[k] += c[k]
        lines.append({"id": l["id"], "take": str(p.relative_to(ROOT)), "sha256": r["sha256"], "cached": r["cached"],
                      "transcribe_seconds": r["transcribe_seconds"], "text": l.get("text"), "say": l["say"],
                      "heard": r["text"], "qa": qa, **c})
    report = {"model": stats["model"], "asr": stats, "missing_takes": len(narr) - len(have),
              "words": tot["words"], "S": tot["S"], "D": tot["D"], "I": tot["I"],
              "wer": round((tot["S"] + tot["D"] + tot["I"]) / max(tot["words"], 1), 4),
              "prosody_flags": sum(bool(x["prosody"]["reasons"]) for x in lines),
              "waveform_flags": sum(bool(x["qa"]["flags"]) for x in lines),
              "lines_with_edits": sum(1 for x in lines if x["edits"]),
              "first_word_flags": sum(1 for x in lines if not x["first_word_ok"]),
              "numbers_as_digits": sum(1 for x in lines for n in x["display_matches"] if n["kind"].startswith("number")),
              "check_wall_seconds": round(time.perf_counter() - t0, 2), "lines": lines}
    out = report_path or ROOT / "audio/check.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if verbose:
        show(report)
        print(f"\n{report['words']} words, WER {report['wer']:.3f} (S {tot['S']}, D {tot['D']}, I {tot['I']}), "
              f"lines with differences {report['lines_with_edits']}/{len(lines)}, first word {report['first_word_flags']}, "
              f"waveform flags {report['waveform_flags']}, numbers in digits {report['numbers_as_digits']}; report {out.relative_to(ROOT)}")
    return report


def show(report, only=None):
    for x in report["lines"]:
        if only is not None and x["id"] not in only:
            continue
        if x["edits"] or x["display_matches"] or x["qa"]["flags"] or x["prosody"]["reasons"] or only is not None:
            print(f"{x['id']:7s} {x['take']}  WER {x['wer']:.2f}{'  FIRST WORD' if not x['first_word_ok'] else ''}")
            print(f"   text : {x['say']}\n   heard: {x['heard']}")
            if x["prosody"]["reasons"]:
                print("   REVIEW prosody:", ", ".join(x["prosody"]["reasons"]))
            if x["qa"]["flags"]:
                print(f"   REVIEW audio: {x['qa']}")
            for e in x["edits"]:
                print(f"   - {e['op']}: “{e['expected']}” → “{e['heard']}”")
            for n in x["display_matches"]:
                print(f"   · {n['kind']}: “{n['display']}” heard as “{n['heard']}”")


def comparison(new, old, folder):
    """folder/comparison.wav: for every line with a new take, the old take, a pause, then the new one."""
    parts, pause = [], None
    for x in new["lines"]:
        prev = next((o for o in old["lines"] if o["id"] == x["id"]), None)
        if prev is None:
            continue
        for take in (prev["take"], x["take"]):
            y, sr = sf.read(ROOT / take, dtype="float32")
            if y.ndim > 1:
                y = y.mean(1)
            pause = np.zeros(int(0.8 * sr), dtype="float32")
            parts += [y, pause]
        parts.append(pause)
    if parts:
        sf.write(folder / "comparison.wav", np.concatenate(parts), sr)
        print(f"\nlistening file: {(folder / 'comparison.wav').relative_to(ROOT)} (old, then new, per line)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--takes", default="audio/takes")
    ap.add_argument("--against", default=None, help="folder of the current takes the checked ones would replace")
    a = ap.parse_args()
    if not a.against:
        check(a.takes)
        return
    folder = ROOT / a.takes
    new = check(a.takes, verbose=False, report_path=folder / "check.json", against=a.against)
    ids = {x["id"] for x in new["lines"]}
    old = check(a.against, verbose=False, report_path=folder / "check_against.json")
    for x in new["lines"]:
        print(f"\n== {x['id']}")
        show(old, {x["id"]})
        show(new, {x["id"]})
    comparison(new, old, folder)
    print(f"\nnew takes: {len(ids)}, first word flags {sum(1 for x in new['lines'] if not x['first_word_ok'])}, "
          f"lines with differences {new['lines_with_edits']}")


if __name__ == "__main__":
    main()
