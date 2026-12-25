#!/usr/bin/env python3
"""Assemble the score from read-only library modules and optional project WAVs.
The bed follows the narration. Foreground cues mark the opening, transitions and outro.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

SR = 48000
ROOT = Path(__file__).resolve().parent.parent
WIPE_LEAD = 0.55   # wipe → first line of a scene (film/film.js WIPE_LEAD)
END_SCREEN = 8.0   # a tail after the last line longer than this is the end screen, scored to the end (not a break)
END_FADE = 3.0     # the score fades over the last seconds of the film only
HOLD_GAP = 0.9     # shorter pauses between lines keep the bed at its speech level
JOIN = 0.015       # przenikanie na kresce taktowej
ENTRY_LEAD = 1.0   # wejście podkładu przed pierwszą kwestią odcinka
PHRASE_OVERRUN = 1.0  # koniec rozdziału: podkład może dograć takt do tylu sekund dalej
PHRASE_RELEASE = 0.3  # wybrzmienie ostatniej frazy podkładu
BRIDGE = 0.3          # podkład gra jeszcze tyle pod następnym nastrojem
BRIDGE_FADE = 1.5     # i schodzi pod niego przez tyle sekund
BARS_PER_PHRASE = 4   # pętla i wariant klimatu to frazy czterotaktowe (nazwy modułów biblioteki)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def project_wav(filename):
    """Project overrides must stay inside the project, even through symlinks."""
    path = (ROOT / filename).resolve()
    if Path(filename).is_absolute() or not path.is_relative_to(ROOT) or path.suffix.lower() != ".wav":
        raise ValueError(f"Expected a relative project WAV path: {filename}")
    return path


class Pack:
    """Resolve local overrides before borrowing from the library. Record only used modules."""

    def __init__(self, cfg, palette):
        self.root = (ROOT / cfg["package"]).resolve()
        self.palette = palette
        self.borrow = cfg["borrow"]
        self.modules = cfg["modules"]
        self.cache = {}
        self.used = {}

    def path(self, mood, kind, palette=None):
        key = f"{mood}/{kind}"
        if palette is None and key in self.modules:
            return project_wav(self.modules[key])
        p = palette or self.borrow.get(mood, self.palette)
        if mood == "przejscia":
            return self.root / p / "przejscia" / f"przejscia_{p}_przejscie_{kind}.wav"
        if len(kind) == 1 and "C" <= kind <= "Z":
            return self.root / p / mood / f"{mood}_warianty_{p}_07_wariant_{kind}_4takty.wav"
        names = {
            "petla": f"{mood}/{mood}_petla_{p}_02_petla_A_4takty.wav",
            "wejscie": f"{mood}/{mood}_warianty_{p}_04_wejscie_1takt.wav",
            "wariant": f"{mood}/{mood}_warianty_{p}_07_wariant_B_4takty.wav",
            "sygnal": f"motyw/motyw_{p}_02_sygnal.wav",
            "tytul": f"motyw/motyw_{p}_03_tytul.wav",
            "ekran": f"motyw/motyw_{p}_04_ekran_koncowy.wav",
        }
        return self.root / p / names[kind]

    def read(self, mood, kind, palette=None):
        path = self.path(mood, kind, palette)
        if path not in self.cache:
            x, sr = sf.read(path, dtype="float32", always_2d=True)
            if sr != SR or x.shape[1] != 2 or not len(x) or not np.isfinite(x).all():
                raise ValueError(f"Expected non-empty stereo {SR} Hz module: {path}")
            self.cache[path] = x
            local = palette is None and f"{mood}/{kind}" in self.modules
            key = f"project:{path.relative_to(ROOT)}" if local else str(path.relative_to(self.root))
            self.used[key] = _sha(path)
        return self.cache[path]


def fades(x, fade_in=0.0, fade_out=0.0):
    y = x.copy()
    a, b = min(len(x), int(fade_in * SR)), min(len(x), int(fade_out * SR))
    if a:
        y[:a] *= (np.sin(np.linspace(0, np.pi / 2, a)) ** 2)[:, None]
    if b:
        y[-b:] *= (np.cos(np.linspace(0, np.pi / 2, b)) ** 2)[:, None]
    return y


def add(bus, x, t):
    i = max(0, int(round(t * SR)))
    n = min(len(x), len(bus) - i)
    if n > 0:
        bus[i:i + n] += x[:n]


def join(parts, overlap=JOIN):
    """Moduły łączone na kreskach taktowych krótkim przenikaniem."""
    out = parts[0]
    for p in parts[1:]:
        j = min(int(overlap * SR), len(out), len(p))
        ramp = np.linspace(0, 1, j, dtype="float32")[:, None]
        mid = out[-j:] * (1 - ramp) + p[:j] * ramp
        out = np.concatenate([out[:-j], mid, p[j:]])
    return out


def phrase_kind(label):
    return {"A": "petla", "B": "wariant"}.get(label, label)


def arrange(pack, mood, length, approved, overrun, entry=True, turn=0, every=3, order=None):
    """Podkład z fraz klimatu: [wejście] A A B A A B …, moduły na kreskach taktowych.

    Odcinek ma trwać około `length` sekund i może dograć do `length` + `overrun`. Frazy grają po kolei; z frazy, która
    się już nie mieści, gra tyle pełnych taktów, ile się zmieści. Niepełnego taktu podkład nie zaczyna.
    Zwraca dźwięk i opis formy."""
    head = [pack.read(mood, "wejscie")] if entry and approved and pack.path(mood, "wejscie").is_file() else []
    kinds = ["wejście"] if head else []
    parts, n = list(head), turn
    seconds = lambda parts: sum(len(p) for p in parts) / SR
    limit = length + overrun

    def nxt(k):
        if approved and order:
            label = order[k % len(order)]
            return pack.read(mood, phrase_kind(label)), f"fraza {label}"
        use_b = approved and k % every == every - 1
        return pack.read(mood, "wariant" if use_b else "petla"), "wariant" if use_b else "fraza"

    while True:
        x, kind = nxt(n)
        if seconds(parts) + len(x) / SR > limit:
            break
        parts.append(x)
        kinds.append(kind)
        n += 1
    release = PHRASE_RELEASE
    bar = len(pack.read(mood, "petla")) / SR / BARS_PER_PHRASE
    bars = int((limit - seconds(parts)) // bar)
    if bars > 0:   # x: fraza, która się nie zmieściła
        parts.append(x[: int(bars * bar * SR)])
        kinds.append(f"{kind}: {bars} {'takt' if bars == 1 else 'takty'}")
        release = bar / 4   # wybrzmienie przez ostatnią ćwierćnutę, do kreski taktowej
    if not parts:   # odcinek krótszy niż takt: tyle, ile się mieści, z wyciszeniem
        parts, kinds, release = [x[: int(max(0.5, length) * SR)]], [f"{kind} (odcinek krótszy niż takt)"], 0.5
    x = fades(join(parts), fade_out=release)
    return x, {"form": kinds, "seconds": round(len(x) / SR, 3)}


def cued_scenes(scenes, cfg):
    """Scenes entered through a foreground cue: the opening signal, then the planned transitions."""
    scenes = list(dict.fromkeys(scenes))
    gestures = cfg["transitions"]
    cued = {s for i, s in enumerate(scenes[2:]) if gestures and gestures[i % len(gestures)] is not None}
    if cfg["opening_signal"]:
        cued.update(scenes[1:2])
    return {s for s in cued if str(s) not in map(str, cfg.get("through", []))}


def plan_segments(tl, cfg):
    """A chapter sets the mood. A line ID can change or silence it until the next cue.
    A bed plays through the pauses until the next one takes over. It ends early only for a foreground cue."""
    lines = sorted(tl["lines"], key=lambda line: line["start"])
    cued = cued_scenes([line["scene"] for line in lines], cfg)
    plan = cfg["plan"]
    through = set(map(str, cfg.get("through", [])))
    segs = []
    offsets = {}
    for key in plan:
        if "+" in key:
            name, seconds = key.split("+")
            offsets.setdefault(name, []).append((float(seconds), key))
    for i, line in enumerate(lines):
        chapter = not i or lines[i - 1]["scene"] != line["scene"]
        chapter_key = str(line["scene"])
        lid = line.get("id")
        points = []
        if lid in plan:
            points.append((line["start"], lid, False))
        elif chapter and (not i or chapter_key not in through):
            if chapter_key not in plan:
                raise ValueError(f"Missing music for chapter {chapter_key}")
            lead = cfg.get("entry_lead", {}).get(chapter_key, ENTRY_LEAD)
            points.append((max(0, line["start"] - lead) if i else 0, chapter_key, line["scene"] in cued))
        for seconds, key in sorted(offsets.get(lid, [])):
            if not 0 <= seconds < line["end"] - line["start"]:
                raise ValueError(f"Music cue outside spoken line: {key}")
            points.append((line["start"] + seconds, key, False))
        for start, key, cue in points:
            if segs:
                prior = segs[-1]
                if start <= prior["start"]:
                    raise ValueError(f"Overlapping music cues at {key}")
                if cue:
                    prior["end"] = min(start, lines[i - 1]["end"] + 0.35)
                    prior["overrun"] = min(PHRASE_OVERRUN, start - prior["end"])
                else:
                    silence = plan[key] is None
                    fade = cfg.get("cut_fades", {}).get(key, 0.7) if silence else BRIDGE_FADE
                    if not np.isfinite(fade) or fade < 0:
                        raise ValueError(f"Invalid fade for {key}")
                    prior.update(end=start if silence else start + BRIDGE, overrun=0.0, cut=fade)
            segs.append({"start": start, "mood": plan[key], "scene": line["scene"]})
    segs[-1].update(end=lines[-1]["end"] + 0.35, overrun=PHRASE_OVERRUN)
    return segs


def level_cue(x, target_db=-21.5, limit_db=6.0):
    """Przejścia z jednego nagrania różnią się głośnością nawet o 10 dB; wyrównanie do wspólnego poziomu, bez ściskania dynamiki."""
    body = x[: max(1, len(x) - int(0.4 * SR))]
    gain = np.clip(target_db - 20 * np.log10(rms(body)), -limit_db, limit_db)
    return x * 10 ** (gain / 20)


def active_mask(vo):
    hop = int(0.01 * SR)
    k = len(vo) // hop
    rms = np.sqrt(np.mean(vo[: k * hop].reshape(k, hop) ** 2, axis=1))
    gate = max(10 ** (-42 / 20), float(np.percentile(rms, 99)) * 0.06)
    return np.pad(np.repeat(rms > gate, hop), (0, len(vo) - k * hop))


def rms(x):
    return float(np.sqrt(np.mean(np.asarray(x, dtype="float64") ** 2)) + 1e-12)


def level_bed(bed, vo, tl, target_db, pause_db, end_db, offsets=None):
    """Poziom podkładu: krzywa pasażowa z kwestii. Pauzy krótsze niż HOLD_GAP nie ruszają poziomu. Po ostatniej kwestii gra end_db.
    offsets: poprawka utworu w dB dla każdej kwestii, w kolejności."""
    lines = sorted(tl["lines"], key=lambda l: l["start"])
    mask = active_mask(vo)
    desired = []
    for l, offset in zip(lines, offsets or [0.0] * len(lines)):
        a, b = int(l["start"] * SR), int(l["end"] * SR)
        m = mask[a:b]
        if m.sum() < SR * 0.2:
            desired.append(None)
            continue
        level = rms(bed[a:b][m])
        desired.append(rms(vo[a:b][m]) / (level * 10 ** ((target_db - offset) / 20)) if level > 1e-6 else None)
    known = [d for d in desired if d is not None]
    base = float(np.median(known)) if known else 1.0
    # A quiet bar under one short line must not drag up the rest of the passage.
    desired = [base if d is None else float(np.clip(d, base / 2, base * 2)) for d in desired]
    # wyrównanie między kwestiami tego samego odcinka: bez skoków większych niż 1,5 dB na kwestię
    db = 20 * np.log10(np.array(desired))
    for i in range(1, len(db)):
        db[i] = np.clip(db[i], db[i - 1] - 1.5, db[i - 1] + 1.5) if lines[i]["scene"] == lines[i - 1]["scene"] else db[i]
    grid = np.arange(0, len(bed) / SR + 0.01, 0.01)
    curve = np.full(len(grid), 20 * np.log10(base) + pause_db)
    for i, l in enumerate(lines):
        curve[(grid >= l["start"] - 0.05) & (grid <= l["end"] + 0.05)] = db[i]
        if i + 1 < len(lines) and lines[i + 1]["start"] - l["end"] < HOLD_GAP:
            curve[(grid > l["end"]) & (grid < lines[i + 1]["start"])] = max(db[i], db[i + 1])
        elif i + 1 < len(lines):
            curve[(grid > l["end"] + 0.05) & (grid < lines[i + 1]["start"] - 0.05)] = max(db[i], db[i + 1]) + pause_db
    curve[grid > lines[-1]["end"] + 0.05] = db[-1] + end_db
    from scipy.ndimage import gaussian_filter1d
    curve = gaussian_filter1d(curve, sigma=20, mode="nearest")   # w pauzach podkład podnosi się łagodnie
    # mowa zawsze wygrywa: krzywa nie przekracza poziomu kwestii na jej początku i końcu
    for i, l in enumerate(lines):
        idx = (grid >= l["start"]) & (grid <= l["end"])
        curve[idx] = np.minimum(curve[idx], db[i] + 0.5)
    curve = gaussian_filter1d(curve, sigma=4, mode="nearest")
    gain = 10 ** (np.interp(np.arange(len(bed)) / SR, grid, curve) / 20)
    return bed * gain.astype("float32")[:, None]


def compose(tl, cfg, pack):
    """Assemble two buses. The opening signal has a window of its own after speech."""
    n = int(tl["duration"] * SR)
    bed = np.zeros((n, 2), dtype="float32")
    fg = np.zeros_like(bed)
    events = []
    lines = sorted(tl["lines"], key=lambda line: line["start"])
    ends = {line["scene"]: line["end"] for line in lines}
    first = lines[0]["scene"]
    pilot = tl.get("opening_only", False)
    opening = cfg["opening_signal"] and (len(ends) > 1 or pilot)
    signal_end = 0.0
    if opening:
        t = ends[first] + 0.2
        stop = next((line["start"] for line in lines if line["scene"] != first), tl["duration"])
        x = pack.read("motyw", "sygnal", cfg["opening_signal_palette"])
        room = round((stop - t) * SR)
        if room <= 0:
            raise ValueError("No room for opening signal. Increase tail_first or disable opening_signal.")
        if len(x) > room:
            x = fades(x[:room], fade_out=0.25)
        signal_end = t + len(x) / SR
        add(fg, x * 10 ** (cfg["title_db"] / 20), t)
        events.append({"bus": "fg", "t": round(t, 3), "cue": "sygnal", "until": round(signal_end, 3)})

    safe = set(cfg["variants_safe"])
    turn = {}
    segments = plan_segments(tl, cfg)
    for seg in segments:
        mood = seg["mood"]
        if mood is None:
            continue
        opening_scene = seg["scene"] == first
        start = seg["start"] if opening_scene else max(seg["start"], signal_end)
        stop = seg["end"] + seg["overrun"]
        if opening and opening_scene:
            stop = min(stop, ends[first])
        if stop <= start:
            continue
        if mood in cfg.get("once", []):
            track = pack.read(mood, "petla")
            limit = tl["duration"] if seg is segments[-1] and not (opening and opening_scene) else stop
            room = round(limit * SR) - round(start * SR)
            x = fades(track[:room], fade_in=0.008, fade_out=seg.get("cut", END_FADE) if len(track) > room else 0.02)
            add(bed, x, start)
            events.append({"bus": "bed", "t": round(start, 3), "mood": mood,
                           "until": round(start + len(x) / SR, 3), "form": ["once"]})
            continue
        bar = len(pack.read(mood, "petla")) / SR / BARS_PER_PHRASE if "cut" in seg else 0
        # The opening starts on the phrase itself, without a quiet pickup bar.
        x, form = arrange(pack, mood, seg["end"] - start + bar, mood in safe, seg["overrun"],
                          entry=start > 0, turn=turn.get(mood, 0), every=cfg["variant_every"].get(mood, 3),
                          order=cfg["phrase_order"].get(mood))
        turn[mood] = turn.get(mood, 0) + 1
        limit = round((stop - start) * SR)
        if len(x) > limit:
            x = fades(x[:limit], fade_out=seg.get("cut", 0.72 if opening_scene else 0.25))
            form["form"][-1] += " (fade)"
        add(bed, fades(x, fade_in=0.008), start)
        events.append({"bus": "bed", "t": round(start, 3), "mood": mood,
                       "until": round(start + len(x) / SR, 3), "planned_until": round(stop, 3), "form": form["form"]})

    gestures = cfg["transitions"]
    if gestures:
        for i, end in enumerate(list(ends.values())[1:-1]):
            t = end + 0.2
            gesture = gestures[i % len(gestures)]
            if gesture is None:
                continue
            x = level_cue(pack.read("przejscia", gesture))
            add(fg, x * 10 ** (cfg["transition_db"] / 20), t)
            events.append({"bus": "fg", "t": round(t, 3), "cue": f"przejscie_{gesture}"})
    if not pilot and cfg["outro"]:
        head = pack.read("motyw", "tytul")[:len(pack.read("motyw", "sygnal"))]
        outro = join([head, pack.read("motyw", "ekran")], overlap=0.05)
        t = lines[-1]["end"] + 0.25
        room = max(0, n - round(t * SR))
        if len(outro) >= room:
            outro = fades(outro[:room], fade_out=END_FADE)
        add(fg, outro * 10 ** (cfg["outro_db"] / 20), t)
        events.append({"bus": "fg", "t": round(t, 3), "cue": "motyw: 2 takty + zakończenie",
                       "seconds": round(len(outro) / SR, 2)})
    return bed, fg, sorted(events, key=lambda event: event["t"])


def score_windows(tl, cfg):
    """Time before each cued scene and after the last line, for the foreground cues."""
    lines = sorted(tl["lines"], key=lambda line: line["start"])
    cued = cued_scenes([line["scene"] for line in lines], cfg)
    windows = [(a["end"], b["start"]) for a, b in zip(lines, lines[1:])
               if a["scene"] != b["scene"] and b["scene"] in cued and a["end"] < b["start"]]
    if lines and lines[-1]["end"] < tl["duration"]:
        windows.append((lines[-1]["end"], tl["duration"]))
    return windows


def mood_offsets(tl, cfg, events):
    """Poprawka głośności utworu, który gra pod daną kwestią: "mood_db" w film.json."""
    beds = [e for e in events if e["bus"] == "bed"]
    middle = lambda line: (line["start"] + line["end"]) / 2
    return [next((cfg.get("mood_db", {}).get(e["mood"], 0.0) for e in reversed(beds) if e["t"] <= middle(line) < e["until"]), 0.0)
            for line in sorted(tl["lines"], key=lambda line: line["start"])]


def break_bed_gain(tl, cfg, n, db=-12.0, fade_seconds=0.25):
    """Additional bed attenuation, including the ending; never raise the bed."""
    if not np.isfinite([db, fade_seconds]).all() or db > 0 or fade_seconds <= 0:
        raise ValueError("bed_break_db must be non-positive and break_fade_seconds positive")
    gain = np.ones(n, dtype="float32")
    depth = 10 ** (db / 20)
    for start, end in score_windows(tl, cfg):
        if end >= tl["duration"] - 0.05 and end - start > END_SCREEN:
            continue                              # the end screen: its level is set in render()
        a, b = max(0, int(start * SR)), min(n, int(end * SR))
        if b <= a:
            continue
        t = np.arange(b - a) / SR
        fade = min(fade_seconds, (end - start) / 2)
        amount = np.minimum(np.clip(t / fade, 0, 1), np.clip((end - start - t) / fade, 0, 1))
        amount = 0.5 - 0.5 * np.cos(np.pi * amount)
        gain[a:b] = np.minimum(gain[a:b], 1 - (1 - depth) * amount)
    return gain


def duck_foreground(m, duck):
    """Pierwszy plan ustępuje tylko mowie: -12 dB pod narracją, poza nią gra na swoim poziomie."""
    return m * (1 - 0.75 * duck).astype("float32")[:, None]


def render(tl, vo, stems=None, mix_settings=None):
    """Miks podkładu i pierwszego planu z nagrań pakietu, poziomy względem głosu. Zwraca miks i partyturę bez wyrównania."""
    settings = mix_settings or {}
    cfg = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))["music"]
    palette = cfg["palette"]
    pack = Pack(cfg, palette)
    bed, fg, events = compose(tl, cfg, pack)
    solo = bed + fg
    n = min(len(bed), len(vo))
    bed, fg = bed[:n], fg[:n]
    vo = vo[:n]
    bed = level_bed(bed, vo, tl, cfg["voice_over_bed_db"], cfg["pause_db"], cfg.get("end_db", cfg["pause_db"]), mood_offsets(tl, cfg, events))
    bed = bed * break_bed_gain(tl, cfg, len(bed), settings.get("bed_break_db", -12.0),
                               settings.get("break_fade_seconds", 0.25))[:, None]
    fg = duck_foreground(fg, duck_envelope(vo, len(fg), tl, cfg))
    if stems is not None:
        stems["bed"] = bed
        stems["foreground"] = fg
    manifest = {"palette": palette, "package": str(pack.root), "sources_sha256": pack.used, "events": events,
                "voice_over_bed_db": cfg["voice_over_bed_db"], "pause_db": cfg["pause_db"]}
    (ROOT / "audio/music_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return bed + fg, solo


HOLD = 2.0       # pauses shorter than this (between words, between lines of one passage) keep the music down
LEAD_IN = 0.35   # the dip starts this long before the narrator does (offline, so it can look ahead)
RAMP_DN = 0.5    # seconds to go down, raised-cosine
RAMP_UP = 1.0    # seconds to come back up, raised-cosine


def duck_envelope(vo, n, tl=None, cfg=None):
    """0..1 'a passage of narration is running' envelope, phrase-level like a mixer's hand on the fader.

    Speech is detected per 10 ms, then every pause shorter than HOLD is bridged, so the music never moves
    between words or between the lines of one passage. The dip begins LEAD_IN before the voice and is a
    RAMP_DN fade; after the passage the music comes back over RAMP_UP. Sample-aligned, length n.
    """
    hop = int(0.01 * SR)
    frames = len(vo) // hop
    rms = np.sqrt(np.mean(vo[: frames * hop].reshape(frames, hop) ** 2, axis=1))
    speech = rms > 0.006
    active = speech.copy()
    # bridge short pauses (hold)
    idx = np.flatnonzero(active)
    if len(idx):
        jumps = np.flatnonzero(np.diff(idx) > 1)
        for j in jumps:
            a, b = idx[j], idx[j + 1]
            if (b - a) * 0.01 < HOLD:
                active[a:b] = True
    # passages → raised-cosine fades, starting LEAD_IN early
    env = np.zeros(frames)
    edges = np.diff(np.concatenate([[0], active.astype(int), [0]]))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    dn, up, lead = int(RAMP_DN / 0.01), int(RAMP_UP / 0.01), int(LEAD_IN / 0.01)
    ramp = lambda k: 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, k))
    for s, e in zip(starts, ends):
        a = max(0, s - lead)
        env[a:e] = 1.0
        r0 = max(0, a - dn + 1)
        env[r0:a] = np.maximum(env[r0:a], ramp(a - r0 + 1)[:-1] if a > r0 else [])
        r1 = min(frames, e + up)
        env[e:r1] = np.maximum(env[e:r1], ramp(up)[::-1][: r1 - e])
    # Override holds only inside actual silence in intentional scored windows.
    if tl is not None:
        for start, end in score_windows(tl, cfg):
            a = max(0, int(np.ceil(start / 0.01)))
            b = min(frames, int(end / 0.01))
            silent = ~speech[a:b]
            edges = np.diff(np.r_[0, silent.astype(int), 0])
            for left, right in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
                left, right = a + left, a + right
                count = right - left
                fade = min(max(1, int(0.2 / 0.01)), count // 2)
                local = np.zeros(count)
                if fade:
                    if left > 0 and env[left - 1] > 0:
                        local[:fade] = (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fade))) * env[left - 1]
                    if right < frames and env[right] > 0:
                        local[-fade:] = np.maximum(local[-fade:],
                            (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, fade))) * env[right])
                elif count:
                    local[:] = max(env[left - 1] if left else 0, env[right] if right < frames else 0)
                env[left:right] = local
        env[speech] = 1.0
    duck = np.repeat(env, hop)
    return np.pad(duck, (0, max(0, n - len(duck))))[:n]


# ---------- loudness (ITU-R BS.1770) ----------
def lufs(x):
    """Integrated loudness of a stereo (n, 2) or mono signal at 48 kHz."""
    x = np.atleast_2d(x.T).T if x.ndim == 1 else x
    b1, a1 = [1.53512485958697, -2.69169618940638, 1.19839281085285], [1, -1.69065929318241, 0.73248077421585]
    b2, a2 = [1, -2, 1], [1, -1.99004745483398, 0.99007225036621]
    k = signal.lfilter(b2, a2, signal.lfilter(b1, a1, x, axis=0), axis=0)
    blk, hop = int(0.4 * SR), int(0.1 * SR)
    ms = np.array([np.sum(np.mean(k[i:i + blk] ** 2, axis=0)) for i in range(0, len(k) - blk + 1, hop)])
    ld = -0.691 + 10 * np.log10(ms + 1e-12)
    ms = ms[ld > -70]
    if not len(ms):
        return -np.inf
    rel = -0.691 + 10 * np.log10(ms.mean()) - 10
    ms = ms[-0.691 + 10 * np.log10(ms) > rel]
    return float(-0.691 + 10 * np.log10(ms.mean()))


def preflight():
    """Check the selected score independently of the voice or any generator."""
    cfg = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))["music"]
    pack = Pack(cfg, cfg["palette"])
    safe = set(cfg["variants_safe"])
    need = set()
    plan = cfg["plan"]
    if cfg["opening_signal"]:
        need.add(("motyw", "sygnal", cfg["opening_signal_palette"]))
    if cfg["outro"]:
        for kind in ("tytul", "sygnal", "ekran"):
            need.add(("motyw", kind, None))
    chapters = sum(key.isdigit() for key in plan)
    for gesture in cfg["transitions"][:max(0, chapters - 2)]:
        if gesture is not None:
            need.add(("przejscia", gesture, None))
    for key, mood in plan.items():
        if mood is None:
            continue
        need.add((mood, "petla", None))
        if mood in safe and mood not in cfg.get("once", []):
            if key != "1" and pack.path(mood, "wejscie").is_file():
                need.add((mood, "wejscie", None))
            for label in cfg["phrase_order"].get(mood) or ["B"]:
                need.add((mood, phrase_kind(label), None))
    missing, dark, invalid, quiet = [], [], [], []
    for mood, kind, palette in sorted(need, key=str):
        module = f"{palette}/{mood}/{kind}" if palette else f"{mood}/{kind}"
        try:
            if not pack.path(mood, kind, palette).is_file():
                missing.append(module)
                continue
            x = pack.read(mood, kind, palette)
            if mood not in ("motyw", "przejscia") and kind != "wejscie":
                if rms(x[:SR]) < max(1e-5, rms(x) / 10):
                    quiet.append(module)
                mono = x.mean(1)
                spec = np.abs(np.fft.rfft(mono)) ** 2
                high = 10 * np.log10(spec[np.fft.rfftfreq(len(mono), 1 / SR) >= 500].sum() / (spec.sum() + 1e-12) + 1e-12)
                if high < -20:
                    dark.append(f"{module} ({high:.0f} dB powyżej 500 Hz)")
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            invalid.append(f"{module} ({exc})")
    print(f"sprawdzono {len(need)} modułów")
    print("brakujące moduły:", ", ".join(missing) or "nic")
    print("nieprawidłowe nagrania:", ", ".join(invalid) or "nic")
    print("cichy początek frazy:", ", ".join(quiet) or "nic")
    print("mogą zniknąć pod głosem:", ", ".join(dark) or "nic")
    return 2 if missing or invalid else 0


if __name__ == "__main__":
    sys.exit(preflight())
