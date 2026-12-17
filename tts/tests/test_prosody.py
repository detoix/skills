"""Signal and holdout checks. No speech models or private recordings."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import numpy as np
    import scipy
    import soundfile as sf
except ImportError:
    raise unittest.SkipTest("Requires the TTS audio runtime")

from narrate import sha
from prosody import analyze, measure
from voice_profile import build, describe, deviations, evaluate, summary


def tone(hz, sr=16000, slope=0):
    t = np.arange(2*sr)/sr
    return .2*np.sin(2*np.pi*(t*hz+slope*np.maximum(t-1.5, 0)**2))


class Measurements(unittest.TestCase):
    def test_pitch_and_resampling(self):
        for rate in (8000, 16000, 44100, 48000):
            for f in (65, 110, 220, 440):
                m = measure(tone(f, rate), rate)["metrics"]
                self.assertAlmostEqual(m["pitch_hz"], f, delta=.25)
                self.assertLess(m["pitch_range_st"], .1)

    def test_contour_and_endings(self):
        rising = measure(tone(120, slope=60), 16000, contour=True)
        self.assertGreater(rising["metrics"]["ending_delta_st"], 2)
        self.assertLess(measure(tone(120, slope=-45), 16000)["metrics"]["ending_delta_st"], -2)
        self.assertAlmostEqual(rising["contour"][2]["s"], .045)
        self.assertGreater(rising["largest_pitch_change"]["at_s"], 1.4)
        y = tone(120)
        y[-6000:] = np.random.default_rng(42).normal(0, .1, 6000)
        self.assertNotIn("ending_delta_st", measure(y, 16000)["metrics"])

    def test_internal_silence_and_gain(self):
        y = tone(120)
        y[8000:16000] = 0
        a = measure(np.pad(y, 8000), 16000)
        self.assertEqual(len(a["pauses"]), 1)
        self.assertAlmostEqual(a["pauses"][0]["start_s"], 1., delta=.03)
        self.assertAlmostEqual(a["pauses"][0]["duration_s"], .5, delta=.05)
        self.assertAlmostEqual(a["metrics"]["pause_fraction"], measure(y*.12, 16000)["metrics"]["pause_fraction"], delta=.01)
        self.assertNotIn("pulses_per_s", a["metrics"])

    def test_pulse_rate(self):
        for n in (3, 5):
            t = np.arange(32000)/16000
            y = tone(120)*(.52-.48*np.cos(2*np.pi*t*n))
            r = measure(y, 16000)
            self.assertAlmostEqual(r["metrics"]["pulses_per_s"], n, delta=.2)

    def test_no_pitch_in_noise_or_invalid_audio(self):
        for x in ([], [np.nan], [0.]*9000, [.2]*9000, tone(120)[:100],
                  np.random.default_rng(42).standard_normal(32000)):
            r = measure(np.array(x), 16000, contour=True)
            self.assertNotIn("pitch_hz", r["metrics"])
            json.dumps(r, allow_nan=False)

    def test_cache_identity_and_language(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wav = root/"sample.wav"
            sf.write(wav, tone(150), 16000)
            key = sha(wav)
            cache = root/(key+".json")
            data = {"sha256": key, "key": {"language": "ja"}, "words": [{"w": "朝", "p": .5}]}
            cache.write_text(json.dumps(data))
            self.assertEqual(analyze(wav, root, "ja")["asr"]["weakest"]["w"], "朝")
            self.assertNotIn("asr", analyze(wav, root, "en"))
            cache.write_text(json.dumps(dict(data, sha256="stale")))
            self.assertNotIn("asr", analyze(wav, root, "ja"))
            with self.assertRaises(ValueError):
                analyze(wav, expected_hash="wrong")


class Profile(unittest.TestCase):
    def test_mood_and_sample_size(self):
        rows = [dict(mood="a", metrics={"pitch_hz": n}) for n in range(100,111)]
        rows.append(dict(mood="b", metrics={"pitch_hz": 230}))
        groups = describe(rows)
        self.assertEqual(groups["a"]["metrics"]["pitch_hz"]["median"], 105)
        self.assertEqual(deviations({"pitch_hz": 105}, groups["b"]), {})
        self.assertEqual(deviations({"pitch_hz": 105}, groups["a"]), {"pitch_hz": 0})

    def test_holdout_ties_and_missing_features(self):
        rows = [dict(project="train", mood="a", sha256=str(i), metrics={"pitch_hz": 100+i}) for i in range(11)]
        rows += [dict(project="test", mood="a", sha256="extra", metrics={"pitch_hz": 210})]
        trial = dict(project="test", line="1", selected="x", source="manual")
        options = [dict(label=label, mood="a", sha256=h, metrics={"pitch_hz": f})
                   for label, h, f in [("x", "0", 105), ("y", "y", 106)]]
        report = evaluate(rows, trial, options)
        self.assertEqual(report["reference_n"], 10)
        self.assertEqual(report["results"]["pitch_hz"]["credit"], .5)
        self.assertNotIn("mean_distance", report["results"])
        self.assertEqual(summary([report])["pitch_hz"]["chance"], .5)
        with self.assertRaises(ValueError):
            evaluate(rows, trial, options[:1]*2)

    def test_build_verifies_reference_and_wav(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root/"audio").mkdir()
            wav = root/"voice.wav"
            sf.write(wav, tone(120), 16000)
            key = sha(wav)
            sample = dict(file="voice.wav", sha256=key)
            rec = dict(sample, generation={"mode": "controllable cloning", "reference_sha256": key})
            (root/"audio/provenance.json").write_text(json.dumps({"takes": {"line": rec, "again": rec}}))
            manifest = root/"experiment.json"
            manifest.write_text(json.dumps(dict(language="en", library=".", projects={"one": "."})))
            result = build(manifest)
            self.assertEqual(result["reference_n"], 1)
            self.assertEqual(result["excluded"][0]["reason"], "duplicate")
            sf.write(wav, tone(140), 16000)
            with self.assertRaisesRegex(ValueError, "approved reference"):
                build(manifest)


class ProductionSelection(unittest.TestCase):
    def candidate(self, hz, flags=(), errors=()):
        return dict(first_word_ok=True, edits=list(errors), wer=len(errors)/10, qa=dict(flags=list(flags)),
                    metrics={"pitch_hz":hz, "a":1, "b":1, "c":1, "d":1}, mood="test", reference_sha256="voice")

    def test_shared_holdout_score_and_quality_priority(self):
        from take_selection import choose
        opts = [self.candidate(x) for x in (88, 102, 120)]
        values = {k:dict(n=11, median=100 if k=="pitch_hz" else 1, mad=1) for k in opts[0]["metrics"]}
        profile = dict(reference_sha256="voice", sha256="hash", moods={"test":dict(metrics=values)})
        winner, result = choose(opts, profile)
        self.assertIs(winner, opts[1])
        self.assertEqual(result["method"],"mean_distance")
        self.assertAlmostEqual(result["distance"], 2/(5*1.4826), places=5)
        for flagged in [self.candidate(100,["short_start"]), self.candidate(100,errors=["edit"])]:
            self.assertIs(choose([flagged,*opts], profile)[0], opts[1])
        self.assertIsNone(choose([self.candidate(100,["identical"]),self.candidate(98,["invalid_audio"])],profile)[0])
        self.assertIs(choose(opts, None)[0], opts[0])
        opts[1]["reference_sha256"] = "different"
        self.assertEqual(choose(opts,profile)[1]["reason"], "incompatible_references")

    def test_no_profile_and_language_specific_loading(self):
        from take_selection import choose, load_profile
        take = self.candidate(270)
        self.assertEqual(choose([take],{})[1]["method"], "only_clean")
        with tempfile.TemporaryDirectory() as td:
            library = Path(td)
            (library/"profiles/direct").mkdir(parents=True)
            (library/"profiles/direct/en.json").write_text(json.dumps({"language":"en","version":1,"reference_sha256":"voice"}))
            self.assertIsNone(load_profile(library, "de"))
            self.assertEqual(load_profile(library, "en")["language"], "en")
            (library/"profiles/direct/pl.json").write_text(json.dumps({"language":"en","version":1,"reference_sha256":"voice"}))
            with self.assertRaises(ValueError):
                load_profile(library,"pl")

    def test_calibration_by_mood_and_minimum_support(self):
        from voice_profile import calibrate
        rows = [dict(mood="a", metrics=self.candidate(100+i)["metrics"] | dict(a=i,b=i,c=i,d=i))
                for i in range(14)]
        rows += [dict(r, mood="b") for r in rows[:10]]
        profile = calibrate(rows, 3)
        self.assertNotIn("retry", profile["b"])
        self.assertEqual(profile["a"]["retry"]["n"], 14)
        self.assertGreater(profile["a"]["retry"]["limit"], profile["a"]["retry"]["median"])
        for bad in [0, -1, float("nan")]:
            with self.assertRaises(ValueError):
                calibrate(rows, bad)

    def test_retry_does_not_discard_original(self):
        from take_selection import choose, clean
        original = self.candidate(128)
        values = {k:dict(n=20, median=100 if k=="pitch_hz" else 1, mad=1) for k in original["metrics"]}
        group = dict(metrics=values, retry={"limit":2})
        profile = dict(reference_sha256="voice", sha256="hash", moods={"test":group})
        self.assertIs(choose([original],profile)[0], original)
        self.assertFalse(clean(original))
        self.assertEqual(original["prosody"]["reasons"], ["atypical_delivery"])
        evidence = original["prosody"]
        bad_words = self.candidate(100, errors=["edit"])
        self.assertIs(choose([original, self.candidate(165), bad_words], profile)[0], original)
        self.assertEqual(original["prosody"], evidence)
        self.assertIn("distance", bad_words["prosody"])
        good = self.candidate(101)
        self.assertIs(choose([original, good], profile)[0], good)
        self.assertTrue(clean(good))
        original["reference_sha256"] = "other"
        choose([original], profile)
        self.assertTrue(clean(original))
        self.assertNotIn("distance", original)
        self.assertEqual(original["prosody"]["status"], "incompatible_reference")

    def test_local_pause_timing_and_punctuation(self):
        from prosody import short_word_pause
        from take_selection import choose, clean
        gap = dict(start_s=.2, duration_s=.4)
        words = [dict(w="We",s=0,e=.4),dict(w="go",s=.4,e=.9)]
        self.assertIsNone(short_word_pause([gap],"We, go",words))
        self.assertIsNone(short_word_pause([gap],"We go",[dict(words[0],s=.25),words[1]]))
        self.assertIsNone(short_word_pause([gap],"We go",words[:1]))
        self.assertIsNone(short_word_pause([gap],"We go",[dict(w="We"),words[1]]))
        a = self.candidate(100)
        a["short_word_pause"] = short_word_pause([gap],"We go",words)
        values = {k:dict(n=15, median=v, mad=1) for k,v in a["metrics"].items()}
        values["pulses_per_s"] = dict(n=15,median=4,mad=1)
        group = dict(metrics=values,retry={"limit":2})
        profile = dict(reference_sha256="voice", sha256="hash", moods={"test":group})
        choose([a], profile)
        self.assertFalse(clean(a))
        self.assertEqual(a["prosody"]["reasons"], ["unexpected_pause"])
        b = self.candidate(101)
        self.assertIs(choose([a,b],profile)[0],b)
        self.assertIs(choose([a,self.candidate(108)],profile)[0],a)
        group.pop("retry")
        choose([a], profile)
        self.assertTrue(clean(a))
