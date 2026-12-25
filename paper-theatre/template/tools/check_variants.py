#!/usr/bin/env python3
"""Install a take by hand, or check archived narration batches. See auto_voice.py for new work.

  python tools/check_variants.py --pick s2_06=auto003_1      the take you prefer, after comparing what was heard
  python tools/check_variants.py --batch audio/batch.json:audio/voice_raw [--keep id,id] [--install]
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import soundfile as sf

import asr
from check_takes import compare
import spoken_rules
from take_qa import TakeHistory
from take_selection import choose, clean, load_profile, measurements

ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / "audio"
TAKES, SHORTS = AUDIO / "takes", AUDIO / "shorts"


def read(path, default=None):
    if default is not None and not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=1, allow_nan=False)
    Path(f.name).replace(path)


def feature_lines():
    """The narration of the film and where the chosen take of every line belongs."""
    narr = read(AUDIO / "narration.json")
    return narr, {line["id"]: TAKES / f"output_{i:03d}.wav" for i, line in enumerate(narr, 1)}


def short_lines():
    """New lines of the vertical stories in film.json. The file name of "take" is the ID of the line."""
    film = read(ROOT / "film.json")
    narr, homes = [], {}
    for story, edit in film["shorts"].items():
        for entry in [edit.get("open"), *edit["parts"], *edit["endings"].values()]:
            if not isinstance(entry, dict) or "take" not in entry:
                continue
            path = ROOT / entry["take"]
            if path.parent != SHORTS or path.suffix != ".wav" or "__" in path.stem or not entry.get("direction"):
                raise ValueError(f'{story}: give "{entry["text"][:40]}" a direction and a take such as audio/shorts/{story}_open.wav')
            say, spans = spoken_rules.spoken(entry, film)
            if path.stem not in homes:
                homes[path.stem] = path
                narr.append(dict(id=path.stem, scene=story, direction=entry["direction"], text=entry["text"], say=say, spans=spans))
            elif say != next(line["say"] for line in narr if line["id"] == path.stem):
                raise ValueError(f"{entry['take']}: one recording for two different lines")
    return narr, homes


def provenance(folder):
    return (AUDIO if folder == TAKES else folder) / "provenance.json"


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
        if line.get("mood") and gen.get("mood") != line["mood"]:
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
                 qa=qa, mood=gen.get("mood"), reference_sha256=gen.get("reference_sha256"), metrics={})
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


def install(homes, picks, report):
    """Copy the picks to their places in one folder. A replaced take stays beside the new one, with its record."""
    folder, = {homes[lid].parent for lid in picks}
    folder.mkdir(parents=True, exist_ok=True)
    sel_path, prov_path = folder / "selection.json", provenance(folder)
    sel = read(sel_path, {"choices": {}})
    prov = read(prov_path, {})
    prov.setdefault("takes", {})
    for lid, c in picks.items():
        dst = homes[lid]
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
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
                with src.open("rb") as f:
                    shutil.copyfileobj(f, tmp)
            Path(tmp.name).replace(dst)
        sel["choices"][lid] = dict(selected=c["variant"], source_file=c["file"], sha256=c["sha256"],
                                    check="passed" if report[lid]["clean"] else "review",
                                    qa=c["qa"], prosody=c["prosody"], ranking=report[lid]["ranking"])
        prov["takes"][lid] = {**c["provenance"], "file": str(dst.relative_to(ROOT)), "source_file": c["file"]}
    write(sel_path, sel)
    write(prov_path, prov)


def pick(choices, profile):
    """Install named takes whatever the recogniser wrote. The reader has decided the difference is only spelling."""
    for source in (feature_lines, short_lines):
        if not choices:
            break
        lines, homes = source()
        targets = {line["id"]: line for line in lines if line["id"] in choices}
        candidates, history, picks = {lid: [] for lid in targets}, TakeHistory(), {}
        for folder in sorted({f"auto_{choices[lid].removeprefix('auto').split('_')[0]}" for lid in targets}):
            collect(read(AUDIO / folder / "lines.json"), AUDIO / folder, targets, history, candidates)
        report, _ = select(targets, candidates, profile)
        for lid in targets:
            picks[lid] = next((c for c in candidates[lid] if c["variant"] == f"{lid}__{choices[lid]}"), None)
            if not picks[lid]:
                raise SystemExit(f"{lid}: no take {choices[lid]} with the current words")
            report[lid].update(clean=True, ranking={"method": "manual"})
            print(f"{lid} {choices[lid]}: {picks[lid]['heard']}")
        if picks:
            install(homes, picks, report)
        choices = {lid: v for lid, v in choices.items() if lid not in targets}
    if choices:
        raise SystemExit("Unknown lines: " + ", ".join(choices))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    way = ap.add_mutually_exclusive_group(required=True)
    way.add_argument("--pick", nargs="+", metavar="ID=autoNNN_N")
    way.add_argument("--batch", action="append", help="lines.json:folder")
    ap.add_argument("--keep", default="")
    ap.add_argument("--install", action="store_true")
    args = ap.parse_args()
    library = read(ROOT / "film.json").get("voice_library")
    profile = load_profile(ROOT / library if library else None, asr.language())
    if args.pick:
        return pick(dict(p.split("=", 1) for p in args.pick), profile)
    narr, homes = feature_lines()
    keep = set(filter(None, args.keep.split(",")))
    if keep - {l["id"] for l in narr}:
        ap.error("Unknown --keep IDs")
    targets = {l["id"]: l for l in narr if l["id"] not in keep}
    candidates = {k: [] for k in targets}
    history = TakeHistory()
    for spec in args.batch:
        lines, folder = spec.split(":", 1)
        collect(read(ROOT / lines), ROOT / folder, targets, history, candidates)
    report, picks = select(targets, candidates, profile)
    report.update({lid: {"kept": True} for lid in keep})
    write(AUDIO / "variants_check.json", report)
    print(f"Picked {len(picks)}, kept {len(keep)}. See audio/variants_check.json")
    for lid in targets:
        if not report[lid]["clean"]:
            print("REVIEW" if lid in picks else "MISSING", lid, report[lid].get("pick", ""))
    if args.install and picks:
        install(homes, picks, report)


if __name__ == "__main__":
    main()
