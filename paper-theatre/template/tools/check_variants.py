#!/usr/bin/env python3
"""Checks every candidate take of every line (batch runs and their variants) word by word, picks a take per line and
installs the picks as audio/takes/output_NNN.wav (narration order) with their provenance.

  python3 tools/check_variants.py --batch audio/voice_batch_v2.json:audio/voice_v2 --batch audio/voice_batch.json:audio/voice_raw \
      --keep s1_01,s1_03,s1_05,s1_06 [--install]

- a batch is a lines file (ids like s2_07 or s2_07__v3, in output order) and the folder of its output_NNN.wav and provenance.json
- a candidate counts only if its provenance text and direction match the current narration (audio/narration.json)
- --keep: lines whose current audio/takes pick stays as it is (chosen earlier by ear)
- choose an independent, complete take when possible. Flag unresolved lines for listening.
- writes audio/variants_check.json; with --install copies the picks into audio/takes (an old different take is kept as
  output_NNN_vK.wav), updates audio/takes/selection.json and audio/provenance.json
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import asr  # noqa: E402
from check_takes import compare  # noqa: E402
from take_qa import TakeHistory


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", action="append", required=True, help="lines.json:folder")
    ap.add_argument("--keep", default="")
    ap.add_argument("--install", action="store_true")
    a = ap.parse_args()
    narr = json.loads((ROOT / "audio/narration.json").read_text(encoding="utf-8"))
    by_id = {l["id"]: l for l in narr}
    keep = {k for k in a.keep.split(",") if k}
    cands = {l["id"]: [] for l in narr}
    for spec in a.batch:
        lines_path, folder = spec.split(":")
        lines = json.loads((ROOT / lines_path).read_text(encoding="utf-8"))
        prov = json.loads((ROOT / folder / "provenance.json").read_text(encoding="utf-8")).get("takes", {})
        for i, e in enumerate(lines):
            base = e["id"].split("__")[0]
            p = ROOT / folder / f"output_{i + 1:03d}.wav"
            l = by_id.get(base)
            rec = prov.get(e["id"])
            if l is None or base in keep or not p.exists() or rec is None:
                continue
            if rec.get("text") != l["say"] or rec.get("direction") != l["direction"] or rec.get("sha256") != sha(p):
                continue
            cands[base].append({"variant": e["id"], "file": str(p.relative_to(ROOT)), "provenance": rec})
    todo = [(lid, c) for lid, cs in cands.items() for c in cs]
    results, _ = asr.transcribe([ROOT / c["file"] for _, c in todo], verbose=False)
    history = TakeHistory()
    for (lid, c), r in zip(todo, results):
        c["qa"] = history.inspect(by_id[lid]["say"], ROOT / c["file"], r["sha256"])
        c["heard"] = r["text"]
        c.update(compare(by_id[lid], r["words"]))
    report, picks = {}, {}
    for l in narr:
        lid = l["id"]
        if lid in keep:
            report[lid] = {"kept": True}
            continue
        cs = cands[lid]
        if not cs:
            report[lid] = {"missing": True}
            continue
        usable = [c for c in cs if not {"invalid_audio", "identical", "near_duplicate"}.intersection(c["qa"]["flags"])]
        candidates = [{k: c[k] for k in ("variant", "file", "heard", "wer", "first_word_ok", "edits",
                                          "display_matches", "qa")} for c in cs]
        if not usable:
            report[lid] = {"missing": True, "candidates": candidates}
            continue
        best = min(usable, key=lambda c: (not c["first_word_ok"], c["wer"], len(c["qa"]["flags"])))
        clean = not best["edits"] and best["first_word_ok"] and not best["qa"]["flags"]
        picks[lid] = best
        report[lid] = {"pick": best["variant"], "clean": bool(clean), "say": l["say"],
                       "candidates": candidates}
    (ROOT / "audio/variants_check.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    flagged = [lid for lid, r in report.items() if r.get("pick") and not r["clean"]]
    missing = [lid for lid, r in report.items() if r.get("missing")]
    print(f"lines {len(narr)}, picked {len(picks)}, kept {len(keep)}, passed text and audio checks {len(picks) - len(flagged)}")
    for lid in flagged:
        r = report[lid]
        print(f"FLAG {lid}: best {r['pick']}")
        for c in r["candidates"]:
            print(f"   {c['variant']:12s} WER {c['wer']:.2f} {'' if c['first_word_ok'] else 'FIRST '}| " +
                  "; ".join(f"{e['expected']}→{e['heard']}" for e in c["edits"]), c["qa"]["flags"])
    if missing:
        print("MISSING", ", ".join(missing))
    if not a.install:
        return
    takes = ROOT / "audio/takes"
    takes.mkdir(parents=True, exist_ok=True)
    sel_path = takes / "selection.json"
    sel = json.loads(sel_path.read_text(encoding="utf-8")) if sel_path.exists() else {"choices": {}}
    prov_path = ROOT / "audio/provenance.json"
    prov = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
    prov.setdefault("takes", {})
    index = {l["id"]: i + 1 for i, l in enumerate(narr)}
    for lid, c in picks.items():
        dst = takes / f"output_{index[lid]:03d}.wav"
        src = ROOT / c["file"]
        if dst.exists() and sha(dst) != sha(src):
            k = 1
            while (takes / f"output_{index[lid]:03d}_v{k}.wav").exists():
                k += 1
            dst.rename(takes / f"output_{index[lid]:03d}_v{k}.wav")
        shutil.copyfile(src, dst)
        sel["choices"][lid] = {"selected": c["variant"], "source_file": c["file"], "sha256": sha(dst),
                               "check": "passed" if report[lid]["clean"] else "best of variants, to be heard", "qa": c["qa"]}
        prov["takes"][lid] = {**c["provenance"], "file": str(dst.relative_to(ROOT)), "source_file": c["file"]}
    sel["note"] = "picks by the recogniser check (tools/check_variants.py); lines kept from earlier listening stay"
    sel_path.write_text(json.dumps(sel, ensure_ascii=False, indent=1), encoding="utf-8")
    prov_path.write_text(json.dumps(prov, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"installed {len(picks)} takes into audio/takes")


if __name__ == "__main__":
    main()
