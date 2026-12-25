"""Signal fixtures only. No generator, recognition model or external library required."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

TEMPLATE = Path(__file__).resolve().parents[1] / "template"
sys.path.insert(0, str(TEMPLATE / "tools"))
import build_audio as audio
import music

SR = audio.SR


class AudioMix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        (self.root / "audio").mkdir(parents=True)
        self.enterContext(patch.object(music, "ROOT", self.root))
        self.config = json.loads((TEMPLATE / "film.json").read_text())
        self.enterContext(patch.object(audio, "CFG", self.config))
        self.score = self.config["music"]
        self.score.update(package="../library", plan={"1": "calm"}, transitions=[], outro=False,
                          modules={"calm/petla": "audio/loop.wav", "motyw/sygnal": "audio/mark.wav"})
        self.wav("audio/loop.wav", np.full((SR, 2), 0.1))
        self.wav("audio/mark.wav", np.full((SR, 2), 0.2))

    def wav(self, name, samples, rate=SR):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(path, samples, rate, subtype="FLOAT")
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_pilot_opening_and_deliberate_silence(self):
        tl = {"duration": 4.0, "opening_only": True, "lines": [
            {"scene": 1, "id": "s1_01", "start": 0.1, "end": 0.8},
            {"scene": 1, "id": "s1_02", "start": 1.0, "end": 1.3},
            {"scene": 1, "id": "s1_03", "start": 1.5, "end": 2.0}]}
        self.score.update(outro=True, plan={"1": "calm", "s1_02": None, "s1_03": "calm"})
        pack = music.Pack(self.score, "A")
        bed, fg, events = music.compose(tl, self.score, pack)
        self.assertEqual(events[0]["t"], 0)
        self.assertTrue(bed[500:1000].any())
        self.assertFalse(bed[SR:3*SR//2].any())
        self.assertTrue(bed[3*SR//2:2*SR].any())
        self.assertFalse(bed[2*SR:].any())
        self.assertEqual(np.flatnonzero(fg[:, 0])[0], round(2.2 * SR))
        self.assertFalse(fg[round(3.2 * SR):].any())
        self.assertEqual(set(pack.used), {"project:audio/loop.wav", "project:audio/mark.wav"})
        self.assertFalse((self.root.parent / "library").exists())
        self.score["opening_signal"] = False
        _, fg, _ = music.compose(tl, self.score, pack)
        self.assertFalse(fg.any())

    def test_borrowed_signal_stops_at_next_line_and_variants_follow_order(self):
        self.score.update(opening_signal_palette="B", plan={"1": "calm", "2": "calm"})
        pack = music.Pack(self.score, "A")
        self.wav(pack.path("motyw", "sygnal", "B"), np.full((2*SR, 2), 0.4))
        tl = {"duration": 4.0, "lines": [{"scene": 1, "start": 0.1, "end": 1.0},
                                         {"scene": 2, "start": 2.0, "end": 3.0}]}
        bed, fg, _ = music.compose(tl, self.score, pack)
        self.assertFalse(bed[SR:2*SR].any())
        self.assertTrue(fg[SR:2*SR].any())
        self.assertFalse(fg[2*SR:].any())
        self.assertNotIn("project:audio/mark.wav", pack.used)
        self.score["modules"]["calm/C"] = "audio/mark.wav"
        _, form = music.arrange(pack, "calm", 2, True, 0, entry=False, order=["C", "A"])
        self.assertEqual(form["form"], ["fraza C", "fraza A"])
        self.assertEqual(music.arrange(pack, "calm", 1, False, 0)[1]["form"], ["fraza"])

    def test_full_film_with_transition_and_outro(self):
        self.score.update(outro=True, transitions=[7], plan={"1": "calm", "2": None, "3": "calm"})
        self.score["modules"].update({"motyw/tytul": "audio/loop.wav", "motyw/ekran": "audio/loop.wav",
                                      "przejscia/7": "audio/mark.wav"})
        tl = {"duration": 8, "lines": [{"scene": scene, "start": start, "end": start + 0.75}
                                       for scene, start in enumerate([0.25, 2.75, 5.25], 1)]}
        bed, fg, events = music.compose(tl, self.score, music.Pack(self.score, "A"))
        cues = [e for e in events if e["bus"] == "fg"]
        self.assertEqual([e["t"] for e in cues], [1.2, 3.7, 6.25])
        self.assertEqual(cues[1]["cue"], "przejscie_7")
        self.assertFalse(bed[SR:4*SR].any())
        self.assertGreater(fg[7*SR, 0], 0)
        self.assertAlmostEqual(fg[-1, 0], 0)

    def test_music_plays_on_between_scenes_and_steps_back_for_a_cue(self):
        self.wav("audio/loop.wav", np.full((2*SR, 2), 0.1))
        self.score.update(opening_signal=False, plan={"1": "calm", "2": "calm", "3": None, "s3_02": "calm"})
        self.score["modules"]["przejscia/7"] = "audio/mark.wav"
        tl = {"duration": 14, "lines": [dict(scene=int(k[1]), id=k, start=a, end=b) for k, a, b in
              (("s1_01", 0.2, 1), ("s2_01", 5, 6), ("s3_01", 10, 11), ("s3_02", 11.5, 13))]}

        def silent(a, b):
            bed, _, _ = music.compose(tl, self.score, music.Pack(self.score, "A"))
            blocks = np.abs(bed[round(a*SR):round(b*SR)]).max(axis=1).reshape(-1, SR//20).max(axis=1)
            return np.flatnonzero(blocks < 1e-4).tolist()

        self.assertEqual(silent(0, 8.9), [])
        self.assertEqual(len(silent(9.05, 11.5)), 49)
        self.assertEqual(silent(11.5, 13), [])
        self.assertTrue((music.break_bed_gain(tl, self.score, 13*SR) == 1).all())
        self.score["transitions"] = [7]
        self.assertEqual(silent(0, 6), [])
        self.assertEqual(len(silent(7.4, 9)), 32)
        self.assertLess(music.break_bed_gain(tl, self.score, 13*SR)[8*SR], 0.3)

    def test_own_mood_without_a_pickup_bar(self):
        self.score.update(opening_signal=False, variants_safe=["calm"], plan={"1": "calm", "2": "calm"})
        self.score["modules"]["calm/wariant"] = "audio/mark.wav"
        tl = {"duration": 9, "lines": [dict(scene=1, start=0.1, end=1.0), dict(scene=2, start=4.0, end=8.0)]}
        _, _, events = music.compose(tl, self.score, music.Pack(self.score, "A"))
        self.assertNotIn("wejście", events[1]["form"])
        self.wav("audio/pickup.wav", np.full((SR//4, 2), 0.1))
        self.score["modules"]["calm/wejscie"] = "audio/pickup.wav"
        _, _, events = music.compose(tl, self.score, music.Pack(self.score, "A"))
        self.assertEqual(events[1]["form"][0], "wejście")

    def test_bed_follows_the_correction_of_its_piece_and_the_end_level(self):
        tl = {"duration": 12, "lines": [dict(scene=1, start=0.5, end=3.0), dict(scene=2, start=5.0, end=8.0)]}
        vo = np.zeros(12 * SR, "float32")
        for line in tl["lines"]:
            a, b = int(line["start"] * SR), int(line["end"] * SR)
            vo[a:b] = 0.1 * np.sin(2 * np.pi * 200 * np.arange(b - a) / SR)
        bed = np.full((12 * SR, 2), 0.05, "float32")
        events = [dict(bus="bed", mood="calm", t=0, until=4), dict(bus="bed", mood="low", t=4, until=12)]
        offsets = music.mood_offsets(tl, {"mood_db": {"low": 4.0}}, events)
        self.assertEqual(offsets, [0.0, 4.0])
        out = music.level_bed(bed, vo, tl, 20, 2.5, -6, offsets)
        level = lambda t: 20 * np.log10(out[int(t * SR), 0])
        self.assertAlmostEqual(level(6.5) - level(1.7), 4.0, delta=0.1)
        self.assertAlmostEqual(level(11) - level(6.5), -6.0, delta=0.1)

    def test_pauses_between_scenes(self):
        self.enterContext(patch.object(audio, "ROOT", self.root))
        (self.root / "audio/narration.json").write_text(json.dumps([
            {"id": f"s{n}_01", "scene": n, "text": "Test", "say": "Test", "direction": "calm", "spans": [["Test", 1]]}
            for n in range(1, 5)]))

        with patch.object(audio, "GAPS", {"s4_01": 1.1}):
            tl, _ = audio.build_voice([1, 2, 3, 4], self.root / "audio/takes", preview=True)
        edges = [line["start"] for line in tl["lines"][1:]] + [tl["duration"]]
        self.assertEqual([round(b - line["end"], 2) for line, b in zip(tl["lines"], edges)], [5.25, 4.8, 1.1, 14.0])

    def test_inside_line_silence_and_one_shot(self):
        tl = {"duration": 3.0, "lines":[dict(scene=1,id="s1_01",start=0.1,end=2.2)]}
        self.score.update(plan={"1":"calm", "s1_01+1.5":"calm", "s1_01+0.6":None},
                          once=["calm"], cut_fades={"s1_01+0.6":0.1})
        bed, _, _ = music.compose(tl,self.score,music.Pack(self.score,"A"))
        self.assertGreater(bed[SR//2, 0],0)
        self.assertFalse(bed[round(.7*SR):round(1.6*SR)].any())
        self.assertTrue(bed[2*SR:round(2.4*SR)].any())
        self.assertFalse(bed[round(2.6*SR):].any())

    def test_per_cue_speech_margin_and_repeat(self):
        vo = np.r_[np.ones(SR)*0.1, np.zeros(SR)]
        gains = {"effects":np.ones(2*SR)}
        records = [dict(name="latch",bus="effects") for _ in range(3)]
        clips = [(0,np.ones((SR,2))*a) for a in (0.01,0.1,0.01)]
        clips[-1] = (SR,clips[-1][1])
        audio.review_effects(records,clips,vo,gains)
        self.assertEqual(records[0]["voice_over_cue_min_db"], 20.0)
        self.assertEqual(records[1]["voice_over_cue_min_db"], 0.0)
        self.assertNotIn("review_at",records[2])
        self.assertEqual(records[2]["occurrence"],3)

    def test_cues_trim_resample_pan_and_gain(self):
        digest = self.wav("audio/a.wav", np.r_[np.zeros(SR//4), np.ones(SR//4)], SR//2)
        self.wav("audio/b.wav", np.tile([0.3, 0.6], (SR//4, 1)))
        self.config["sounds"] = {
            "a": {"file": "audio/a.wav", "bus": "ambience", "offset": 0.5, "duration": 0.2, "pan": -1},
            "b": {"file": "audio/b.wav", "gain_db": -6.0}}
        events = [{"t": 0.25, "name": "a", "gain": 0.5}, {"t": 0, "name": "b", "gain": 0.5}]
        fx, air, proof = audio.sound_buses(events, SR)
        self.assertEqual(proof[0]["sha256"], digest)
        self.assertFalse(air[:SR//4].any() or air[round(0.45*SR):].any() or air[:, 1].any())
        self.assertAlmostEqual(air[SR//3, 0], 0.7, places=3)
        np.testing.assert_allclose(fx[0], np.array([0.3, 0.6]) * 0.5 * 10**(-6/20), rtol=1e-6)
        self.assertFalse(fx[SR//4:].any())
        for options in ({"offset": 1.5}, {"pan": 2}, {"bus": "other"}):
            with self.assertRaises(ValueError):
                audio.sound_buses([{**events[0], **options}], SR)
        # duration is the most to play: the recording may end sooner, a longer one fades instead of stopping dead
        _, air, _ = audio.sound_buses([{**events[0], "duration": 5}], SR)
        self.assertTrue(air[round(0.7*SR)].any() and not air[round(0.76*SR):].any())
        self.assertLess(audio.sound_buses(events, SR)[1][round(0.445*SR), 0], 0.05)

    def test_recordings_of_one_sound_take_turns(self):
        files = [f"audio/step_{i}.wav" for i in range(3)]
        digests = [self.wav(name, np.full(SR//10, 0.1 * (i + 1))) for i, name in enumerate(files)]
        self.config["sounds"] = {"step": {"file": files}}
        events = [{"t": i * 0.2, "name": "step"} for i in range(4)]
        fx, _, proof = audio.sound_buses(events, SR)
        self.assertEqual([p["sha256"] for p in proof], [*digests, digests[0]])
        self.assertEqual([p["file"] for p in proof], [*files, files[0]])
        np.testing.assert_allclose([fx[round(i * 0.2 * SR) + 99, 0] for i in range(4)], np.array([1, 2, 3, 1]) * 0.07, rtol=1e-4)
        with self.assertRaises(ValueError):
            music.project_wav("../library/other.wav")

    def test_cli_stems_and_reuse(self):
        shutil.copytree(TEMPLATE / "tools", self.root / "tools")
        (self.root / "film").mkdir()
        (self.root / "film/film.js").write_text("""
