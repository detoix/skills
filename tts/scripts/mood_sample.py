"""Prepare a mood for listening or registration. No synthesis or reference processing."""
import hashlib
import io
import sys
from pathlib import Path

import numpy as np
import soundfile as sf


def soften_harshness(audio, rate):
    """Apply a narrow, symmetric dip around 7.8 kHz without changing timing."""
    from scipy import signal

    frequencies = [0, 6800, 7140, 7470, 7780, 8000, 8380, 8750, rate / 2]
    db = np.array([0, 0, -0.6, -2.5, -4.5, -3.8, -1, 0, 0])
    taps = signal.firwin2(513, frequencies, 10 ** (db / 20), fs=rate)
    if audio.ndim == 2:
        taps = taps[:, None]
    result = signal.fftconvolve(audio, taps, mode="same", axes=0)
    if np.max(np.abs(result)) >= 1:
        raise ValueError("Mood correction would clip. Reduce the input level first.")
    output = io.BytesIO()
    sf.write(output, result, rate, format="WAV", subtype="PCM_24")
    return output.getvalue()


def prepare(source, root, bank, soften):
    raw = Path(source).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    audio, rate = sf.read(io.BytesIO(raw))
    if not audio.size or not np.isfinite(audio).all() or not np.any(audio):
        raise ValueError("Mood sample must contain finite, audible audio.")
    if not soften:
        return raw, raw, None
    if rate <= 17500:
        print(f"Keeping the {rate} Hz mood unchanged: the filter needs frequencies up to 8750 Hz.", file=sys.stderr)
        return raw, raw, None
    if (root / "previews" / f"{digest}.wav").exists() or any(
        entry.get("correction") and entry.get("sha256") == digest for entry in bank.values()
    ):
        raise ValueError("Already processed. Supply the original mood sample or use --no-soften-harshness.")
    return raw, soften_harshness(audio, rate), "soften-harshness"


def store_once(folder, data, suffix):
    """Keep immutable originals and listening copies by content hash."""
    path = folder / (hashlib.sha256(data).hexdigest() + suffix)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as file:
            file.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError(f"Stored sample has changed: {path}")
    return path
