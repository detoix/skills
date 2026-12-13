"""Select checked full-line takes. The caller supplies free ASR and owns the files."""
import hashlib
import json
from pathlib import Path

from voice_profile import distances


EXCLUDE = {"invalid_audio", "identical", "near_duplicate"}


def load_profile(library, language):
    """Use only the current library's language-specific profile, when available."""
    if not library or not language or not all(c.isalnum() or c in "-_" for c in language):
        return None
    path = Path(library) / "profiles" / (language + ".json")
    if not path.is_file():
        return None
    raw = path.read_bytes()
    data = json.loads(raw)
    if data["version"] != 1 or data["language"] != language:
        raise ValueError(f"Incompatible voice profile: {path}")
    return {**data, "sha256": hashlib.sha256(raw).hexdigest()}


def clean(candidate):
    return candidate["first_word_ok"] and not candidate["edits"] and not candidate["qa"]["flags"]


def choose(candidates, profile=None):
    """Only equally clean, comparable attempts can compete on prosody."""
    usable = [c for c in candidates if not EXCLUDE.intersection(c["qa"]["flags"])]
    if not usable:
        return None, {"method": "no_valid_audio"}
    passed = [c for c in usable if clean(c)]
    if not passed:
        # Keep a review copy if the bounded retry budget is exhausted.
        best = min(usable, key=lambda c: (not c["first_word_ok"], c["wer"], len(c["qa"]["flags"])))
        return best, {"method": "review"}
    if len(passed) == 1:
        return passed[0], {"method": "only_clean"}
    reason = "no_profile"
    if profile:
        prompts = profile["prompts"]
        keys = {(c["mood"], c["prompt_sha256"]) for c in passed}
        reason = "incompatible_prompts"
        if len(keys) == 1 and all(m and prompts.get(h) == m for m, h in keys):
            _, common, costs = distances(profile["moods"], passed)
            if "mean_distance" in costs:
                for c, value in zip(passed, costs["mean_distance"]):
                    c["distance"] = value
                best = min(passed, key=lambda c: c["distance"])
                return best, {"method": "mean_distance", "metrics": common,
                              "profile_sha256": profile["sha256"], "distance": best["distance"]}
            reason = "insufficient_data"
    return passed[0], {"method": "first_clean", "reason": reason}


def batch(lines, pending, serial, variants):
    """Preserve text, spans and mood. One generator invocation per round."""
    return [dict(line, id=f"{line['id']}__auto{serial:03d}_{n}")
            for line in lines if line["id"] in pending for n in range(1, variants+1)]
