#!/usr/bin/env python3
"""Verify one complete release, including a full decode. Run tools/verify.py out/<slug>_vN.mp4."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import srt

ROOT = Path(__file__).resolve().parents[1]
FPS = 30


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*command):
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise ValueError(f"{command[0]} failed: {result.stderr[-1200:].strip()}")
    return result


def check_subtitles(tl, narration, subtitles, language=""):
    lines = tl["lines"]
    if not lines or tl.get("opening_only"):
        raise ValueError("Expected a complete film timeline")
    ids = [line["id"] for line in lines]
    if ids != [item["id"] for item in narration] or len(set(ids)) != len(ids):
        raise ValueError("Missing, repeated or reordered narration lines in film/timeline.json")
    previous = 0.0
    for line, item in zip(lines, narration):
        label = line["id"]
        if line["provisional"] or line["text"] != item["text"] or line["scene"] != item["scene"]:
            raise ValueError(f"{label}: provisional or stale narration in timeline")
        if not previous <= line["start"] < line["end"] <= tl["duration"]:
            raise ValueError(f"{label}: narration lies outside its time window")
        previous = line["end"]
        words = line["words"]
        text = " ".join(w["w"] for w in words)
        if not words or "".join(text.split()) != "".join(item["text"].split()):
            raise ValueError(f"{label}: missing or changed caption words")
        for w in words:
            if not w["w"] or not line["start"] <= w["s"] <= w["e"] <= line["end"]:
                raise ValueError(f"{label}: invalid caption timing for {w['w']!r}")
    expected = srt.captions(tl, language)
    actual = subtitles.read_text(encoding="utf-8-sig").strip().split("\n\n")
    if len(actual) != len(expected):
        raise ValueError(f"SRT has {len(actual)} cues, expected {len(expected)}")
    for i, (found, wanted) in enumerate(zip(actual, expected), 1):
        if found != wanted.rstrip():
            raise ValueError(f"SRT cue {i} differs from the timeline. Run tools/srt.py.")
    return len(actual)


def decode(path):
    # Passthrough preserves the decoded count. Loudnorm's input fields measure the AAC before filtering.
    result = run("ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", "-progress", "pipe:1",
                 "-i", path, "-map", "0:v:0", "-map", "0:a:0", "-fps_mode", "passthrough",
                 "-af", "loudnorm=print_format=json", "-f", "null", "-")
    progress = dict(row.split("=", 1) for row in result.stdout.splitlines() if "=" in row)
    meter = re.search(r'\{\s*"input_i"[^{}]+\}', result.stderr)
    if progress.get("progress") != "end" or not meter:
        raise ValueError("Missing full decode or loudness result")
    levels = json.loads(meter[0])
    return int(progress["frame"]), float(levels["input_i"]), float(levels["input_tp"])


def check_media(path, duration):
    streams = json.loads(run("ffprobe", "-v", "error", "-show_streams", "-of", "json", path).stdout)["streams"]
    videos = [s for s in streams if s["codec_type"] == "video"]
    audios = [s for s in streams if s["codec_type"] == "audio"]
    if len(videos) != 1 or len(audios) != 1:
        raise ValueError("Expected one video stream and one audio stream")
    video, audio = videos[0], audios[0]
    if video["codec_name"] != "h264" or audio["codec_name"] != "aac":
        raise ValueError("Expected H.264 and AAC")
    if (video["width"], video["height"]) != (1920, 1080):
        raise ValueError("Expected 1920×1080")
    if any(Fraction(video[rate]) != FPS for rate in ("avg_frame_rate", "r_frame_rate")):
        raise ValueError("Expected 30 fps")
    frames = math.floor(duration * FPS + 0.5)
    span, audio_span = float(video["duration"]), float(audio["duration"])
    if int(video["nb_frames"]) != frames or abs(span - frames / FPS) > 0.001:
        raise ValueError(f"Video length differs from timeline, expected {frames} frames")
    if abs(audio_span - span) > 1 / FPS or any(abs(float(s["start_time"])) > 1 / FPS for s in (audio, video)):
        raise ValueError("Audio and video times differ by more than one frame")
    decoded, lufs, peak = decode(path)
    if decoded != frames:
        raise ValueError(f"Decoded {decoded} frames, expected {frames}")
    if not -15 <= lufs <= -13 or not math.isfinite(peak) or peak >= -1:
        raise ValueError(f"Measured {lufs:.2f} LUFS, {peak:.2f} dBTP. Target −14 ±1 LUFS and below −1 dBTP.")
    return dict(frames=decoded, fps=FPS, duration=span, audio_duration=audio_span,
                width=video["width"], height=video["height"], integrated_lufs=lufs, true_peak_dbtp=peak)


def verify(path, cfg):
    timeline = ROOT / "film/timeline.json"
    narration = ROOT / "audio/narration.json"
    subtitles = ROOT / "out" / f"{cfg['slug']}.{cfg['language']}.srt"
    inputs = (timeline, narration, subtitles, path)
    before = [p.stat() for p in inputs]
    tl = json.loads(timeline.read_text(encoding="utf-8"))
    if tl["fps"] != FPS:
        raise ValueError("Expected a 30 fps timeline")
    cues = check_subtitles(tl, json.loads(narration.read_text(encoding="utf-8")), subtitles, cfg["language"])
    metrics = check_media(path, tl["duration"])
    report = dict(ok=True, sha256=digest(path), **metrics, cues=cues, lines=len(tl["lines"]),
                  timeline_sha256=digest(timeline), narration_sha256=digest(narration), srt_sha256=digest(subtitles))
    for initial, source in zip(before, inputs):
        current = source.stat()
        if (initial.st_ino, initial.st_mtime_ns, initial.st_size) != (current.st_ino, current.st_mtime_ns, current.st_size):
            raise ValueError(f"{source.name} changed during verification")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mp4", type=Path)
    path = parser.parse_args().mp4.resolve()
    cfg = json.loads((ROOT / "film.json").read_text(encoding="utf-8"))
    if path.parent != ROOT / "out" or not re.fullmatch(re.escape(cfg["slug"]) + r"_v[1-9]\d*\.mp4", path.name):
        parser.error("Use out/<slug>_vN.mp4 for the complete film")
    target = path.with_suffix(".json")
    try:
        report = verify(path, cfg)
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError) as error:
        report = dict(ok=False, error=str(error))
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, encoding="utf-8", delete=False) as tmp:
        json.dump(report, tmp, ensure_ascii=False, allow_nan=False, indent=2)
        tmp.write("\n")
    Path(tmp.name).replace(target)
    if not report["ok"]:
        print(f"{target.name}: {report['error']}", file=sys.stderr)
        return 1
    print(f"{target.name}: {report['frames']} frames, {report['cues']} cues, "
          f"{report['integrated_lufs']} LUFS, {report['true_peak_dbtp']} dBTP")
    return 0


if __name__ == "__main__":
    sys.exit(main())
