"""Short-edit regressions on temporary projects, no speech synthesis or model required."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

SKILL = Path(__file__).resolve().parents[1]


class Editions(unittest.TestCase):
    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value))

    def read(self, name):
        return json.loads((self.root / name).read_text())

    def run_tool(self, *args, check=True):
        return subprocess.run([sys.executable, "-B", *args], cwd=self.root, text=True, check=check, capture_output=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        shutil.copytree(SKILL / "template", self.root)
        for module in ("pronunciation.py", "pronunciation_pl.py"):  # new_film.sh brings these from the tts skill
            shutil.copy(SKILL.parent / "tts/scripts" / module, self.root / "tools")
        for folder in ("audio/shorts", "film/audio"):
            (self.root / folder).mkdir(exist_ok=True, parents=True)
        self.cfg = self.read("film.json")
        self.cfg.update(language="de", shorts={"clock": {
            "title": "Frage", "parts": [["line", "B", "C"]], "mood": None,
            "phrases": {"line": ["B", "C"]}, "cover": "cover.jpg",
            "open": {"take": "audio/shorts/intro.wav", "text": "Warum?"},
            "endings": {"youtube": {"text": "Mehr im Film.", "take": "audio/shorts/yt.wav",
                                    "banner": "Zum Film", "banner_word": "Film"},
                        "social": {"text": "Und du?", "take": "audio/shorts/social.wav"}}}})
        self.write("film.json", self.cfg)
        (self.root / "film/cover.jpg").touch()
        rng = np.random.default_rng(42)

        def record(path, text):
            path = self.root / path
            sf.write(path, rng.normal(0, .05, 48000), 48000)
            return {"text": text, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

        line = record("film/audio/vo.wav", "A B C D")
        self.write("audio/narration.json", [{"id": "line", "say": line["text"]}])
        self.write("audio/provenance.json", {"takes": {"line": line}})
        self.write("audio/manifest.json", {"takes": [dict(line, id="line", take="film/audio/vo.wav",
                                                         trim_seconds=[0, 1], duration_trimmed=1)]})
        self.write("film/timeline.json", {"lines": [{"id": "line", "start": 0, "end": 1, "scene": 2,
                   "words": [{"w": w, "s": i/4, "e": i/4+.14} for i, w in enumerate("ABCD")]}]})
        edit = self.cfg["shorts"]["clock"]
        extras = {"intro": edit["open"], **edit["endings"]}
        self.write("audio/shorts/provenance.json", {"takes": {k: record(x["take"], x["text"]) for k, x in extras.items()}})
        (self.root / "tools/asr.py").write_text("""
MODEL = {"fixture": True}
def transcribe(paths, verbose=False):
    return [{"text": "", "words": []} for p in paths], {}
