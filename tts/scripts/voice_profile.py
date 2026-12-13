"""Mood profiles, shared candidate distances and held-out listening comparisons."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import statistics

from prosody import analyze


MIN_TAKES = 10


def describe(rows):
    by_mood = defaultdict(list)
    for row in rows:
        by_mood[row["mood"]].append(row["metrics"])
    profile = {}
    for mood, takes in sorted(by_mood.items()):
        stats = {}
        for key in sorted(set().union(*takes)):
            values = [t[key] for t in takes if key in t]
            mid = statistics.median(values)
            mad = statistics.median(abs(x-mid) for x in values)
            stats[key] = dict(n=len(values), median=round(mid, 6), mad=round(mad, 6))
        profile[mood] = {"n": len(takes), "metrics": stats}
    return profile


def deviations(metrics, group):
    """Signed distance in robust standard deviations. Skip sparse or constant features."""
    out = {}
    for k, s in group.get("metrics", {}).items():
        if k in metrics and s["n"] >= MIN_TAKES and s["mad"] > 0:
            out[k] = round((metrics[k]-s["median"]) / (1.4826*s["mad"]), 5)
    return out


def distances(profile, options):
    """Compare only features available for every candidate in the same trial."""
    diffs = [deviations(o["metrics"], profile.get(o["mood"], {})) for o in options]
    common = sorted(set.intersection(*(set(d) for d in diffs)))
    # Use exactly the same features for each candidate. No fitting to listening labels.
    costs = {k: [abs(d[k]) for d in diffs] for k in common}
    if len(common) >= 5 and "pitch_hz" in common:
        costs["mean_distance"] = [round(statistics.mean(abs(d[k]) for k in common), 5) for d in diffs]
    return diffs, common, costs


def calibrate(rows, retry_mad):
    """Fit typical delivery per mood. Score each reference without itself."""
    if type(retry_mad) not in (int, float) or not math.isfinite(retry_mad) or retry_mad <= 0:
        raise ValueError("retry_mad must be a positive finite number")
    profile = describe(rows)
    for mood, group in profile.items():
        subset = [r for r in rows if r["mood"] == mood]
        scores = []
        for i, take in enumerate(subset):
            others = subset[:i] + subset[i+1:]
            if len(others) < MIN_TAKES:
                break
            _, _, costs = distances(describe(others), [take])
            scores.extend(costs.get("mean_distance", []))
        if len(scores) < MIN_TAKES:
            continue
        mid = statistics.median(scores)
        mad = statistics.median(abs(v-mid) for v in scores)
        if mad > 0:
            group["retry"] = dict(n=len(scores), median=mid, mad=mad, multiplier=retry_mad,
                                  limit=round(mid + retry_mad * 1.4826 * mad, 5))
    return profile


def evaluate(rows, trial, options):
    # Exclude every take from the evaluated project, including its installed winner.
    hashes = {o["sha256"] for o in options}
    labels = [o["label"] for o in options]
    if (len(options) < 2 or len(hashes) != len(options) or len(set(labels)) != len(options)
            or trial["selected"] not in labels):
        raise ValueError(f"Need distinct variants and a single known choice for {trial['line']}")
    train = [r for r in rows if r["project"] != trial["project"] and r["sha256"] not in hashes]
    profile = describe(train)
    diffs, common, costs = distances(profile, options)
    if (all("asr" in o for o in options)
            and all(o["asr"]["key"] == options[0]["asr"]["key"] for o in options)):
        costs["asr_p10"] = [1-o["asr"]["p10"] for o in options]
    results = {}
    for name, scores in costs.items():
        best = [k for k, v in zip(labels, scores) if v == min(scores)]
        results[name] = {"closest": best, "credit": (1/len(best) if trial["selected"] in best else 0)}
    return {k: trial[k] for k in ("project", "line", "selected", "source")} | {
        "reference_n": len(train), "common_metrics": common, "results": results,
        "options": [dict(o, deviations=d) for o, d in zip(options, diffs)]}


def summary(trials):
    stats = defaultdict(lambda: {"n": 0, "credit": 0, "chance": 0, "ties": 0})
    for trial in trials:
        for name, result in trial["results"].items():
            s = stats[name]
            s["n"] += 1
            s["credit"] += result["credit"]
            s["chance"] += 1/len(trial["options"])
            s["ties"] += len(result["closest"]) > 1
    return {k: {m: round(v, 4) for m, v in s.items()} for k, s in stats.items()}


def build(manifest):
    from narrate import read_bank, sha

    config = json.loads(manifest.read_text(encoding="utf-8"))
    language = config["language"]
    if not language:
        raise ValueError("Set the narration language for this profile")
    root = manifest.parent
    library = root / config["library"]
    bank = read_bank(library)
    prompts = {}
    for mood, entry in bank.items():
        digest = sha(library / entry["file"])
        if digest != entry["sha256"]:
            raise ValueError(f"Bank checksum changed: {mood}")
        prompts[digest] = mood
    if not prompts or len(prompts) != len(bank):
        raise ValueError("Use a nonempty library with a distinct sample for each mood")

    def inspect(project, record):
        folder = root / config["projects"][project]
        if not record.get("sha256"):
            raise ValueError(f"Missing SHA-256 for {record['file']}")
        data = analyze(folder / record["file"], folder / "audio/asr_cache", language,
                       expected_hash=record["sha256"])
        return data

    rows, seen, selected, sources, excluded = [], set(), {}, {}, []
    rejected = set(config.get("exclude_sha256", []))
    for project, path in config["projects"].items():
        folder = root / path
        film = folder / "film.json"
        if film.exists() and json.loads(film.read_text(encoding="utf-8"))["language"] != language:
            raise ValueError(f"Language mismatch: {project}")
        prov = folder / "audio/provenance.json"
        sources[project] = sha(prov)
        takes = json.loads(prov.read_text(encoding="utf-8"))["takes"]
        for line, rec in takes.items():
            digest = rec["sha256"]
            selected[project, line] = digest
            prompt = (rec.get("generation") or {}).get("prompt_sha256")
            if prompt not in prompts:
                raise ValueError(f"Unknown prompt for {project}/{line}")
            mood = prompts[prompt]
            data = inspect(project, rec)
            if digest in rejected:
                excluded.append(dict(project=project, line=line, reason="excluded by listener"))
                continue
            if digest in seen or "pitch_hz" not in data["metrics"]:
                reason = "duplicate" if digest in seen else "pitch unavailable"
                excluded.append(dict(project=project, line=line, reason=reason))
                continue
            seen.add(digest)
            rows.append(dict(project=project, line=line, mood=mood, sha256=digest, metrics=data["metrics"]))
    if not rows:
        raise ValueError("No reference takes")
    trials = []
    tested = set()
    for trial in config.get("trials", []):
        project = trial["project"]
        key = (project, trial["line"])
        if key in tested:
            raise ValueError(f"Repeated listening trial: {key}")
        tested.add(key)
        options = []
        for option in trial["options"]:
            data = inspect(project, option)
            if option["label"] == trial["selected"] and data["sha256"] != selected[project, trial["line"]]:
                raise ValueError(f"Listening choice and installed take disagree: {trial['line']}")
            options.append(dict(label=option["label"], mood=prompts[option["prompt_sha256"]], **data))
        trials.append(evaluate(rows, trial, options))
    moods = calibrate(rows, config["retry_mad"]) if "retry_mad" in config else describe(rows)
    return {"version": 1, "language": language, "manifest_sha256": sha(manifest),
            "project_sha256": sources, "prompts": prompts, "reference_n": len(rows),
            "excluded": excluded, "moods": moods, "summary": summary(trials), "trials": trials}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("build")
    make.add_argument("manifest", type=Path)
    check = commands.add_parser("inspect")
    check.add_argument("profile", type=Path)
    check.add_argument("wav", type=Path)
    check.add_argument("--mood", required=True)
    check.add_argument("--language", required=True)
    check.add_argument("--asr-cache", type=Path)
    args = parser.parse_args()
    if args.action == "build":
        report = build(args.manifest)
    else:
        profile = json.loads(args.profile.read_text(encoding="utf-8"))
        if args.language != profile["language"] or args.mood not in profile["moods"]:
            parser.error("Use a profile for this language and mood")
        group = profile["moods"][args.mood]
        report = analyze(args.wav, args.asr_cache, args.language)
        report.update(mood=args.mood, reference_n=group["n"],
                      deviations=deviations(report["metrics"], group))
    print(json.dumps(report, allow_nan=False, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
