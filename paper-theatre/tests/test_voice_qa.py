"""Exercise the actual template copy and script interfaces. No TTS/ASR models required."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

SKILL = Path(__file__).resolve().parents[1]


class FilmQA(unittest.TestCase):
    def make_film(self, lang, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "film"
        subprocess.run(["bash", SKILL/"scripts/new_film.sh", self.root, "Test", "test", lang, "test"],
                       env={**os.environ, "TTS_SKILL": str(SKILL.parent/"tts")}, check=True, capture_output=True)
        (self.root/"script.md").write_text(f"## 1. Test\n(calm){text}\n")
        self.tools = self.root / "tools"
        self.audio = self.root / "audio"

    def run_script(self, name, *args):
        return subprocess.run([sys.executable, "-B", self.tools/name, *args], cwd=self.root, text=True,
                              stdout=subprocess.PIPE, check=True).stdout

    def test_only_polish_creates_spoken_spellings(self):
        for lang in ("pl-PL", "en", "de", "ru", "ja"):
            with self.subTest(lang=lang):
                text = "Dawno chór." if lang == "pl-PL" else "Dawn choir. Чай. こんにちは。"
                self.make_film(lang, text)
                before = (self.root/"film.json").read_bytes()
                self.run_script("spoken_rules.py")
                if lang != "pl-PL":
                    self.assertEqual(before, (self.root/"film.json").read_bytes())
                self.run_script("script.py")
                line = json.loads((self.audio/"narration.json").read_text())[0]
                self.assertEqual(line["text"], text)
                self.assertEqual(line["say"], "Davno хór." if lang == "pl-PL" else text)

    def test_prefer_complete_take_and_report_duplicate(self):
        self.make_film("en", "Two words.")
        self.run_script("script.py")
        (self.tools/"asr.py").write_text("""
import hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def language(): return "en"
def sha256(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def transcribe(paths, verbose=False):
    return [{"text": "Two words.", "words": [{"w": "Two"}, {"w": "words."}],
             "sha256": sha256(p), "cached": True, "transcribe_seconds": 0} for p in paths], {"model":"fixture"}
""")
        takes = self.audio/"batch"
        takes.mkdir()
        rng = np.random.default_rng(42)
        samples = rng.normal(0, .1, 12000)
        good = np.pad(rng.normal(0, .1, 12000), 1200)
        records, lines = {}, []
        for i, x in enumerate([samples, samples, .9*samples, good], 1):
            lid = f"s1_01__v{i}"
            lines.append({"id": lid})
            p = takes/f"output_{i:03d}.wav"
            sf.write(p, x, 16000)
            records[lid] = {"text": "Two words.", "direction": "calm", "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        (takes/"provenance.json").write_text(json.dumps({"takes": records}))
        (self.audio/"batch.json").write_text(json.dumps(lines))
        self.run_script("check_variants.py", "--batch", "audio/batch.json:audio/batch", "--install")
        r = json.loads((self.audio/"variants_check.json").read_text())["s1_01"]
        self.assertEqual(r["pick"], "s1_01__v4")
        self.assertIn("identical", r["candidates"][1]["qa"]["flags"])
        self.assertIn("near_duplicate", r["candidates"][2]["qa"]["flags"])
        self.run_script("check_takes.py")
        check = json.loads((self.audio/"check.json").read_text())
        self.assertEqual(check["waveform_flags"], 0)
        self.assertEqual(check["lines"][0]["heard"], "Two words.")
        self.run_script("check_takes.py", "--takes", "audio/batch", "--against", "audio/takes")
        self.assertEqual(json.loads((takes/"check.json").read_text())["waveform_flags"], 1)
