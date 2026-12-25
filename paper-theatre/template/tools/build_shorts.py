#!/usr/bin/env python3
"""Build the sound, captions and picture clock of each vertical story from verified recordings.

python tools/build_shorts.py [--only STORY] [--skip-asr | --qa-only]
For the complete render and encoded-file checks use tools/vertical.py. See references/shorts.md.
"""
import argparse
import copy
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_audio as audio
import music as score
import spoken_rules

SR, FPS = 48000, 30
LEAD, GAP = 0.12, 0.20
CFG = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))
SHORTS = CFG.get("shorts", {})


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def editions(story):
    """Each export inherits the same opening, body and stage from the story."""
    edit = SHORTS[story]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", story) or not edit.get("parts") or not edit.get("title"):
        raise ValueError(f"{story}: use a filename-safe story ID, title and nonempty parts")
    endings = edit.get("endings")
    if not endings or set(endings) - {"youtube", "social"}:
        raise ValueError(f"{story}: supply endings.youtube, endings.social or both")
    if "youtube" in endings and not endings["youtube"].get("banner", "").strip():
        raise ValueError(f"{story}: supply the YouTube banner in the film's language")
    if "social" in endings:
        if endings["social"].get("banner") or story + "_social" in SHORTS:
            raise ValueError(f"{story}: social uses its own ending and cover, no banner or _social story")
        cover = Path(edit["cover"])
        path = (ROOT / "film" / cover).resolve()
        if (cover.is_absolute() or not path.is_relative_to(ROOT / "film") or not path.is_file()
                or cover.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}):
            raise ValueError(f"{story}: cover must point to an image inside film/")
    narrated = [e for e in endings.values() if "take" in e]
    if len(narrated) == 2:
        a, b = narrated
        if a["text"] == b["text"] or sha(ROOT / a["take"]) == sha(ROOT / b["take"]):
            raise ValueError(f"{story}: use distinct narrated endings")
    return {story + ("_social" if variant == "social" else ""):
            dict(edit, story=story, variant=variant, close=close) for variant, close in endings.items()}


def source_inputs(stories):
    source_ids = {part[0] for story in stories for part in SHORTS[story]["parts"] if isinstance(part, list)}
    if not source_ids:
        return {}, None, {}, {}
    timeline_path, manifest_path, provenance_path = ROOT / "film/timeline.json", ROOT / "audio/manifest.json", ROOT / "audio/provenance.json"
    full = json.loads(timeline_path.read_text(encoding="utf-8"))
    manifests = {item["id"]: item for item in json.loads(manifest_path.read_text(encoding="utf-8"))["takes"]}
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))["takes"]
    narration = {item["id"]: item for item in json.loads((ROOT / "audio/narration.json").read_text(encoding="utf-8"))}
    voice_path = ROOT / "film/audio/vo.wav"
    voice, sr = sf.read(voice_path, dtype="float32")
    if sr != SR or voice.ndim != 1 or not np.isfinite(voice).all():
        raise ValueError(f"{voice_path}: expected a finite mono {SR} Hz master")
    evidence = {}
    for sid in source_ids:
        selected = manifests[sid]
        digest = sha(ROOT / selected["take"])
        if digest != selected["sha256"] or digest != provenance.get(sid, {}).get("sha256"):
            raise ValueError(f"{sid}: selected recording differs from manifest or provenance")
        if not selected["text"] == provenance[sid]["text"] == narration[sid]["say"]:
            raise ValueError(f"{sid}: recorded text differs from the selected narration")
        evidence[sid] = {"selected_take": selected["take"], "selected_take_sha256": digest,
                         "selected_take_provenance": provenance[sid],
                         "source_raw_trim_seconds": selected["trim_seconds"],
                         "source_processed_duration": selected["duration_trimmed"]}
    film = ROOT / CFG["shorts_source"] if CFG.get("shorts_source") else None
    source = {"film": str(film.relative_to(ROOT)) if film else None, "film_sha256": sha(film) if film else None,
              "timeline": "film/timeline.json", "timeline_sha256": sha(timeline_path),
              "voice_master": "film/audio/vo.wav", "voice_master_sha256": sha(voice_path),
              "manifest_sha256": sha(manifest_path), "provenance_sha256": sha(provenance_path),
              "processing": "Reuse the arranged, levelled voice master, including its approved pause edits; no tempo or pitch change."}
    return {item["id"]: item for item in full["lines"]}, voice, evidence, source


