"""Exercise release verification with flat frames and a test signal, no browser or speech model."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "template/tools"


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("tools", "film", "audio", "out"):
            (self.root / folder).mkdir()
        for script in ("verify.py", "srt.py"):
            shutil.copyfile(TOOLS / script, self.root / "tools" / script)
        self.mp4 = self.root / "out/example_v1.mp4"
        self.srt = self.root / "out/example.pl.srt"
        self.write("film.json", dict(slug="example", language="pl"))
        self.lines = [
            dict(scene=1, id="s1_01", start=0, end=0.85, provisional=False,
                 text="Raz.", words=[dict(w="Raz.", s=0.1, e=0.8)]),
            dict(scene=2, id="s2_01", start=1.25, end=2, provisional=False,
                 text="Dwa.", words=[dict(w="Dwa.", s=1.25, e=2)])]
        self.timeline = dict(duration=2.0, fps=30, lines=self.lines)
        self.write("film/timeline.json", self.timeline)
        self.write("audio/narration.json", [{k: line[k] for k in ("scene", "id", "text")} for line in self.lines])
        self.command(sys.executable, "-B", "tools/srt.py")

    def command(self, *args):
        return subprocess.run(args, cwd=self.root, check=True, text=True, stdout=subprocess.PIPE).stdout

    def write(self, name, obj):
        (self.root / name).write_text(json.dumps(obj))

    def encode(self, size="1920x1080", rate=30, gain=2.3, duration=2, audio=2):
        self.command("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=r={rate}:s={size}:d={duration}",
                     "-f", "lavfi", "-i", f"sine=f=800:d={audio}:r=48000,volume={gain}",
                     "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2",
                     "-ac", "2", "-c:a", "aac", "-b:a", "256k", self.mp4)

    def verify(self, error=None):
        proc = subprocess.run([sys.executable, "-B", "tools/verify.py", self.mp4], cwd=self.root,
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, int(error is not None), proc.stderr)
        report = json.loads(self.mp4.with_suffix(".json").read_text())
        self.assertEqual(report["ok"], error is None)
        if error:
            self.assertIn(error, report["error"])
        return report

    def test_release_and_stale_report(self):
        self.encode()
        report = self.verify()
        self.assertEqual(report["sha256"], hashlib.sha256(self.mp4.read_bytes()).hexdigest())
        self.assertEqual((report["frames"], report["fps"], report["duration"]), (60, 30, 2))
        self.assertEqual((report["lines"], report["cues"]), (2, 2))
        self.assertAlmostEqual(report["integrated_lufs"], -14.2, delta=0.4)
        self.assertLess(report["true_peak_dbtp"], -1)
        source = self.srt.read_text()
        self.assertIn("--> 00:00:02,000", source)
        self.srt.write_text(source.replace("00:00:01,250", "00:00:01,350"))
        self.verify("SRT cue 2")
        self.srt.write_text(source.split("\n\n")[0])
        self.verify("SRT has 1")

    def test_incomplete_timeline(self):
        self.mp4.touch()
        self.lines[1]["provisional"] = True
        self.write("film/timeline.json", self.timeline)
        self.verify("provisional")
        self.lines.pop()
        self.write("film/timeline.json", self.timeline)
        self.command(sys.executable, "-B", "tools/srt.py")
        self.verify("Missing")

    def test_invalid_export(self):
        for kwargs, message in ((dict(rate=25), "30 fps"), (dict(size="320x180"), "1920"),
                                (dict(duration=1.5), "60 frames"), (dict(audio=1.5), "Audio and video"),
                                (dict(gain=0.2), "LUFS")):
            with self.subTest(kwargs=kwargs):
                self.encode(**kwargs)
                self.verify(message)

    def test_decode_catches_damage_with_intact_headers(self):
        for stream in ("v:0", "a:0"):
            with self.subTest(stream=stream):
                self.encode()
                packets = json.loads(self.command("ffprobe", "-v", "error", "-select_streams", stream,
                                                  "-show_entries", "packet=pos,size", "-of", "json", self.mp4))["packets"]
                with self.mp4.open("r+b") as f:
                    f.seek(int(packets[5]["pos"]))
                    f.write(b"\xff" * int(packets[5]["size"]))
                self.verify("ffmpeg failed")
