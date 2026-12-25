#!/usr/bin/env python3
"""Build portrait exports with the shared film renderer and check the encoded files.

python tools/vertical.py [--only STORY [--variant youtube|social]] [--resume] [--gpu off] [--workers N] [--encoder x264]
python tools/vertical.py [--only STORY [--variant youtube|social]] --verify-only
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import os
import delivery
import tempfile

import numpy as np
import soundfile as sf

from build_shorts import CFG, FPS, ROOT, SHORTS, SR, build, editions, sha, srt, write_json

OUT = ROOT / "out"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sample_frames(path):
    """Decode every frame, retaining small RGB samples for cadence and cover comparisons."""
    pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-i", path, "-an",
                                      "-vf", "scale=72:128:flags=area", "-pix_fmt", "rgb24",
                                      "-fps_mode", "passthrough", "-f", "rawvideo", "-"])
    return np.frombuffer(pixels, dtype=np.uint8).reshape(-1, 128, 72, 3)


def motion(frames):
    """Report holds. Flag repeated pairs in moving shots separately from intentional static shots."""
    # Compare one second at a time to keep full-resolution exports out of memory.
    delta = np.concatenate([np.mean(np.abs(np.diff(frames[i:i + FPS + 1].astype(np.int16), axis=0)),
                                    axis=(1, 2, 3)) for i in range(0, len(frames), FPS)])
    suspects = []
    for start in range(0, len(delta) - FPS + 1, FPS):
        half = delta[start:start + FPS].reshape(-1, 2)
        low, high = half.min(axis=1), half.max(axis=1)
        # A sustained alternating pattern suggests 15 distinct pictures per second in a 30 fps stream.
        repeated_pairs = (high > 0.02) & (low < high * 0.15)
        if max(np.sum(repeated_pairs & (half[:, i] == high)) for i in (0, 1)) >= 12:
            suspects.append(start // FPS)
    return {"changes": int(np.count_nonzero(delta)), "steps": len(delta), "suspect_15fps_seconds": suspects}


def inspect_video(video, tl, cover):
    info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                              "stream=codec_type,codec_name,width,height,avg_frame_rate,duration:"
                                              "frame=media_type,key_frame,best_effort_timestamp_time", "-of", "json", video]))
    streams = {s["codec_type"]: s for s in info["streams"]}
    v, a = streams["video"], streams["audio"]
    require((v["width"], v["height"], v["avg_frame_rate"]) == (1080, 1920, "30/1"), f"{video}: expected 1080×1920, 30 fps")
    require(v["codec_name"] == "h264" and a["codec_name"] == "aac", f"{video}: expected H.264 and AAC")
    n = tl["frames"]
    pts = [f for f in info["frames"] if f["media_type"] == "video"]
    require(len(pts) == n and all(abs(float(f["best_effort_timestamp_time"]) - i/FPS) < .001 for i, f in enumerate(pts)),
            f"{video}: unexpected frame count or timestamps")
    require(all(abs(float(s["duration"]) - n/FPS) < 1/FPS for s in (v, a)), f"{video}: audio/video duration mismatch")
    stats = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-xerror", "-i", video, "-vn",
                            "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                           stderr=subprocess.PIPE, text=True, check=True).stderr
    loudness = json.loads(stats[stats.rindex("{"):stats.rindex("}")+1])
    lufs, peak = float(loudness["input_i"]), float(loudness["input_tp"])
    require(np.isfinite(lufs) and np.isfinite(peak) and peak < 0, f"{video}: silent or clipped audio")
    if abs(lufs + 14) > 1 or peak > -1:
        print(f"Review loudness in {video.name}: {lufs} LUFS, {peak} dBTP", flush=True)
    frames = sample_frames(video)
    require(len(frames) == n, f"{video}: full decode failed")
    movement = motion(frames[:round(tl["outro_start"] * FPS)])
    require(movement["changes"] and not movement["suspect_15fps_seconds"], f"{video}: review movement: {movement}")
    report = {"duration": n / FPS, "frames": n, "fps": FPS, "motion": movement, "lufs": lufs, "true_peak_dbtp": peak}
    if cover:
        plan = tl["cover"]
        key = n - 14
        offset = round(key * 1000 / FPS)
        require((plan["transition"], plan["hold"], plan["keyframe"], plan["thumbnailOffset"]) == (n-32, n-25, key, offset)
                and pts[key]["key_frame"] == 1, f"{video}: incorrect cover timing or missing keyframe at {key}")
        reference, = sample_frames(cover)
        errors = np.abs(frames[-25:].astype(np.int16) - reference).mean(axis=(1, 2, 3))
        drift = np.abs(frames[-25:].astype(np.int16) - frames[key]).mean(axis=(1, 2, 3))
        transition = np.abs(np.diff(frames[-32:-24].astype(np.int16), axis=0)).mean(axis=(1, 2, 3))
        require(transition.min() > 0.05, f"{video}: missing motion in the seven-frame cover transition")
        require(errors.max() < 5 and drift.max() < 1.5, f"{video}: final 25 frames do not hold the supplied cover")
        report.update(thumbnailOffset=offset, keyframe=key, hold_frames=25, transition_frames=7,
                      cover_max_error=round(float(errors.max()), 3), hold_max_drift=round(float(drift.max()), 3))
    return report, frames[:int(tl["close_start"] * FPS)]


def export_cover(src, dst):
    probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                               "stream=width,height,codec_name", "-of", "json", src]))
    stream, = probe["streams"]
    require((stream["width"], stream["height"]) == (1080, 1920), f"{src}: compose a final 1080×1920 cover")
    if stream["codec_name"] == "mjpeg":
        shutil.copyfile(src, dst)
    else:
        subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-frames:v", "1", "-q:v", "2", dst], check=True)


def soundtrack(name, edit, dest, shared):
    def generate():
        build({name: edit}, dest)
    if shared is None:
        generate()
        return
    settings, sources = shared
    files = sources.copy()
    # Only the selected ending contributes. Check the actual takes and the
    # matching provenance records, even when a sibling take is regenerated.
    records = {}
    takes = [e for e in [edit.get("open"), *edit["parts"], edit["close"]] if isinstance(e, dict) and "take" in e]
    if takes:
        provenance = read(ROOT / "audio/shorts/provenance.json")["takes"]
        for entry in takes:
            path = entry["take"]
            files[path] = sha(ROOT / path)
        records = {k: v for k, v in provenance.items() if v.get("sha256") in files.values()}
    if any(isinstance(p, list) for p in edit["parts"]):
        for path in ("audio/manifest.json", "audio/narration.json", "audio/provenance.json",
                     "film/timeline.json", "film/audio/vo.wav"):
            files[path] = sha(ROOT / path)
        if CFG.get("shorts_source"):
            files[CFG["shorts_source"]] = sha(ROOT / CFG["shorts_source"])
    base = ROOT / f"film/short_{name}"
    outputs = [base / f for f in ("timeline.json", "vo.wav", "mix.wav", "music_bed.wav",
               "music_foreground.wav", "effects.wav", "ambience.wav", "provenance.json",
               "music_manifest.json", "sound_cues.json", "asr.json")]
    count = len(edit["parts"]) + ("take" in edit["close"]) + bool(edit.get("open"))
    outputs.extend(base / "lines" / f"{i:03}.wav" for i in range(count))
    outputs.append(dest / f"short_{name}.{CFG['language']}.srt")
    spec = {k: v for k, v in edit.items() if k != "endings"}
    delivery.audio_stage("short-" + name, [settings, spec, records], files, outputs, generate,
                         base / "music_manifest.json")


def process(story, dest, render_args, verify, selected=None, shared=None):
    edits = editions(story)
    if selected:
        edits = {k: e for k, e in edits.items() if e["variant"] == selected}
        require(edits, f"{story}: missing {selected} ending")
    # Partial reports may never stand in for a checked pair.
    suffix = "." + selected if selected else ""
    meta = dest / f"short_{story}{suffix}.json"
    if verify and selected and not meta.exists():
        meta = dest / f"short_{story}.json"
    prior = read(meta) if verify else {}
    spec_hash = hashlib.sha256(json.dumps(SHORTS[story], sort_keys=True).encode()).hexdigest()
    if verify:
        require(prior["story_sha256"] == spec_hash, f"{story}: definition changed, rebuild this story")
    result = {"story": story, "title": SHORTS[story]["title"], "story_sha256": spec_hash}
    common = None
    for name, edit in edits.items():
        if not verify:
            soundtrack(name, edit, dest, shared)
        variant = edit["variant"]
        base = ROOT / f"film/short_{name}"
        tl = read(base / "timeline.json")
        vo = base / "vo.wav"
        voice_hash = sha(vo)
        asr = read(base / "asr.json")
        proof = read(base / "provenance.json")["output"]
        require(voice_hash == proof["voice_sha256"] == asr["voice_sha256"] and
                len(asr["takes"]) == len(tl["lines"]) and proof["timeline_sha256"] == sha(base / "timeline.json")
                and proof["mix_sha256"] == sha(base / "mix.wav"), f"{name}: outdated audio, timeline or recognition")
        video = dest / f"short_{name}.mp4"
        sub = dest / f"short_{name}.{CFG['language']}.srt"
        require(sub.read_text(encoding="utf-8") == srt(tl), f"{name}: SRT differs from burned-in caption runs")
        cover = None
        if variant == "social":
            cover = dest / f"short_{story}_thumb.jpg"
            source = ROOT / "film" / edit["cover"]
            if not verify:
                export_cover(source, cover)
            result.update(cover="out/" + cover.name, cover_sha256=sha(cover), cover_source_sha256=sha(source))
            if verify:
                require(prior["cover_sha256"] == result["cover_sha256"] and
                        prior["cover_source_sha256"] == result["cover_source_sha256"], f"{name}: changed cover")
        if verify:
            require(prior[variant]["sha256"] == sha(video) and prior[variant]["srt_sha256"] == sha(sub)
                    and prior[variant]["mix_sha256"] == proof["mix_sha256"]
                    and prior[variant]["timeline_sha256"] == proof["timeline_sha256"], f"{name}: changed export, mix or timeline")
        else:
            mix = f"film/short_{name}/mix.wav"
            delivery.movie("short-" + name, video, ROOT / mix,
                           ["--page", f"short.html?name={name}", "--audio", mix, *render_args])
        checks, picture = inspect_video(video, tl, cover)
        voice, _ = sf.read(vo, frames=round(tl["close_start"] * SR), dtype="int32")
        if common is not None:
            v, p = common
            require(np.array_equal(voice, v) and p.shape == picture.shape, f"{story}: body or timing differs between exports")
            delta = np.abs(p.astype(np.int16) - picture).mean(axis=(1, 2, 3))
            require(delta.max() < 5, f"{story}: shared picture differs near {int(delta.argmax())/FPS:.2f} s")
        common = voice, picture
        result[variant] = dict(checks, video="out/" + video.name, srt="out/" + sub.name,
                               sha256=sha(video), srt_sha256=sha(sub), mix_sha256=proof["mix_sha256"],
                               timeline_sha256=proof["timeline_sha256"], recognition=f"film/short_{name}/asr.json")
        print(name, checks, flush=True)
    if not verify:
        write_json(meta, result)
        for file in dest.iterdir():
            if file != meta:
                file.replace(OUT / file.name)
        meta.replace(OUT / meta.name)
    print("Verified", OUT / meta.name, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=list(SHORTS))
    parser.add_argument("--variant", choices=("youtube", "social"))
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--resume", action="store_true", help="reuse the renderer’s verified chunks")
    parser.add_argument("--gpu", choices=["off", "on"])
    parser.add_argument("--workers", type=int)
    parser.add_argument("--encoder", choices=["webcodecs", "x264", "vaapi"])
    args = parser.parse_args()
    if args.variant and not args.only:
        parser.error("--variant requires --only STORY")
    if not SHORTS:
        parser.error('Add stories to "shorts" in film.json first')
    if args.workers is not None and args.workers < 1:
        parser.error("--workers must be positive")
    render_args = ["--resume"] if args.resume else []
    for key in ("gpu", "workers", "encoder"):
        if (value := getattr(args, key)) is not None:
            render_args.extend(["--" + key, str(value)])
    shared = delivery.shared_audio(CFG) if "PAPER_RELEASE_PROJECT" in os.environ else None
    for story in ([args.only] if args.only else SHORTS):
        if args.verify_only:
            process(story, OUT, [], True, args.variant)
        else:
            OUT.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=OUT) as dest:
                process(story, Path(dest), render_args, False, args.variant, shared)


if __name__ == "__main__":
    main()
