"""Waveform checks on raw takes, before trim, fades or mixing. No model or file writes."""
import hashlib
from pathlib import Path

import numpy as np
import soundfile as sf


def read_mono(path):
    x, rate = sf.read(path, dtype="float32", always_2d=True)
    return x.mean(axis=1), rate


def edges(x, rate):
    """Match the editor's centred 10 ms RMS window and relative -36 dB activity threshold."""
    if not len(x) or not np.isfinite(x).all() or not np.any(x):
        return {"flags": ["invalid_audio"]}
    n = min(len(x), max(1, round(rate * .01)))
    power = np.cumsum(np.pad(x.astype(float)**2, (n//2 + 1, (n-1)//2)))
    env2 = power[n:] - power[:-n]
    hot = np.flatnonzero(env2 > env2.max() * 10**(-36/10))
    lead = int(hot[0]) * 1000 / rate
    tail = (len(x) - 1 - int(hot[-1])) * 1000 / rate
    flags = []
    if lead < 10:
        flags.append("short_start")
    if tail < 30:
        flags.append("short_end")
    if np.max(np.abs(x)) >= 32767 / 32768:
        flags.append("peak_at_limit")
    return {"start_margin_ms": round(lead, 2), "end_margin_ms": round(tail, 2), "flags": flags}


def similarity(x, y, rate):
    """Aligned raw signals of the same text. Shared starts alone cannot prove identical takes."""
    n = min(len(x), len(y), 2 * rate)
    if n < .2 * rate:
        return None

    def correlation(a, b):
        a = a.astype(float) - a.mean(dtype=float)
        b = b.astype(float) - b.mean(dtype=float)
        norm = np.sqrt(np.sum(a*a) * np.sum(b*b))
        return float(np.sum(a*b) / norm) if norm > 1e-8 else 0.

    start = correlation(x[:n], y[:n])
    if start < .995:
        return None
    size = min(len(x), len(y))
    full = correlation(x[:size], y[:size])
    near = abs(len(x) - len(y)) <= .02 * rate and full >= .995
    return {"kind": "near_duplicate" if near else "same_start",
            "start_correlation": round(start, 7), "correlation": round(full, 7)}


class TakeHistory:
    """Track hashes across all texts and compare waveforms only for matching spoken text."""

    def __init__(self):
        self.by_hash = {}
        self.by_text = {}

    def add(self, text, path, digest):
        path = Path(path)
        self.by_hash.setdefault(digest, path)
        self.by_text.setdefault(text, {})[path] = digest

    def inspect(self, text, path, digest):
        path = Path(path)
        x, rate = read_mono(path)
        result = edges(x, rate)
        previous = self.by_hash.get(digest)
        match = None
        if previous is not None:
            match = {"kind": "identical", "other": str(previous)}
        elif "invalid_audio" not in result["flags"]:
            for old, old_hash in self.by_text.get(text, {}).items():
                if old == path or not old.is_file() or hashlib.sha256(old.read_bytes()).hexdigest() != old_hash:
                    continue
                y, sr = read_mono(old)
                if sr != rate or not np.isfinite(y).all():
                    continue
                info = similarity(x, y, rate)
                if info:
                    match = {**info, "other": str(old)}
                    if info["kind"] == "near_duplicate":
                        break
        if match:
            result["match"] = match
            result["flags"].append(match["kind"])
        self.add(text, path, digest)
        return result


HOP = 0.01


def pitch(frame, sr):
    if not len(frame) or not np.isfinite(frame).all():
        return np.nan
    frame = frame - frame.mean()
    if np.sqrt(np.mean(frame ** 2)) < 1e-4:
        return np.nan
    ac = np.correlate(frame, frame, "full")[len(frame) - 1:]
    lo, hi = int(sr / 320), int(sr / 70)
    if hi >= len(ac):
        return np.nan
    k = lo + int(np.argmax(ac[lo:hi]))
    return sr / k if ac[k] > 0.3 * ac[0] else np.nan


def nuclei(x, sr):
    n = int(HOP * sr)
    frames = [x[i:i + 2 * n] for i in range(0, len(x) - 2 * n, n)]
    if len(frames) < 5:
        return []
    db = np.array([20 * np.log10(np.sqrt(np.mean(f ** 2)) + 1e-9) for f in frames])
    db = np.convolve(np.pad(db, 2, mode="edge"), np.ones(5) / 5, "valid")
    peaks = [i for i in range(2, len(db) - 2) if db[i] == max(db[i - 2:i + 3]) and db[i] > db.max() - 20]
    # keep the strongest peaks at least 60 ms apart
    chosen = []
    for i in sorted(peaks, key=lambda i: -db[i]):
        if all(abs(i - j) >= 6 for j in chosen):
            chosen.append(i)
        if len(chosen) == 3:
            break
    out = []
    for i in sorted(chosen):
        a = i
        while a > 0 and db[a - 1] > db[i] - 6:
            a -= 1
        b = i
        while b < len(db) - 1 and db[b + 1] > db[i] - 6:
            b += 1
        # Five overlapping 20 ms frames cover one continuous 60 ms window.
        f0 = pitch(x[max(0, i - 2)*n:(i + 4)*n], sr)
        out.append({"db": float(db[i]), "st": float(12 * np.log2(f0 / 100)) if np.isfinite(f0) else np.nan, "len": (b - a + 1) * HOP})
    return out
