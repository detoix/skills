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

    def test_auto_batches_retry_only_failed_lines_and_preserve_installed_takes(self):
        self.make_film("en", "One.")
        (self.root/"script.md").write_text("## 1. Pilot\n(calm)One.\n## 2. Next\n(calm)Two.\n(calm)Three.\n")
        config = json.loads((self.root/"film.json").read_text())
        config["voice_library"] = "voice-root"
        (self.root/"film.json").write_text(json.dumps(config))
        self.run_script("script.py")
        (self.tools/"asr.py").write_text("""
import hashlib
from pathlib import Path
import soundfile as sf
ROOT = Path(__file__).resolve().parents[1]
def language(): return "en"
def sha256(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def transcribe(paths, verbose=False):
    results = []
    for path in paths:
        n = round(sf.info(path).duration*100)
        text = {100: "One", 110: "Two", 120: "Three"}.get(n, "Wrong")
        results.append(dict(path=str(path), text=text, words=[dict(w=text, s=.1, e=.8)],
                            sha256=sha256(path), cached=True, transcribe_seconds=0))
    return results, {"model":"fixture"}
""")
        fake = self.root/"fake/scripts"
        fake.mkdir(parents=True)
        (fake/"narrate.py").write_text("""
import json, sys, hashlib
from pathlib import Path
import numpy as np
import soundfile as sf
if '--plan' in sys.argv:
    sys.exit(0)
assert '--seed' not in sys.argv
folder = Path(sys.argv[sys.argv.index('--out')+1])
lines = json.loads(Path(sys.argv[sys.argv.index('--lines')+1]).read_text())
takes = {}
for i, line in enumerate(lines, 1):
    key = line['id']
    n = 100 if line['say']=='One.' else 110 if line['say']=='Two.' and folder.name=='auto_002' else 130
    y = np.random.default_rng(i).normal(0,.1,n*160-3200)
    if line['say']=='Three.' and folder.name=='auto_001':
        y *= 0
    file = folder/f'output_{i:03d}.wav'
    sf.write(file, np.pad(y,1600), 16000)
    takes[key] = dict(file=str(file), sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
                      text=line['say'],direction=line['direction'])
(folder/'provenance.json').write_text(json.dumps(dict(takes=takes)))
""")
        def run(*args, expected=0):
            res = subprocess.run([sys.executable, "-B", self.tools/"auto_voice.py", *args], cwd=self.root,
                                 capture_output=True, text=True, env={**os.environ, "TTS_SKILL":str(fake.parent),
                                                                       "TTS_PYTHON":sys.executable})
            self.assertEqual(res.returncode, expected, res.stdout + res.stderr)
        run("--plan")
        self.assertFalse((self.audio/"auto_001").exists())
        run()
        load = lambda name: json.loads((self.audio/name).read_text())
        self.assertEqual(len(load("auto_001/lines.json")), 3)
        self.assertEqual([x["say"] for x in load("auto_002/lines.json")], ["Two."]*3+["Three."]*3)
        self.assertFalse((self.audio/"auto_003").exists())
        self.assertTrue(load("variants_check.json")["s2_01"]["clean"])
        self.assertEqual(load("variants_check.json")["s2_02"]["ranking"]["method"], "review")
        self.assertEqual([r["review"] for r in load("review.json")["lines"]], [False,False,True])
        self.assertTrue((self.audio/"review.wav").is_file())
        self.assertFalse((self.root/"film/timeline.json").exists())
        selected = (self.audio/"takes/selection.json").read_bytes()
        run()
        self.assertEqual((self.audio/"takes/selection.json").read_bytes(), selected)
        self.assertFalse((self.audio/"auto_003").exists())
        run("--redo","s2_01","--retries","0",expected=2)
        self.assertTrue(load("variants_check.json")["s2_01"]["preserved_previous"])
        self.assertEqual((self.audio/"takes/selection.json").read_bytes(), selected)
        self.assertEqual(len(load("auto_003/lines.json")), 3)
        (self.audio/"takes/output_002.wav").write_bytes(b"edited")
        run(expected=1)
        self.assertFalse((self.audio/"auto_004").exists())

    def test_initial_prosody_retry_and_shared_checks(self):
        self.make_film("en", "We go.")
        config = json.loads((self.root/"film.json").read_text())
        config["voice_library"] = "library"
        (self.root/"film.json").write_text(json.dumps(config))
        self.run_script("script.py")
        profiles = self.root/"library/profiles/direct"
        profiles.mkdir(parents=True)
        stats = {k: dict(n=20, median=v, mad=1 if k=="pitch_hz" else 100)
                 for k,v in dict(pitch_hz=120, pitch_range_st=0, energy_range_db=0,
                                 high_low_db=0, voiced_fraction=1, pause_fraction=0).items()}
        profile = dict(version=1,language="en",reference_sha256="voice",
                       moods={"calm": dict(metrics=stats,retry={"limit":2})})
        (profiles/"en.json").write_text(json.dumps(profile))
        (self.tools/"asr.py").write_text("""
import hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def language(): return "en"
def sha256(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def transcribe(paths, verbose=False):
    rows = []
    for path in paths:
        word = "Stay" if path.name=="output_002.wav" else "We"
        rows.append(dict(path=str(path),text=word+" go.",words=[dict(w=word,s=.1,e=.6,p=.8),dict(w="go.",s=.6,e=1.6,p=.9)],
                         sha256=sha256(path),cached=True,transcribe_seconds=0))
    return rows,{"model":"fixture"}
""")
        fake = self.root/"fake/scripts"
        fake.mkdir(parents=True)
        (fake/"narrate.py").write_text("""
import json, sys, hashlib
from pathlib import Path
import numpy as np
import soundfile as sf
if '--plan' in sys.argv: sys.exit(0)
folder = Path(sys.argv[sys.argv.index('--out')+1])
lines = json.loads(Path(sys.argv[sys.argv.index('--lines')+1]).read_text())
takes = {}
for i,line in enumerate(lines,1):
    hz = 190 if folder.name=='auto_001' else 118+i
    x = .2*np.sin(2*np.pi*hz*np.arange(32000)/16000)
    out = folder/f'output_{i:03d}.wav'
    sf.write(out,np.pad(x,(1600,0)),16000)
    takes[line['id']] = dict(text=line['say'],direction=line['direction'],
        sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
        generation=dict(mood='calm',reference_sha256='voice'))
(folder/'provenance.json').write_text(json.dumps(dict(takes=takes)))
""")
        subprocess.run([sys.executable,"-B",self.tools/"auto_voice.py"], cwd=self.root, check=True,
                       stdout=subprocess.PIPE, env={**os.environ,"TTS_SKILL":str(fake.parent),
                                                    "TTS_PYTHON":sys.executable})
        load = lambda name: json.loads((self.audio/name).read_text())
        first = load("auto_001/checks.json")["s1_01"]
        final = load("variants_check.json")["s1_01"]
        self.assertTrue(first["retry"])
        self.assertEqual(first["candidates"][0]["prosody"]["reasons"], ["atypical_delivery"])
        self.assertFalse(final["retry"])
        self.assertEqual(len(final["candidates"]),4)
        self.assertEqual(first["candidates"][0]["prosody"], final["candidates"][0]["prosody"])
        self.assertTrue(final["candidates"][2]["edits"])
        for candidate in final["candidates"]:
            self.assertIn("pitch_hz",candidate["metrics"])
            self.assertIn("p10",candidate["asr"])
            self.assertIn("distance",candidate["prosody"])
        self.run_script("check_takes.py")
        selected = next(c for c in final["candidates"] if c["variant"]==final["pick"])
        self.assertEqual(load("check.json")["lines"][0]["prosody"],selected["prosody"])