export function soundCues(tl) {
  return [{t: tl.lines[0].start, name: "test", gain: 0.5}, {t: 0.2, name: "pop", gain: 0.2}];
}
""")
        (self.root / "audio/narration.json").write_text(json.dumps([
            {"id": "s1_01", "scene": 1, "text": "Test", "say": "Test", "direction": "calm", "spans": [["Test", 1]]}]))
        self.config["sounds"] = {"test": {"file": "audio/mark.wav", "bus": "ambience"}}
        (self.root / "film.json").write_text(json.dumps(self.config))

        def run(script, *args):
            return subprocess.run([sys.executable, "-B", f"tools/{script}.py", *args], cwd=self.root,
                                  text=True, stdout=subprocess.PIPE, check=True).stdout

        run("music")
        run("build_audio", "--scenes", "1")
        tl = json.loads((self.root / "film/timeline.json").read_text())
        self.assertTrue(tl["opening_only"])
        n = int(tl["duration"] * SR)
        original = self.wav("film/audio/vo.wav", np.random.default_rng(42).normal(0, 0.03, n))
        run("build_audio", "--reuse")
        folder = self.root / "film/audio"
        self.assertEqual(original, hashlib.sha256((folder / "vo.wav").read_bytes()).hexdigest())
        for stem in ("mix", "mix_music_bed", "mix_music_foreground", "mix_ambience", "mix_effects"):
            x, rate = sf.read(folder / f"{stem}.wav")
            self.assertEqual((rate, x.shape), (SR, (n, 2)))
            self.assertTrue(x.any() and np.isfinite(x).all())
        self.assertIn("nad atmosferą", run("voice_snr", "film/audio/mix.wav"))
        self.assertFalse((self.root.parent / "library").exists())
