"""The film's own music and effects, from synthetic recordings. No generator, network or model."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

SKILL = Path(__file__).resolve().parents[1]
SR = 48000


class SoundSources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "film"
        shutil.copytree(SKILL / "template", self.root)
        (self.root / "research").mkdir(exist_ok=True)

    def wav(self, name, x):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(path, x, SR)

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def film(self):
        return json.loads((self.root / "film.json").read_text())

    def run_tool(self, name, *args, code=0):
        r = subprocess.run([sys.executable, "-B", f"tools/{name}.py", *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_finds_the_bar_and_cuts_joining_phrases(self):
        bpm, meter, first = 100, 4, 0.5
        t = np.arange(40 * SR) / SR
        x = np.zeros_like(t)
        for beat in range(int(39 / 0.6)):
            at, down = first + beat * 0.6, beat % meter == 0
            age = t - at
            on = (age >= 0) & (age < 0.5)
            chord = 220 * 2 ** (((beat // meter) % 3) * 5 / 12)
            x[on] += np.exp(-9 * age[on]) * ((0.3 if down else 0.12) * np.sin(2 * np.pi * chord * age[on])
                                             + (0.4 if down else 0) * np.sin(2 * np.pi * 60 * age[on]))
        self.wav("audio/music/takes/calm_7/audio.wav", x)
        sys.path.insert(0, str(self.root / "tools"))
        self.addCleanup(sys.path.remove, str(self.root / "tools"))
        code = ("import sys, json; sys.path.insert(0, 'tools'); import score; "
                f"print(json.dumps([float(v) for v in score.bars(score.load('audio/music/takes/calm_7/audio.wav'), {bpm * 1.02}, {meter})]))")
        bar, start, lead = json.loads(subprocess.check_output([sys.executable, "-B", "-c", code], cwd=self.root, text=True))
        self.assertAlmostEqual(bar, 2.4, delta=0.01)
        self.assertAlmostEqual(start, first, delta=0.05)
        self.assertGreater(lead, 0.1)
        film = self.film()
        film["music"].update(modules={"other/petla": "audio/music/mine.wav", "old/petla": "audio/music/cuts/old_A.wav"},
                             variants_safe=["old"], phrase_order={"old": ["A"]})
        self.put("film.json", film)
        self.wav("audio/music/cuts/old_A.wav", x[:SR])
        self.put("audio/music/score.json", {"moods": {"calm": {"bpm": bpm}}, "cuts": {
            "calm": {"take": "calm_7", "start": 0.5, "bar": 2.4, "bars": 10, "intro": 0.1}, "close": {"take": "calm_7", "start": 24.5}}})
        self.run_tool("score", "cut")
        music = self.film()["music"]
        self.assertEqual(music["phrase_order"], {"calm": ["A", "B", "C"]})
        self.assertEqual(music["variants_safe"], ["calm"])
        self.assertEqual(music["once"], ["close"])
        self.assertEqual(set(music["modules"]), {"other/petla", "calm/petla", "calm/wariant", "calm/C", "calm/wejscie", "close/petla"})
        self.assertFalse((self.root / "audio/music/cuts/old_A.wav").exists())
        a, b, c = (sf.read(self.root / music["modules"][f"calm/{k}"])[0] for k in ("petla", "wariant", "C"))
        # A piece recorded from a plan is set to sound as loud as the model piece.
        self.wav("audio/music/takes/plan_1/audio.wav", x)
        self.put("audio/music/score.json", {"like": "calm", "moods": {"calm": {"bpm": bpm}, "plan": {"plan": "Slow harp.", "bpm": bpm, "key": "D minor"}},
                                            "cuts": {name: {"take": take, "start": 0.5, "bar": 2.4, "bars": 10} for name, take in (("calm", "calm_7"), ("harp", "plan_1"))}})
        self.run_tool("score", "cut")
        self.assertEqual(self.film()["music"]["mood_db"], {"harp": 0.0})
        code = ("import sys, json; sys.path.insert(0, 'tools'); import score; "
                "print(json.dumps(score.request({'style': 'soft'}, {'plan': 'Slow harp.', 'bpm': 70, 'key': 'D minor', 'seconds': 60}, 3)))")
        request = json.loads(subprocess.check_output([sys.executable, "-B", "-c", code], cwd=self.root, text=True))
        self.assertEqual((request["caption"], request["plan_caption"], request["bpm"], request["keyscale"]), ("Slow harp.", "Slow harp.", 70, "D minor"))
        overlap, phrase = round(0.015 * SR), round(9.6 * SR)
        self.assertEqual([len(a), len(b), len(c)], [phrase + overlap, phrase + overlap, phrase // 2 + overlap])
        np.testing.assert_array_equal(a[-overlap:], b[:overlap])

    def test_cuts_separate_events_and_keeps_credits_and_settings(self):
        rng, x = np.random.default_rng(4), np.zeros(6 * SR)
        for at, loud in ((1, 0.9), (2.5, 0.6), (4, 0.05), (5, 0.8)):
            n = round(0.4 * SR)
            x[round(at * SR):][:n] += loud * rng.normal(0, 0.3, n) * np.exp(-np.arange(n) / 2500)
        self.wav("audio/effects/sources/knocks.wav", x)
        film = self.film()
        film["sounds"] = {"knock": {"file": "x.wav", "pan": -0.4}, "mine": {"file": "audio/effects/mine.wav"},
                          "gone": {"file": ["audio/effects/cuts/gone_1.wav"]}}
        self.put("film.json", film)
        entry = {"use": "knocking", "file": "audio/effects/sources/knocks.wav", "page": "https://example.org/k", "cut": "hits", "count": 3}
        self.put("audio/effects/effects.json", {"knock": entry})
        self.assertIn("author and licence", self.run_tool("effects", "cut", code=1))
        entry.update(author="A. Smith", licence="CC BY")
        self.put("audio/effects/effects.json", {"knock": entry, "last": dict(entry, cut="hit", seconds=0.5, **{"from": 4.5})})
        self.run_tool("effects", "cut")
        sounds = self.film()["sounds"]
        self.assertEqual(sounds, {"knock": {"file": [f"audio/effects/cuts/knock_{i}.wav" for i in (1, 2, 3)], "pan": -0.4},
                                  "mine": {"file": "audio/effects/mine.wav"}, "last": {"file": "audio/effects/cuts/last_1.wav"}})
        for name in sounds["knock"]["file"]:
            y, _ = sf.read(self.root / name)
            self.assertTrue(0.1 < len(y) / SR < 0.85)
            self.assertLess(np.abs(y).max(), 10 ** (-3 / 20) + 1e-4)
        self.assertEqual(len(sf.read(self.root / sounds["last"]["file"])[0]), SR // 2)
        self.assertIn("| knocking | [knocks.wav](https://example.org/k) | A. Smith | CC BY |", (self.root / "research/effects.md").read_text())

    def test_fetches_only_licences_that_allow_editing_and_publication(self):
        page = ('<meta property="og:audio:title" content="Bell &amp; rope"><meta property="og:audio:artist" content="ann">'
                '<a href="http://creativecommons.org/{}/">x</a> https://cdn.freesound.org/previews/7/7001_55-hq.mp3')
        self.put("audio/effects/effects.json", {"bell": {"use": "bell", "cut": "run", "page": "https://freesound.org/people/ann/sounds/7001/"}})
        code = ("import sys, json; sys.path.insert(0, 'tools'); sys.argv = ['effects', 'fetch']; import effects; effects.time.sleep = lambda s: None; "
                "page = {!r}; effects.get = lambda url: page.encode() if 'people' in url else b'mp3'; effects.main()")
        run = lambda terms: subprocess.run([sys.executable, "-B", "-c", code.format(page.format(terms))], cwd=self.root, capture_output=True, text=True)
        refused = run("licenses/by-nc/4.0")
        self.assertIn("not CC0 or CC BY", refused.stderr)
        self.assertFalse(list((self.root / "audio/effects/sources").glob("*")))
        done = run("licenses/by/4.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        record = json.loads((self.root / "audio/effects/licences.json").read_text())["bell"]
        self.assertEqual((record["title"], record["author"], record["licence"]), ("Bell & rope", "ann", "CC BY"))
        self.assertEqual((self.root / record["file"]).read_bytes(), b"mp3")


if __name__ == "__main__":
    unittest.main()
