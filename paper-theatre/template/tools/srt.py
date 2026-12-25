#!/usr/bin/env python3
"""YouTube subtitles from the narration's word timings → out/<slug>.<language>.srt (film.json)

Cues break at sentence ends and commas, hold at most two lines of ~42 characters and ~6 s,
and use the on-screen spelling (numbers as digits).
"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_LINE, MAX_CHARS, MAX_DUR = 42, 84, 6.0


def ts(ms):
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


# Krótkie słowa, które nie powinny zostać na końcu wiersza ani napisu
WISZACE = {"a", "i", "o", "u", "w", "z", "do", "na", "od", "po", "za", "ze", "we", "ku", "nie", "że", "się", "to", "co", "jak", "czy", "ale", "bo", "przy", "pod", "nad", "dla", "przez", "przed", "jego", "jej", "ich", "tak"}
SPOJNIKI = {"i", "a", "że", "który", "która", "które", "którego", "której", "którzy", "gdzie", "bo", "ale", "więc", "jak", "żeby", "kiedy", "jeżeli"}


def czysto(w):
    return w.strip(".,;:!?…—„”\"").lower()


def koniec_zdania(w):
    return w.rstrip("”\"").endswith((".", "?", "!", "…"))


def wrap(words, polish=False):
    """Split a cue's words into at most two balanced lines, without a dangling short word at the end of the first."""
    text = " ".join(words)
    if len(text) <= MAX_LINE or len(words) == 1:
        return text
    best, cut = None, 1
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        score = max(len(a), len(b)) + (5 if polish and czysto(words[i - 1]) in WISZACE else 0) - (3 if words[i - 1][-1] in ",;:" else 0)
        score += 100 * max(0, max(len(a), len(b)) - MAX_LINE - 3)
        if best is None or score < best:
            best, cut = score, i
    return " ".join(words[:cut]) + "\n" + " ".join(words[cut:])


def podziel(ws, polish=False):
    """Najlepszy podział zdania na napisy: przy przecinkach i spójnikach, bez samotnych słów na końcu."""
    n, koszt, skad = len(ws), [0.0], [0]
    for b in range(1, n + 1):
        naj = None
        for a in range(b - 1, -1, -1):
            text = " ".join(x["w"] for x in ws[a:b])
            czas = ws[b - 1]["e"] - ws[a]["s"]
            if b - a > 1 and (len(text) > MAX_CHARS or czas > MAX_DUR):
                break
            k = koszt[a] + 2.0 + max(0, len(text) - 62) * 0.12
            if not (a == 0 and b == n):
                k += max(0, 22 - len(text)) * 0.35 + max(0, 1.2 - czas) * 4
            if b < n:
                w = ws[b - 1]["w"]
                k += 0 if w[-1] in ",;:—" else 2.0 if polish and czysto(ws[b]["w"]) in SPOJNIKI else 4.5
                k += 7 if polish and czysto(w) in WISZACE else 0
            if naj is None or k < naj:
                naj, sk = k, a
        koszt.append(naj)
        skad.append(sk)
    out, b = [], n
    while b:
        out.append(ws[skad[b]:b])
        b = skad[b]
    return out[::-1]


def captions(tl, language=""):
    polish = language.lower().replace("_", "-").split("-")[0] == "pl"
    """Format the actual release subtitles, including films with no end card."""
    cues = []
    for line in tl["lines"]:
        zdanie = []
        for w in line["words"]:
            zdanie.append(w)
            if koniec_zdania(w["w"]) or w is line["words"][-1]:
                cues += [(c[0]["s"], c[-1]["e"], [x["w"] for x in c]) for c in podziel(zdanie, polish)]
                zdanie = []
    # Match the renderer's Math.round. The encoded film can end half a frame early.
    fps = int(tl["fps"])
    end_ms = math.floor(tl["duration"] * fps + 0.5) * 1000 // fps
    out = []
    for i, (s, e, words) in enumerate(cues):
        start = round(s * 1000)
        if i + 1 == len(cues):
            limit = end_ms
        else:
            next_start = round(cues[i + 1][0] * 1000)
            limit = min(end_ms, max(start + 1, next_start - 40), next_start)
        stop = min(max(round(e * 1000) + 250, start + 1000), limit)
        if not 0 <= start < stop:
            raise ValueError(f"Cue {i+1} has no time on screen. Check the word anchors.")
        out.append(f"{i + 1}\n{ts(start)} --> {ts(stop)}\n{wrap(words, polish)}\n")
    return out


def main():
    tl = json.loads((ROOT / "film/timeline.json").read_text(encoding="utf-8"))
    cfg = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))
    out = captions(tl, cfg["language"])
    path = ROOT / "out" / f"{cfg['slug']}.{cfg['language']}.srt"
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"{path} — {len(out)} cues")


if __name__ == "__main__":
    main()
