#!/usr/bin/env python3
"""Generate missing narration, check whole lines and assemble one listening file.

With --shorts it records the new lines of the vertical stories in film.json, wherever their words have changed.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

import soundfile as sf

import asr
from check_variants import (AUDIO, ROOT, SHORTS, TAKES, collect, feature_lines, install, provenance, read, select,
                            short_lines, write)
from take_qa import TakeHistory
from take_selection import batch, load_profile


def current(path):
    return asr.sha256(path) if path.is_file() else None


def prepare(narr, homes, scenes, redo, records):
    """Existing accepted audio is never reranked by a routine run."""
    targets, kept, files = {}, {}, {}
    for line in narr:
        if line["scene"] not in scenes:
            continue
        lid = line["id"]
        path = homes[lid]
        files[path] = current(path)
        rec = records.get(lid, {})
        rewritten = path.parent == SHORTS and rec.get("sha256") == files[path] and rec.get("text") != line["say"]
        if lid in redo or not path.is_file() or rewritten:
            targets[lid] = line
            continue
        if (rec.get("sha256") != files[path] or rec.get("text") != line["say"]
                or rec.get("direction") != line["direction"]):
            raise ValueError(f"{lid}: stale or unverified installed take. Check the script and use --redo {lid} if intended.")
        kept[lid] = {"kept": True, "sha256": files[path]}
        # A listener may have chosen a different delivery of the same words.
        mood = (rec.get("generation") or {}).get("mood")
        if line.get("mood") and mood != line["mood"]:
            print(f"{lid}: retaining installed mood {mood}, requested {line['mood']}")
    return targets, kept, files


def generate(command, targets, variants, retries, profile):
    candidates = {lid: [] for lid in targets}
    history = TakeHistory()
    pending = set(targets)
    reports, picks = {}, {}
    for step in range(retries+1):
        if not pending:
            break
        serial = 1
        while (AUDIO / f"auto_{serial:03d}").exists():
            serial += 1
        folder = AUDIO / f"auto_{serial:03d}"
        folder.mkdir()
        lines = batch(targets.values(), pending, serial, 3 if step else variants)
        write(folder / "lines.json", lines)
        print(f"{folder.name}: {len(lines)} takes for {len(pending)} lines", flush=True)
        subprocess.run([*command, "--lines", folder/"lines.json", "--out", folder], cwd=ROOT, check=True)
        collect(lines, folder, targets, history, candidates, generated=True)
        reports, picks = select(targets, candidates, profile)
        pending = {lid for lid, row in reports.items() if row["retry"]}
        write(folder / "checks.json", reports)
    return reports, picks


def listen(scenes, report):
    from build_audio import build_voice, SR
    timeline, voice = build_voice(scenes, TAKES, preview=True)
    if any(line["provisional"] for line in timeline["lines"]):
        raise ValueError("Missing audio for the listening copy")
    with tempfile.NamedTemporaryFile(dir=AUDIO, suffix=".wav", delete=False) as tmp:
        sf.write(tmp.name, voice, SR, subtype="PCM_24")
    path = AUDIO / "review.wav"
    Path(tmp.name).replace(path)
    choices = read(TAKES / "selection.json", {}).get("choices", {})
    lines = []
    for line in timeline["lines"]:
        lid = line["id"]
        row = report[lid]
        choice = choices.get(lid, {})
        review = row.get("clean") is False or choice.get("check") == "review"
        lines.append(dict(id=lid, start=line["start"], end=line["end"], text=line["text"],
                          sha256=row["sha256"], review=review))
        if review:
            pick = next((c for c in row.get("candidates", []) if c["sha256"] == row["sha256"]), None)
            evidence = pick["prosody"] if pick else choice.get("prosody", {})
            lines[-1]["prosody"] = evidence.get("reasons", [])
            print(f"REVIEW {line['start']:.2f}s {lid} — {line['text']}")
    write(AUDIO / "review.json", dict(sha256=asr.sha256(path), lines=lines))
    print(f"Listening file: {path} ({sum(l['review'] for l in lines)} lines to check)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenes", default="all", help="all or comma-separated scene numbers, or story names with --shorts")
    parser.add_argument("--redo", default="", help="explicitly replace only these installed IDs, comma-separated")
    parser.add_argument("--variants", type=int, choices=range(1, 5), help="initial takes per new line")
    parser.add_argument("--retries", type=int, choices=(0, 1), default=1, help="one extra round of three attempts")
    parser.add_argument("--shorts", action="store_true", help="the new lines of the vertical stories")
    parser.add_argument("--plan", action="store_true", help="read-only preflight")
    args = parser.parse_args()
    folder = SHORTS if args.shorts else TAKES
    narr, homes = short_lines() if args.shorts else feature_lines()
    files = {f: current(f) for f in (AUDIO/"narration.json", ROOT/"film.json", provenance(folder), folder/"selection.json")}
    records = read(provenance(folder), {}).get("takes", {})
    if args.shorts and not narr:
        print("The stories in film.json have no new lines.")
        return 0
    ids = {l["id"] for l in narr}
    if not ids or len(ids) != len(narr) or any("__" in lid for lid in ids):
        parser.error("Expected unique narration IDs without variant suffixes")
    available = {l["scene"] for l in narr}
    scenes = available if args.scenes == "all" else {v if args.shorts else int(v) for v in args.scenes.split(",")}
    redo = {v.strip() for v in args.redo.split(",") if v.strip()}
    if not scenes <= available or redo - {l["id"] for l in narr if l["scene"] in scenes}:
        parser.error("Unknown scene or --redo line outside the selected scenes")
    config = read(ROOT / "film.json")
    if not config.get("voice_library"):
        parser.error("Set voice_library in film.json")
    library = (ROOT / config["voice_library"]).expanduser().resolve()
    profile = load_profile(library, config["language"])
    print("Mood profile:", profile["sha256"] if profile else "none, measuring prosody without calibrated limits")
    if profile:
        print("Moods with prosody retries:", sorted(m for m, g in profile["moods"].items() if "retry" in g))
    targets, kept, audio_files = prepare(narr, homes, scenes, redo, records)
    files.update(audio_files)
    if redo:
        # A targeted fix must not start producing the rest of an unfinished film.
        targets = {lid: l for lid, l in targets.items() if lid in redo}
    variants = args.variants or (3 if redo else 1)
    print(f"Keeping {len(kept)}, generating {len(targets)} lines, {variants} initial take(s) each. "
          f"At most {args.retries} extra round(s) for failed lines only.", flush=True)
    if targets:
        tts = Path(os.environ.get("TTS_SKILL", Path.home()/".codex/skills/tts")).expanduser().resolve()
        python = os.environ.get("TTS_PYTHON", tts/".venv/bin/python")
        command = [python, tts/"scripts/narrate.py", "--library", library]
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as plan:
            json.dump(narr, plan, ensure_ascii=False)
            plan.flush()
            subprocess.run([*command, "--lines", plan.name, "--ids", ",".join(targets), "--plan"], cwd=ROOT, check=True)
    if args.plan:
        return 0
    report, picks = generate(command, targets, variants, args.retries, profile) if targets else ({}, {})
    if any(current(f) != h for f, h in files.items()):
        raise RuntimeError("Project changed during generation. Preserving existing takes.")
    failed = []
    for lid in redo:
        if not report[lid]["clean"] and lid in records:
            # A failed repair should never remove an existing choice.
            picks.pop(lid, None)
            report[lid]["preserved_previous"] = True
            failed.append(lid)
    report.update(kept)
    if targets:
        folder.mkdir(parents=True, exist_ok=True)
        write((folder if args.shorts else AUDIO) / "variants_check.json", report)
    missing = [lid for lid in targets if lid not in picks and lid not in failed]
    if picks:
        install(homes, picks, report)
    if failed or missing:
        print("No replacement for:", failed, "No usable audio for:", missing)
        return 2
    if args.shorts:
        for lid in targets:
            print("ready " if report[lid]["clean"] else "REVIEW", lid, "—", next((c["heard"] for c in report[lid]["candidates"]
                                                                                if c["variant"] == report[lid]["pick"]), ""))
    elif len(report) == len(audio_files):
        listen(sorted(scenes), report)
    else:
        print("Targeted repair complete. Other takes are missing in the requested scenes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
