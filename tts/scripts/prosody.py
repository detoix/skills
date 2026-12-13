"""Offline measurements for dry speech. All times are relative to the original WAV."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from scipy import signal

from take_qa import edges, read_mono

RATE, FRAME, HOP = 8000, 400, 80  # 50 ms windows, 10 ms step
STEP = HOP / RATE


def track(frames, center=None):
    """Normalized autocorrelation for 55–480 Hz. Prefer the earliest strong local peak."""
    y = frames - frames.mean(axis=1, keepdims=True)
    spec = np.abs(np.fft.rfft(y, n=1024)) ** 2
    ac = np.fft.irfft(spec)[:, :148]
    # Normalize for both energy and the shrinking overlap at longer lags.
    energy = np.pad(np.cumsum(y*y, axis=1), ((0, 0), (1, 0)))
    norm = energy[:, -1:-149:-1] + energy[:, -1:] - energy[:, :148]
    corr = 2 * ac / np.maximum(norm, 1e-12)
    middle = corr[:, 17:146]
    peaks = np.where((middle > corr[:, 16:145]) & (middle >= corr[:, 18:147]), middle, 0)
    threshold = np.maximum(.60, .97 * peaks.max(axis=1, keepdims=True))
    if center is not None:
        # A strong vowel harmonic can outrank the fundamental for a few frames.
        # Recheck only ambiguous extremes, abstaining if the local signal disagrees.
        distance = np.abs(12*np.log2(RATE / np.arange(17, 146) / center))
        threshold = np.maximum(.60, .85 * peaks.max(axis=1, keepdims=True))
        peaks[:, distance > 11] = 0
    lag = (peaks >= threshold).argmax(axis=1) + 17
    i = np.arange(len(y))
    left, top, right = (corr[i, lag+k] for k in (-1, 0, 1))
    correction = .5 * (right-left) / np.maximum(2*top-left-right, 1e-9)
    f0 = RATE / (lag + np.clip(correction, -.5, .5))
    f0[~(peaks >= threshold).any(axis=1)] = np.nan

    # A relative spectral measure on voiced frames only. Depends on vowels as well as timbre.
    power = np.abs(np.fft.rfft(y * np.hanning(FRAME))) ** 2
    ratio = 10 * np.log10((power[:, 75:190].sum(axis=1)+1e-12) /
                          (power[:, 5:75].sum(axis=1)+1e-12))
    return f0, ratio


def runs(mask):
    return np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1, 2)


def spread(values):
    lo, hi = np.percentile(values, [10, 90])
    return float(hi-lo)


def measure(x, rate, contour=False):
    result = {"seconds": round(len(x)/rate, 4), "qa": edges(x, rate), "metrics": {}, "pauses": []}
    if "invalid_audio" in result["qa"]["flags"]:
        return result
    if rate < RATE or len(x) < rate * .25:
        result["unavailable"] = "need at least 250 ms and 8 kHz"
        return result
    g = math.gcd(rate, RATE)
    x = signal.resample_poly(x, RATE//g, rate//g).astype(float)
    frames = np.lib.stride_tricks.sliding_window_view(x, FRAME)[::HOP]
    db = 10 * np.log10(np.var(frames, axis=1) + 1e-14)
    active = db > max(-80., np.percentile(db, 95)-32.)
    if active.sum() < 12:
        result["unavailable"] = "too little active audio"
        return result
    start, end = np.flatnonzero(active)[[0, -1]]
    times = (np.arange(len(db))*HOP + FRAME/2)/RATE
    silence = np.zeros(len(db), dtype=bool)
    for a, b in runs(~active):
        if a > start and b <= end and b-a >= 15:
            silence[a:b] = True
            result["pauses"].append({"start_s": round(float(times[a]-STEP/2), 3),
                                     "duration_s": round(float((b-a)*STEP), 3)})
    span = end-start+1
    speech_time = (span-silence.sum())*STEP
    m = result["metrics"]
    m["pause_fraction"] = silence.sum() / span
    m["energy_range_db"] = spread(db[active])
    # Energy pulses are a rhythm proxy. No assumptions about alphabet, words or syllables.
    smooth = np.convolve(np.pad(db, 2, mode="edge"), np.ones(5)/5, mode="valid")
    pulses, _ = signal.find_peaks(smooth, distance=9, prominence=4, height=np.percentile(db, 95)-20)
    if len(pulses) >= 4 and speech_time >= 1:
        m["pulses_per_s"] = len(pulses) / speech_time
        intervals = np.diff(pulses)
        local = intervals[intervals <= 40]
        if len(local) >= 6:
            m["pulse_interval_range_ms"] = spread(local)*STEP*1000
            fastest = int(np.argmin(pulses[4:]-pulses[:-4]))
            result["fastest_five_pulses_s"] = [round(float(times[pulses[k]]), 3)
                                               for k in (fastest, fastest+4)]
    hz = np.full(len(db), np.nan)
    tilt = hz.copy()
    for i in range(0, len(db), 512):
        sl = slice(i, i+512)
        hz[sl], tilt[sl] = track(frames[sl])
    hz[~active] = np.nan
    if np.isfinite(hz).sum() >= 20:
        center = np.nanmedian(hz)
        ambiguous = np.flatnonzero(np.abs(12*np.log2(hz/center)) > 11)
        for part in range(0, len(ambiguous), 512):
            idx = ambiguous[part:part+512]
            hz[idx], _ = track(frames[idx], center)
    # Short isolated periodic bursts are poor evidence of pitch.
    for a, b in runs(np.isfinite(hz)):
        if b-a < 4:
            hz[a:b] = np.nan
    voiced = np.flatnonzero(np.isfinite(hz))
    m["voiced_fraction"] = len(voiced) / active.sum()
    if len(voiced) >= 20:
        st = 12*np.log2(hz/100)
        m["pitch_hz"] = np.median(hz[voiced])
        m["pitch_range_st"] = spread(st[voiced])
        m["high_low_db"] = np.median(tilt[voiced])
        steps = np.abs(np.diff(st))
        m["pitch_step_p95_st"] = np.percentile(steps[np.isfinite(steps)], 95)
        # Locate a sustained change, avoiding a single short-lived pitch estimate.
        windows = np.lib.stride_tricks.sliding_window_view(st, 8)
        valid = np.flatnonzero(np.isfinite(windows).all(axis=1))
        if len(valid):
            before = np.median(windows[valid, :4], axis=1)
            after = np.median(windows[valid, 4:], axis=1)
            j = np.argmax(abs(after-before))
            result["largest_pitch_change"] = {"at_s": round(float(times[valid[j]+4]), 3),
                                              "delta_st": round(float(after[j]-before[j]), 3)}
        # Compare successive voiced regions within the last phrase. Abstain on long unvoiced tails.
        last = voiced[-1]
        lower = max(last-45, max(np.flatnonzero(silence), default=-1)+1)
        early = voiced[(voiced >= lower) & (voiced <= last-15)]
        late = voiced[voiced > last-10]
        if end-last <= 25 and len(early) >= 7 and len(late) >= 5:
            m["ending_delta_st"] = np.median(st[late]) - np.median(st[early])
    else:
        result["pitch_unavailable"] = True
    result["metrics"] = {key: round(float(value), 5) for key, value in m.items()}
    if contour:
        result["contour"] = [{"s": round(float(t), 3), "db": round(float(level), 2),
                              "hz": round(float(f), 2) if np.isfinite(f) else None}
                             for t, level, f in zip(times, db, hz)]
    return result


def add_word_evidence(result, words, key=None):
    """Use the same confidence and timing diagnostics for cached and live ASR."""
    words = [w for w in words if isinstance(w.get("p"), (int, float))
             and 0 <= w["p"] <= 1]
    if words:
        weakest = min(words, key=lambda w: w["p"])
        overlaps = []
        for pause in result["pauses"]:
            middle = pause["start_s"] + pause["duration_s"]/2
            for word in words:
                if word.get("s", math.inf)+.05 < middle < word.get("e", -math.inf)-.05:
                    overlaps.append({"at_s": round(middle, 3), "word": word.get("w")})
        result["asr"] = {"pause_midpoints_in_words": overlaps,
                         "key": key,
                         "p10": round(float(np.percentile([w["p"] for w in words], 10)), 4),
                         "weakest": {k: weakest.get(k) for k in ("w", "s", "e", "p")}}


def short_word_pause(pauses, text, words):
    """Longest pause aligned to a short word without a scripted break.

    Require agreement on token boundaries. ASR times are approximate and may
    straddle a silence. Skip ambiguous punctuation or unaligned scripts.
    """
    tokens = text.split()
    if len(tokens) != len(words) or len(words) < 2:
        return None
    boundaries = []
    for i, (left, right) in enumerate(zip(words, words[1:])):
        if not all(isinstance(t, (float, int)) and math.isfinite(t)
                   for t in (left.get("s"), left.get("e"), right.get("s"))):
            return None
        boundaries.append(((left["e"] + right["s"]) / 2, i))
    best = None
    for p in pauses:
        center = p["start_s"] + p["duration_s"]/2
        boundary, i = min(boundaries, key=lambda b: abs(b[0]-center))
        token = tokens[i]
        # A timestamp entirely within silence cannot locate the spoken token.
        if (words[i]["s"] < p["start_s"] and abs(boundary-center) <= .12
                and token.isalpha() and len(token) <= 3
                and token.casefold() == words[i]["w"].casefold()
                and tokens[i+1][0].isalnum()
                and (best is None or p["duration_s"] > best["duration_s"])):
            best = dict(p, after_index=i+1)
    return best


def analyze(path, cache=None, language=None, contour=False, expected_hash=None):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if expected_hash and digest != expected_hash:
        raise ValueError(f"WAV checksum changed: {path}")
    result = {"sha256": digest, **measure(*read_mono(path), contour=contour)}
    if cache and (cache / (digest + ".json")).is_file():
        record = json.loads((cache / (digest + ".json")).read_text(encoding="utf-8"))
        if record.get("sha256") == digest and (not language or record.get("key", {}).get("language") == language):
            add_word_evidence(result, record["words"], record.get("key"))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--contour", action="store_true")
    parser.add_argument("--asr-cache", type=Path)
    parser.add_argument("--language")
    args = parser.parse_args()
    print(json.dumps(analyze(args.wav, args.asr_cache, args.language, args.contour),
                     allow_nan=False, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
