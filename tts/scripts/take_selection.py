"""Select checked full-line takes. The caller supplies free ASR and owns the files."""
import hashlib
import json
from pathlib import Path

from prosody import add_word_evidence, measure, short_word_pause
from take_qa import read_mono
from voice_profile import MIN_TAKES, distances


EXCLUDE = {"invalid_audio", "identical", "near_duplicate"}


def load_profile(library, language):
    """Use only the current library's language-specific profile, when available."""
    if not library or not language or not all(c.isalnum() or c in "-_" for c in language):
        return None
    path = Path(library) / "profiles" / "direct" / (language + ".json")
    if not path.is_file():
        return None
    raw = path.read_bytes()
    data = json.loads(raw)
    if data["version"] != 1 or data["language"] != language or not data.get("reference_sha256"):
        raise ValueError(f"Incompatible voice profile: {path}")
    return {**data, "sha256": hashlib.sha256(raw).hexdigest()}


def measurements(path, text, words):
    """Run on every readable take, even with ASR or waveform warnings."""
    report = measure(*read_mono(path))
    report.pop("qa")  # History inspection also carries duplicate evidence.
    add_word_evidence(report, words)
    report["short_word_pause"] = short_word_pause(report["pauses"], text, words)
    return report


def assess(candidate, profile):
    """Score each take independently, regardless of competing attempts."""
    evidence = {"reasons": [], "status": "no_profile"}
    if not profile:
        return evidence
    mood = candidate["mood"]
    if not mood or profile["reference_sha256"] != candidate["reference_sha256"]:
        return dict(evidence, status="incompatible_reference")
    group = profile["moods"].get(mood, {})
    diffs, keys, costs = distances(profile["moods"], [candidate])
    evidence.update(profile_sha256=profile["sha256"], deviations=diffs[0], metrics=keys)
    if "mean_distance" not in costs:
        return dict(evidence, status="insufficient_data")
    score = costs["mean_distance"][0]
    evidence.update(distance=score, status="measured")
    limit = group.get("retry")
    if not limit:
        return evidence
    evidence.update(status="calibrated", limit=limit["limit"])
    if score > limit["limit"]:
        evidence["reasons"].append("atypical_delivery")
    # Compare a local interruption to one typical energy pulse interval in
    # this mood. No list of words, languages or prescribed pitch directions.
    pulse = group["metrics"].get("pulses_per_s")
    gap = candidate.get("short_word_pause")
    if pulse and pulse["n"] >= MIN_TAKES and pulse["median"] > 0:
        evidence["pause_limit_s"] = round(1 / pulse["median"], 5)
        if gap and gap["duration_s"] > evidence["pause_limit_s"]:
            evidence["reasons"].append("unexpected_pause")
            evidence["pause_excess"] = round(gap["duration_s"] / evidence["pause_limit_s"] - 1, 5)
    return evidence


def eligible(candidate):
    """An unusual delivery may still win after an automatic retry."""
    return not candidate["qa"]["flags"] and candidate["first_word_ok"] and not candidate["edits"]


def clean(candidate):
    return eligible(candidate) and not candidate["prosody"]["reasons"]


def choose(candidates, profile=None):
    """Assess before choosing, including when there is only one take."""
    for candidate in candidates:
        candidate["prosody"] = assess(candidate, profile)
        candidate.pop("distance", None)
    usable = [c for c in candidates if not EXCLUDE.intersection(c["qa"]["flags"])]
    if not usable:
        return None, {"method": "no_valid_audio"}
    passed = [c for c in usable if eligible(c)]
    if not passed:
        # Keep a review copy if the bounded retry budget is exhausted.
        best = min(usable, key=lambda c: (not c["first_word_ok"], c["wer"], len(c["qa"]["flags"])))
        return best, {"method": "review"}
    if len(passed) == 1:
        return passed[0], {"method": "only_clean" if clean(passed[0]) else "review"}
    reason = "no_profile"
    if profile:
        keys = {(c["mood"], c["reference_sha256"]) for c in passed}
        reason = "incompatible_references"
        if len(keys) == 1 and all(m and h == profile["reference_sha256"] for m, h in keys):
            _, common, costs = distances(profile["moods"], passed)
            if "mean_distance" in costs:
                for c, value in zip(passed, costs["mean_distance"]):
                    c["distance"] = value
                # A local interruption adds only the excess fraction of a beat.
                # Never discard the original on prosody alone.
                best = min(passed, key=lambda c: c["distance"] + c["prosody"].get("pause_excess", 0))
                return best, {"method": "mean_distance", "metrics": common,
                              "profile_sha256": profile["sha256"], "distance": best["distance"],
                              "pause_excess": best["prosody"].get("pause_excess", 0)}
            reason = "insufficient_data"
    best = next((c for c in passed if clean(c)), passed[0])
    return best, {"method": "first_clean" if clean(best) else "review", "reason": reason}


def batch(lines, pending, serial, variants):
    """Preserve text, spans and mood. One generator invocation per round."""
    return [dict(line, id=f"{line['id']}__auto{serial:03d}_{n}")
            for line in lines if line["id"] in pending for n in range(1, variants+1)]
