#!/usr/bin/env python3
"""Check archived narration batches or install their selections. See auto_voice.py for new work."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import soundfile as sf

import asr
from check_takes import compare
from take_qa import TakeHistory
from take_selection import choose, clean, load_profile, measurements

ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / "audio"
TAKES = AUDIO / "takes"


def read(path, default=None):
    if default is not None and not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=1, allow_nan=False)
    Path(f.name).replace(path)


def collect(lines, folder, targets, history, candidates, generated=False):
    """Validate metadata and raw audio before submitting a single ASR batch."""
    records = read(folder / "provenance.json")["takes"]
    todo = []
    for i, entry in enumerate(lines, 1):
        variant = entry["id"]
        lid = variant.split("__", 1)[0]
        if lid not in targets:
            continue
        path = folder / f"output_{i:03d}.wav"
        line, rec = targets[lid], records.get(variant)
        if not (rec and path.is_file() and rec.get("text") == line["say"]
                and rec.get("direction") == line.get("direction") and rec.get("sha256") == asr.sha256(path)):
            if generated:
                raise ValueError(f"Generated file or provenance mismatch: {path}")
            continue
        gen = rec.get("generation") or {}
        if line.get("mood") and gen.get("prompt_mood") != line["mood"]:
            if generated:
                raise ValueError(f"Unexpected mood: {variant}")
            continue
        try:
            qa = history.inspect(line["say"], path, rec["sha256"])
        except sf.LibsndfileError:
            qa = {"flags": ["invalid_audio"]}
        if generated:
            # The generator also knows previous runs outside this invocation.
            prior = rec.get("qa", {})
            if "match" in prior and "match" not in qa:
                qa["match"] = prior["match"]
                qa["flags"].append(prior["match"]["kind"])
        c = dict(variant=variant, file=str(path.relative_to(ROOT)), provenance=rec, sha256=rec["sha256"],
                 qa=qa, mood=gen.get("prompt_mood"), prompt_sha256=gen.get("prompt_sha256"), metrics={})
        candidates[lid].append(c)
        if "invalid_audio" not in qa["flags"]:
            todo.append((path, line, c))
    if not todo:
        return
    results, _ = asr.transcribe([p for p, _, _ in todo], verbose=False)
    for (path, line, candidate), result in zip(todo, results, strict=True):
        if result["sha256"] != candidate["sha256"]:
            raise ValueError(f"ASR result does not match {path}")
        candidate.update(compare(line, result["words"]), heard=result["text"])
        candidate.update(measurements(path, line["say"], result["words"]))


def select(targets, candidates, profile):
    report, picks = {}, {}
    for lid, line in targets.items():
        options = candidates[lid]
        best, ranking = choose(options, profile)
        public = [{k: v for k, v in c.items() if k != "provenance"} for c in options]
        row = dict(say=line["say"], candidates=public, ranking=ranking,
                   retry=not any(clean(c) for c in options))
        if best is None:
            row.update(missing=True, clean=False)
        else:
            picks[lid] = best
            row.update(pick=best["variant"], clean=clean(best), sha256=best["sha256"])
        report[lid] = row
    return report, picks


def install(narr, picks, report):
    TAKES.mkdir(parents=True, exist_ok=True)
    sel_path, prov_path = TAKES / "selection.json", AUDIO / "provenance.json"
    sel = read(sel_path, {"choices": {}})
    prov = read(prov_path, {})
    prov.setdefault("takes", {})
    index = {line["id"]: i for i, line in enumerate(narr, 1)}
    for lid, c in picks.items():
        dst = TAKES / f"output_{index[lid]:03d}.wav"
        src = ROOT / c["file"]
        if asr.sha256(src) != c["sha256"]:
            raise ValueError(f"Changed candidate: {src}")
        if dst.exists() and asr.sha256(dst) != c["sha256"]:
            k = 1
            while dst.with_stem(f"{dst.stem}_v{k}").exists():
                k += 1
            old = dst.with_stem(f"{dst.stem}_v{k}")
            shutil.copyfile(dst, old)
            sel.setdefault("history", []).append(dict(id=lid, file=str(old.relative_to(ROOT)),
                sha256=asr.sha256(old), choice=sel["choices"].get(lid), provenance=prov["takes"].get(lid)))
        if src != dst:
            with tempfile.NamedTemporaryFile(dir=TAKES, delete=False) as tmp:
                with src.open("rb") as f:
                    shutil.copyfileobj(f, tmp)
            Path(tmp.name).replace(dst)
        sel["choices"][lid] = dict(selected=c["variant"], source_file=c["file"], sha256=c["sha256"],
                                    check="passed" if report[lid]["clean"] else "review",
                                    qa=c["qa"], prosody=c["prosody"], ranking=report[lid]["ranking"])
        prov["takes"][lid] = {**c["provenance"], "file": str(dst.relative_to(ROOT)), "source_file": c["file"]}
    write(sel_path, sel)
    write(prov_path, prov)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--batch", action="append", required=True, help="lines.json:folder")
    ap.add_argument("--keep", default="")
    ap.add_argument("--install", action="store_true")
    args = ap.parse_args()
    narr = read(AUDIO / "narration.json")
    keep = set(filter(None, args.keep.split(",")))
    if keep - {l["id"] for l in narr}:
        ap.error("Unknown --keep IDs")
    targets = {l["id"]: l for l in narr if l["id"] not in keep}
    candidates = {k: [] for k in targets}
    history = TakeHistory()
    for spec in args.batch:
        lines, folder = spec.split(":", 1)
        collect(read(ROOT / lines), ROOT / folder, targets, history, candidates)
    library = read(ROOT / "film.json").get("voice_library")
    profile = load_profile(ROOT / library if library else None, asr.language())
    report, picks = select(targets, candidates, profile)
    report.update({lid: {"kept": True} for lid in keep})
    write(AUDIO / "variants_check.json", report)
    print(f"Picked {len(picks)}, kept {len(keep)}. See audio/variants_check.json")
    for lid in targets:
        if not report[lid]["clean"]:
            print("REVIEW" if lid in picks else "MISSING", lid, report[lid].get("pick", ""))
    if args.install:
        install(narr, picks, report)


if __name__ == "__main__":
    main()