def edit_voice(name, edit, source_lines, source_voice, evidence, source):
    lines, clips, used = [], [], []
    gap = round(edit.get("gap", GAP) * SR)
    gaps = edit.get("gaps", {})
    allowed = {str(i + 1) for i in range(len(edit["parts"]))}
    if edit.get("open"):
        allowed.add("open")
    if set(gaps) - allowed or any(not np.isfinite(t) or t < 0 for t in gaps.values()):
        raise ValueError(f"{name}: invalid pause after opening or part")
    def after(key):
        return round(gaps[str(key)] * SR) if str(key) in gaps else gap
    position = round(edit.get("lead", LEAD) * SR)
    if gap < 0 or position < 0:
        raise ValueError(f"{name}: lead and gap cannot be negative")
    if edit.get("open"):
        line, clip, record = extra_line(edit["story"], "open", edit["open"], position)
        lines.append(line)
        clips.append((position, clip))
        used.append(record)
        position += len(clip) + after("open")
    clean = lambda w: w.lower().lstrip('„"(«')
    for number, part in enumerate(edit["parts"], 1):
        if isinstance(part, dict):
            line, clip, record = extra_line(edit["story"], f"body_{number}", part, position)
            lines.append(line)
            clips.append((position, clip))
            used.append(record)
            position += len(clip) + after(number)
            continue
        sid, first_word, last_word = part
        original = source_lines[sid]
        words = copy.deepcopy(original["words"])
        start, stop = original["start"], original["end"]
        def boundary(prefix, lo):
            for i in range(lo, len(words)):
                if clean(words[i]["w"]).startswith(prefix.lower()):
                    return i
            raise ValueError(f"{name}, {sid}: cannot find cut at {prefix!r}")
        left = boundary(first_word, 0) if first_word else 0
        right = boundary(last_word, left) if last_word else len(words) - 1
        if left:
            start = max(start, words[left]["s"] - 0.08, min(words[left - 1]["e"], words[left]["s"]))
        if right + 1 < len(words):
            stop = min(stop, words[right]["e"] + 0.14, max(words[right]["e"], words[right + 1]["s"]))
        words = words[left:right + 1]
        a, b = round(start * SR), round(stop * SR)
        if not words or not 0 <= a < b <= len(source_voice) or b - a < SR // 200:
            raise ValueError(f"{name}: invalid or empty voice interval for {sid}")
        clip = source_voice[a:b].copy()
        fade = min(round(0.006 * SR), len(clip) // 2)
        clip[:fade] *= np.linspace(0, 1, fade)
        clip[-fade:] *= np.linspace(1, 0, fade)
        offset = position / SR - a / SR
        corrections = []
        # a word aligned over a silent onset moves to the first audible 5 ms frame, only within its own interval
        frame = round(0.005 * SR)
        rms = np.sqrt(np.mean(clip[:len(clip) // frame * frame].reshape(-1, frame) ** 2, axis=1))
        gate = max(0.002, float(np.max(rms)) * 0.035)
        for word in words:
            local_start = max(0.0, word["s"] - a / SR)
            local_end = max(local_start, min(len(clip) / SR, word["e"] - a / SR))
            lo, hi = max(0, int(local_start / 0.005)), min(len(rms), int(np.ceil(local_end / 0.005)))
            hot = np.flatnonzero(rms[lo:hi] > gate)
            if len(hot) and (lo + hot[0]) * 0.005 - local_start > 0.16:
                corrected = max(local_start, (lo + hot[0]) * 0.005 - 0.02)
                corrections.append({"word": word["w"], "source_start": word["s"], "corrected_source_start": round(a / SR + corrected, 4)})
                word["s"] = a / SR + corrected
            word["s"] = round(max(position / SR, word["s"] + offset), 4)
            word["e"] = round(min((position + len(clip)) / SR, word["e"] + offset), 4)
            assert word["e"] >= word["s"], word
        end = (position + len(clip)) / SR
        lines.append({"id": sid, "scene": 1, "source_scene": original["scene"], "text": " ".join(w["w"] for w in words),
                      "start": round(position / SR, 4), "end": round(end, 4), "words": words})
        clips.append((position, clip))
        used.append({"id": sid, **copy.deepcopy(evidence[sid]), "voice_master_interval_seconds": [a / SR, b / SR],
                     "short_interval_seconds": [position / SR, end], "boundary_fades_seconds": 0.006, "word_onset_corrections": corrections})
        position += len(clip) + after(number)
    close_start = position / SR   # exact: both exports share every sample up to here
    if "take" in edit["close"]:
        line, clip, record = extra_line(name, "close", edit["close"], position)
        lines.append(line)
        clips.append((position, clip))
        used.append(record)
        position += len(clip)
    social = edit["variant"] == "social"
    outro = edit.get("outro", 0.6)
    if outro < 0:
        raise ValueError(f"{name}: negative outro")
    step = SR // FPS
    # Round up to a frame after speech, then append the entire social cover.
    frames = (position + round(outro * SR) + step - 1) // step + (32 if social else 0)
    voice = np.zeros(frames * step, dtype="float32")
    for pos, clip in clips:
        voice[pos:pos + len(clip)] = clip
    timeline = {"fps": FPS, "frames": frames, "duration": frames / FPS, "short": name,
                "story": edit["story"], "variant": edit["variant"], "title": edit["title"],
                "close_start": close_start, "outro_start": lines[-1]["end"], "lines": lines}
    if edit["variant"] == "youtube":
        timeline["banner"] = edit["close"]["banner"]
        trigger = edit["close"].get("banner_word")
        matches = [w["s"] for w in lines[-1]["words"] if trigger and clean(w["w"]).startswith(trigger.lower())]
        if trigger and not matches:
            raise ValueError(f"{name}: banner_word {trigger!r} missing in closing line")
        timeline["banner_start"] = matches[0] if trigger else timeline["close_start"]
    if social:
        timeline["cover"] = {"path": edit["cover"], "transition": frames - 32, "hold": frames - 25,
                             "keyframe": frames - 14, "thumbnailOffset": round((frames - 14) * 1000 / FPS)}
    timeline["captions"] = captions(lines, edit.get("phrases", {}))
    timeline["title_end"] = min(lines[0]["end"], edit.get("title_seconds", 2.2))
    proof = {"title": edit["title"], "source": source if any(isinstance(p, list) for p in edit["parts"]) else {}, "takes": used,
             "output": {"duration": frames / FPS, "sample_rate": SR, "lead_seconds": lines[0]["start"],
                        "interline_gap_seconds": gap / SR, "gaps": gaps, "outro_seconds": outro}}
    return timeline, voice, proof


def extra_line(name, part, entry, position):
    """Align a newly recorded line anywhere in the story. Spoken spelling and caption spelling may differ."""
    import asr
    path = ROOT / entry["take"]
    records = json.loads((ROOT / "audio/shorts/provenance.json").read_text(encoding="utf-8"))["takes"]
    say, spans = spoken_rules.spoken(entry, CFG)
    digest = sha(path)
    record = next((r for r in records.values() if r.get("sha256") == digest and r.get("text") == say), None)
    if not record:
        raise ValueError(f"{path}: no recording of these words. Run tools/auto_voice.py --shorts")
    raw = audio.load_take(path)
    bounds = audio.trim_bounds(raw)
    x = audio.trim(raw)
    x, seg = audio.tidy_pauses(x, audio.CFG.get("pause_cap", 0.62), audio.CFG.get("pause_keep", 0.5), with_map=True)
    x, gain = audio.level(x, audio.VOICE_RMS)
    (heard,), _ = asr.transcribe([path], verbose=False)
    off, dur = bounds[0] / SR, len(x) / SR
    words_heard = [audio.Heard(w["w"], min(audio.map_time(max(w["s"] - off, 0.0), seg), dur), min(audio.map_time(max(w["e"] - off, 0.0), seg), dur))
                   for w in heard["words"]]
    times, literal, ratio = audio.word_times(words_heard, say, dur)
    if (any(not isinstance(n, int) or n < 1 for _, n in spans)
            or len(times) != sum(n for _, n in spans)
            or " ".join(w for w, _ in spans) != " ".join(entry["text"].split())):
        raise ValueError(f"{name}_{part}: caption spans must cover the spoken words and match the display text")
    words = [{"w": w, "s": round(position / SR + s, 4), "e": round(position / SR + e, 4)}
             for w, s, e in audio.spans_to_tokens(spans, times)]
    line = {"id": f"{name}_{part}", "scene": 1, "source_scene": None, "text": entry["text"],
            "start": round(position / SR, 4), "end": round(position / SR + dur, 4), "words": words, part: True}
    proof = {"id": line["id"], "selected_take": entry["take"], "selected_take_sha256": digest, "selected_take_provenance": record,
             "gain_db": round(float(audio.db(gain)), 2), "asr": literal, "asr_match": round(ratio, 3),
             "short_interval_seconds": [line["start"], line["end"]]}
    return line, x.astype("float32"), proof


def make_music(edit, tl, vo, source_lines):
    cfg = CFG["music"]
    first = next((source_lines[p[0]] for p in edit["parts"] if isinstance(p, list)), None)
    if "mood" in edit:
        mood = edit["mood"]
    elif first is None:
        mood = None
    else:
        mood = cfg["plan"][str(first["scene"])]
        for line in source_lines.values():
            if line["scene"] == first["scene"] and line["start"] <= first["start"]:
                mood = cfg["plan"].get(line["id"], mood)
    n = len(vo)
    bed = np.zeros((n, 2), dtype="float32")
    foreground = np.zeros_like(bed)
    proof = {"mood": mood, "form": [], "foreground": [], "sources_sha256": {}}
    if mood is None:
        return bed, foreground, proof
    pack = score.Pack(cfg, cfg["palette"])
    bar = len(pack.read(mood, "petla")) / SR / score.BARS_PER_PHRASE
    x, form = score.arrange(pack, mood, tl["duration"] + bar, mood in cfg["variants_safe"], 0.5,
                            entry=False, every=cfg["variant_every"].get(mood, 3), order=cfg["phrase_order"].get(mood))
    tail = min(1.1, max(0.4, tl["duration"] - tl["outro_start"]))
    score.add(bed, score.fades(x[:n], fade_in=0.12, fade_out=tail), 0.0)
    bed = score.level_bed(bed, vo, tl, cfg["voice_over_bed_db"], cfg["pause_db"], cfg.get("end_db", cfg["pause_db"]),
                          [cfg.get("mood_db", {}).get(mood, 0.0)] * len(tl["lines"])).astype("float32")
    room = n - round(tl["outro_start"] * SR)
    if cfg["outro"] and room > 0:
        ending = pack.read("motyw", "ekran")[-room:]
        start = (n - len(ending)) / SR
        fade = min(0.35, len(ending) / (2 * SR))
        score.add(foreground, score.fades(score.level_cue(ending, target_db=-26), fade_in=min(0.09, fade), fade_out=fade), start)
        proof["foreground"].append({"start": start, "module": "motyw/ekran"})
    mask = score.active_mask(vo)
    active = np.pad(mask, (0, n - len(mask)))
    proof.update(palette=cfg["palette"], package=str(pack.root), sources_sha256=pack.used, form=form["form"],
                 voice_over_bed_db=audio.db(score.rms(vo[active]) / score.rms(bed[active])))
    return bed, foreground, proof


def make_effects(tl, voice):
    code = ("import fs from 'node:fs'; import {soundCues} from './film/shorts/shorts.js'; "
            "console.log(JSON.stringify(soundCues(JSON.parse(fs.readFileSync(0,'utf8')))))")
    events = json.loads(subprocess.check_output(["node", "--input-type=module", "-e", code],
                                               cwd=ROOT, input=json.dumps(tl), text=True))
    levels, gains = [], {}
    effects, ambience, records = audio.sound_buses(events, len(voice), levels)
    mask = score.active_mask(voice)
    active = np.pad(mask, (0, len(voice) - len(mask)))
    duck = score.duck_envelope(voice, len(voice))
    for bus, distance, depth in ((effects, 20, 0.45), (ambience, 27, 0.2)):
        gain = 1.0
        if np.any(active) and score.rms(bus[active]) > 1e-9:
            gain = min(0.40, score.rms(voice[active]) / (10 ** (distance / 20) * score.rms(bus[active])))
        envelope = gain * (1 - depth * duck)
        gains["effects" if bus is effects else "ambience"] = envelope
        bus *= envelope[:, None]
    audio.review_effects(records, levels, voice, gains)
    return effects, ambience, records


def finalize_mix(out, vo, bed, foreground, effects, ambience):
    raw = np.repeat(vo[:, None], 2, axis=1) + bed + foreground + effects + ambience
    mixed = audio.true_peak_limit(raw * 10 ** ((-14 - score.lufs(raw)) / 20), ceiling_db=-3.0)
    for _ in range(2):
        delta = -14 - score.lufs(mixed)
        if abs(delta) < 0.05:
            break
        mixed = audio.true_peak_limit(mixed * 10 ** (delta / 20), ceiling_db=-3.0)
    if not np.isfinite(mixed).all():
        raise ValueError("Invalid sample in vertical mix")
    sf.write(out / "mix_next.wav", mixed, SR, subtype="PCM_24")
    (out / "mix_next.wav").replace(out / "mix.wav")
    for stem, x in (("music_bed", bed), ("music_foreground", foreground), ("effects", effects), ("ambience", ambience)):
        sf.write(out / f"{stem}.wav", x, SR, subtype="PCM_24")
    return {"integrated_lufs_estimate": score.lufs(mixed), "sample_peak_dbfs": audio.db(np.abs(mixed).max()),
            "true_peak_limiter_ceiling_db": -3.0, "clipped_samples": int(np.sum(np.abs(mixed) >= 1)), "mix_sha256": sha(out / "mix.wav")}


def asr_check(out, tl, voice):
    """Recognise each line of the short with the film's recogniser and keep the literal hypothesis."""
    import asr
    folder = out / "lines"
    folder.mkdir(exist_ok=True)
    paths = []
    for i, line in enumerate(tl["lines"]):
        f = folder / f"{i:03}.wav"
        sf.write(f, voice[round(line["start"] * SR):round(line["end"] * SR)], SR, subtype="PCM_24")
        paths.append(f)
    results, _ = asr.transcribe(paths, verbose=False)
    norm = lambda text: re.sub(r"[^\w]+", " ", text.lower()).strip()
    records = []
    for line, r in zip(tl["lines"], results):
        sim = difflib.SequenceMatcher(None, norm(line["text"]), norm(r["text"])).ratio()
        records.append({"id": line["id"], "expected_caption_text": line["text"], "free_asr": r["text"],
                        "character_similarity": round(sim, 3), "short_interval_seconds": [line["start"], line["end"]]})
        print(f"ASR {line['id']} {sim:.2f}: {r['text']}", flush=True)
    write_json(out / "asr.json", {"model": asr.MODEL, "voice_sha256": sha(out / "vo.wav"), "takes": records,
                                  "note": "Literal hypotheses of the film recogniser; the source recordings were checked with the film."})


def captions(lines, phrases):
    """The rendered captions and SRT use exactly the same runs, with optional author cuts."""
    runs = []
    for line in lines:
        words = line["words"]
        cuts = phrases.get(line["id"])
        # A timed token can hold several displayed words.
        stops = np.cumsum([len(w["w"].split()) for w in words])
        ends = set(np.cumsum([len(x.split()) for x in cuts])) if isinstance(cuts, list) else set()
        if cuts and (" ".join(cuts).split() != " ".join(w["w"] for w in words).split() or not ends <= set(stops)):
            raise ValueError(f"{line['id']}: phrases must preserve the timed words")
        chunk = []
        for i, w in enumerate(words):
            chunk.append(w)
            nxt = words[i + 1] if i + 1 < len(words) else None
            phrase = " ".join(x["w"] for x in chunk)
            if nxt:
                if cuts:
                    split = stops[i] in ends
                else:
                    split = (len(chunk) >= 5 or len(phrase) + len(nxt["w"]) + 1 > 32
                             or re.search(r"[.!?;:]$", w["w"]) or (len(chunk) >= 3 and w["w"].endswith(",")))
                    # Keep a short connector with the word that follows it.
                    if len(chunk) >= 3 and len(nxt["w"]) <= 2 and i + 2 < len(words):
                        split = split or len(chunk) == 4 or len(phrase) + len(nxt["w"]) + len(words[i+2]["w"]) + 2 > 32
                if not split:
                    continue
            start = chunk[0]["s"]
            end = min(nxt["s"] if nxt else line["end"], max(w["e"], start + 0.25))
            if round(start * 1000) >= round(end * 1000):
                raise ValueError(f"{line['id']}: empty caption interval for {phrase!r}, check timings")
            runs.append({"start": start, "end": end, "text": phrase})
            chunk = []
    return runs


def srt(tl):
    def stamp(t):
        ms = round(max(0, t) * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    return "\n\n".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}"
                       for i, c in enumerate(tl["captions"], 1)) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=list(SHORTS) or None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--skip-asr", action="store_true", help="omit final recognition in a draft only")
    mode.add_argument("--qa-only", action="store_true", help="check the existing short voice without rebuilding audio")
    args = parser.parse_args()
    if not SHORTS:
        sys.exit('film.json has no "shorts": name each short with its title and parts first')
    stories = [args.only] if args.only else SHORTS
    edits = {name: edit for story in stories for name, edit in editions(story).items()}
    build(edits, ROOT / "out", args.skip_asr, args.qa_only)


def build(edits, dest, skip_asr=False, qa_only=False):
    dest.mkdir(exist_ok=True)
    if not qa_only:
        stories = {edit["story"] for edit in edits.values()}
        inputs = source_inputs(stories)
    for name, edit in edits.items():
        out = ROOT / f"film/short_{name}"
        if qa_only:
            vo, sr = sf.read(out / "vo.wav", dtype="float32")
            asr_check(out, json.loads((out / "timeline.json").read_text(encoding="utf-8")), vo)
            continue
        out.mkdir(parents=True, exist_ok=True)
        tl, vo, proof = edit_voice(name, edit, *inputs)
        write_json(out / "timeline.json", tl)
        (dest / f"short_{name}.{CFG['language']}.srt").write_text(srt(tl), encoding="utf-8")
        sf.write(out / "vo.wav", vo, SR, subtype="PCM_24")
        bed, foreground, music_proof = make_music(edit, tl, vo, inputs[0])
        effects, ambience, cues = make_effects(tl, vo)
        metrics = finalize_mix(out, vo, bed, foreground, effects, ambience)
        proof["output"].update(metrics, voice_sha256=sha(out / "vo.wav"), timeline_sha256=sha(out / "timeline.json"))
        write_json(out / "provenance.json", proof)
        write_json(out / "music_manifest.json", music_proof)
        write_json(out / "sound_cues.json", cues)
        print(f"{name}: {tl['duration']:.3f}s, {metrics['integrated_lufs_estimate']:.2f} LUFS, "
              f"peak {metrics['sample_peak_dbfs']:.2f} dBFS, music {music_proof['form']}", flush=True)
        if not skip_asr:
            asr_check(out, tl, vo)


if __name__ == "__main__":
    main()
