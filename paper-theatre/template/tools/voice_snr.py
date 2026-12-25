#!/usr/bin/env python3
"""How loud is the narration against everything else in a finished mix? (per frequency band, while speaking)

    python3 tools/voice_snr.py film/audio/mix.wav

The narration (film/audio/vo.wav) is fitted into the mix by least squares; whatever is left is music + effects.
Reported: voice-to-rest ratio in dB while the narrator speaks, overall and in the bands that carry speech.
Compare the individual pre-limiter stem levels against the fitted voice when available.
"""
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent
SR = 48000
BANDS = [(80, 300, "80–300 Hz (podstawa głosu)"), (300, 1000, "300–1000 Hz (samogłoski)"), (1000, 4000, "1–4 kHz (spółgłoski)"), (80, 8000, "całe pasmo")]


def main(paths):
    vo, _ = sf.read(ROOT / "film/audio/vo.wav", dtype="float32")
    hop = int(0.05 * SR)
    for path in map(Path, paths):
        mix, _ = sf.read(path, dtype="float32", always_2d=True)
        n = min(len(mix), len(vo)) // hop * hop
        v = vo[:n]
        active = np.repeat(np.mean(v.reshape(-1, hop) ** 2, axis=1) > 0.01 ** 2, hop)
        if not active.any():
            print(f"{path.name}: brak aktywnej narracji")
            continue
        m = mix[:n].mean(1)
        a = np.dot(m, v) / np.dot(v, v)
        print(f"{path.name}: lektor w miksie ×{a:.2f}")

        def powers(x):
            result = []
            for lo, hi, _ in BANDS:
                sos = signal.butter(4, [lo, hi], btype="band", fs=SR, output="sos")
                y = signal.sosfilt(sos, x)
                result.append(np.mean(y[active] ** 2))
            return np.array(result)

        voice = powers(a * v)
        beds = {"resztą": powers(m - a * v)}
        for suffix, name in (("music", "muzyką"), ("effects", "efektami"), ("ambience", "atmosferą")):
            stem = path.with_name(f"{path.stem}_{suffix}.wav")
            if stem.is_file():
                samples, sr = sf.read(stem, dtype="float32", always_2d=True)
                if sr != SR or len(samples) < n:
                    raise ValueError(f"{stem}: stem does not match the mix")
                beds[name] = powers(samples[:n].mean(1))
        for i, (_, _, name) in enumerate(BANDS):
            levels = []
            for bus, energy in beds.items():
                level = f"{10 * np.log10((voice[i] + 1e-12) / energy[i]):.1f} dB" if energy[i] > 1e-12 else "—"
                levels.append(f"nad {bus} {level}")
            print(f"   {name:28s} głos " + ", ".join(levels))


if __name__ == "__main__":
    main(sys.argv[1:])