""")

    def test_audio_timeline_asr_and_srt(self):
        self.run_tool("tools/build_shorts.py", "--only", "clock")
        yt = self.read("film/short_clock/timeline.json")
        social = self.read("film/short_clock_social/timeline.json")
        self.assertEqual(yt["lines"][:-1], social["lines"][:-1])
        self.assertEqual(yt["lines"][1]["text"], "B C")
        self.assertEqual(yt["banner_start"], yt["lines"][-1]["words"][-1]["s"])
        self.assertNotIn("banner", social)
        self.assertNotIn("cover", yt)
        self.assertEqual([x["text"] for x in social["captions"]], ["Warum?", "B", "C", "Und du?"])
        n = social["frames"]
        self.assertEqual(social["cover"], {"path": "cover.jpg", "transition": n-32, "hold": n-25,
                                          "keyframe": n-14, "thumbnailOffset": round((n-14) * 1000 / 30)})
        self.assertGreaterEqual((n-32)/30, social["lines"][-1]["end"])
        for tl in (yt, social):
            name = "short_" + tl["short"]
            self.assertEqual(sf.info(self.root / "film" / name / "mix.wav").frames, tl["frames"] * 1600)
            self.assertEqual(len(self.read(f"film/{name}/asr.json")["takes"]), 3)
            sub = (self.root / f"out/{name}.de.srt").read_text()
            self.assertIn(tl["lines"][-1]["text"], sub)
            self.assertIn("\nB\n\n", sub)

    def test_social_can_close_on_the_last_part(self):
        self.cfg["shorts"]["clock"]["endings"]["social"] = {}
        self.write("film.json", self.cfg)
        self.run_tool("tools/build_shorts.py")
        yt = self.read("film/short_clock/timeline.json")
        social = self.read("film/short_clock_social/timeline.json")
        self.assertEqual(social["lines"], yt["lines"][:-1])
        self.assertEqual(social["close_start"], yt["close_start"])
        self.assertAlmostEqual(yt["close_start"], yt["lines"][-1]["start"], places=4)
        self.assertGreater(social["cover"]["transition"]/30, social["lines"][-1]["end"])
        self.assertEqual(len(self.read("film/short_clock_social/asr.json")["takes"]), 2)
        shared = round(yt["close_start"] * 48000)
        self.assertAlmostEqual(shared / 48000, yt["close_start"], places=12)
        a, b = (sf.read(self.root/f"film/short_{n}/vo.wav", frames=shared)[0] for n in ("clock", "clock_social"))
        np.testing.assert_array_equal(a, b)

    def test_caption_cuts_around_a_token_of_two_words(self):
        edit = self.cfg["shorts"]["clock"]
        edit["open"].update(text="Mit wem denn?", say="Mitwem denn?", spans=[["Mit wem", 1], ["denn?", 1]])
        edit["phrases"]["clock_open"] = ["Mit wem", "denn?"]
        takes = self.read("audio/shorts/provenance.json")
        takes["takes"]["intro"]["text"] = "Mitwem denn?"
        self.write("audio/shorts/provenance.json", takes)
        self.write("film.json", self.cfg)
        self.run_tool("tools/build_shorts.py")
        captions = self.read("film/short_clock/timeline.json")["captions"]
        self.assertEqual([c["text"] for c in captions[:2]], ["Mit wem", "denn?"])
        edit["phrases"]["clock_open"] = ["Mit", "wem denn?"]
        self.write("film.json", self.cfg)
        result = self.run_tool("tools/build_shorts.py", check=False)
        self.assertIn("preserve the timed words", result.stderr)

    def test_independent_narration_without_a_long_film(self):
        edit = self.cfg["shorts"]["clock"]
        edit["parts"] = [edit.pop("open")]
        edit["title_seconds"] = 0.3
        self.write("film.json", self.cfg)
        (self.root / "film/timeline.json").unlink()
        (self.root / "film/audio/vo.wav").unlink()
        self.run_tool("tools/build_shorts.py")
        yt = self.read("film/short_clock/timeline.json")
        social = self.read("film/short_clock_social/timeline.json")
        self.assertEqual(yt["lines"][0], social["lines"][0])
        self.assertEqual(yt["lines"][0]["id"], "clock_body_1")
        self.assertEqual(yt["title_end"], 0.3)
        self.assertEqual(self.read("film/short_clock/provenance.json")["source"], {})

    def test_mixed_narration(self):
        edit = self.cfg["shorts"]["clock"]
        edit["parts"].insert(1, edit.pop("open"))
        self.write("film.json", self.cfg)
        self.run_tool("tools/build_shorts.py")
        yt = self.read("film/short_clock/timeline.json")
        self.assertEqual([x["text"] for x in yt["lines"][:2]], ["B C","Warum?"])
        self.assertEqual(yt["lines"][1]["id"],"clock_body_2")

    def test_bad_ending_and_changed_provenance(self):
        edit = self.cfg["shorts"]["clock"]
        edit["endings"]["social"]["take"] = edit["endings"]["youtube"]["take"]
        self.write("film.json", self.cfg)
        result = self.run_tool("tools/build_shorts.py", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("distinct narrated endings", result.stderr)
        del edit["endings"]["social"]
        self.write("film.json", self.cfg)
        (self.root / "audio/shorts/yt.wav").write_bytes(b"changed")
        result = self.run_tool("tools/build_shorts.py", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no recording of these words", result.stderr)

    def test_individual_pauses(self):
        edit = self.cfg["shorts"]["clock"]
        edit["gaps"] = {"open": 0.9, "1": 0.4}
        self.write("film.json", self.cfg)
        self.run_tool("tools/build_shorts.py")
        a,b,c = self.read("film/short_clock/timeline.json")["lines"]
        self.assertAlmostEqual(b["start"]-a["end"], 0.9, places=3)
        self.assertAlmostEqual(c["start"]-b["end"], 0.4, places=3)
        edit["gaps"]["1"] = -0.02
        self.write("film.json", self.cfg)
        self.assertNotEqual(self.run_tool("tools/build_shorts.py", check=False).returncode, 0)

    def test_cadence(self):
        self.run_tool("-c", """
import sys, numpy as np
sys.path.insert(0, "tools")
from vertical import motion
ramp = np.arange(60, dtype=np.uint8)[:,None,None,None].repeat(3, axis=-1)
assert motion(ramp)["suspect_15fps_seconds"] == []
assert motion(ramp*0)["suspect_15fps_seconds"] == []
assert motion(ramp.repeat(2, axis=0))["suspect_15fps_seconds"] == [0, 1, 2]
""")

    @unittest.skipUnless(os.environ.get("PAPER_RENDER_TESTS"), "set PAPER_RENDER_TESTS=1 for Chromium and ffmpeg")
    def test_encoded_pair(self):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1080x1920",
                        "-frames:v", "1", "-q:v", "2", "-y", "film/cover.jpg"], cwd=self.root, check=True)
        self.run_tool("tools/vertical.py", "--gpu", "off", "--workers", "2", "--encoder", "x264")
        yt = self.root/"out/short_clock.mp4"
        stamp = yt.stat().st_mtime_ns
        self.run_tool("tools/vertical.py","--only","clock","--variant","social","--gpu","off","--workers","2","--encoder","x264")
        self.assertEqual(stamp, yt.stat().st_mtime_ns)
        self.assertNotIn("youtube", self.read("out/short_clock.social.json"))
        self.run_tool("tools/vertical.py","--only","clock","--variant","social","--verify-only")
        out = self.read("out/short_clock.json")
        self.assertEqual(out["social"]["keyframe"], out["social"]["frames"] - 14)
        self.assertNotIn("thumbnailOffset", out["youtube"])
        self.run_tool("tools/vertical.py", "--verify-only")
        self.cfg["shorts"]["clock"]["endings"]["social"] = {}
        self.write("film.json", self.cfg)
        self.run_tool("tools/vertical.py", "--resume", "--gpu", "off", "--workers", "2", "--encoder", "x264")
        self.assertLess(self.read("out/short_clock.json")["social"]["duration"], out["social"]["duration"])
        (self.root / out["social"]["srt"]).write_text("stale")
        result = self.run_tool("tools/vertical.py", "--verify-only", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SRT differs", result.stderr)


if __name__ == "__main__":
    unittest.main()
