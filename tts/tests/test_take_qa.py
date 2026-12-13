"""Small local checks, with no voice model or ASR downloads."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import narrate
from pronunciation import compare_line, compare_text

AUDIO = all(importlib.util.find_spec(m) for m in ("numpy", "soundfile"))
if AUDIO:
    import numpy as np
    import soundfile as sf
    from take_qa import TakeHistory, edges, nuclei, pitch, similarity


class LanguageTests(unittest.TestCase):
    def test_only_polish_uses_polish_spellings(self):
        for code in ("pl", "pl-PL", "PL_pl"):
            self.assertTrue(compare_text("Хór tыpowa", "chur typowa", code)["passed"])
        for code in ("en", "en-US", "de", "ru", "fr", "zh", "ar", "ja"):
            for pair in (("ch", "h"), ("bad", "bat"), ("ы", "y"), ("х", "h"), ("Bóg", "Buk")):
                self.assertFalse(compare_text(*pair, code)["passed"], (code, pair))
        self.assertTrue(compare_text("早上好。", "早上好", "zh")["passed"])
        self.assertFalse(compare_text("早上好。", "晚上好", "zh")["passed"])

    def test_boundary_preserves_literal_asr_and_real_edits(self):
        result = compare_line({"say": "Z delty Wisły do Truso"}, "zdeltywisły do Trusa", "pl")
        self.assertEqual(result["actual_normalized"], "zdeltywisły do trusa")
        self.assertEqual(result["display_matches"][0]["kind"], "word boundary")
        self.assertEqual(result["missing_words"], ["truso"])
        self.assertFalse(compare_text("12 34", "1234", "en")["passed"])
        self.assertFalse(compare_text("w", "f", "pl")["passed"])

    def test_caption_alternatives_and_spoken_override(self):
        line = {"say": "In twenty two days", "spans": [["In", 1], ["22", 2], ["days", 1]]}
        r = compare_line(line, "In 22 days.", "en")
        self.assertTrue(r["passed"])
        self.assertIn("number", r["display_matches"][0]["kind"])
        self.assertTrue(compare_line(line, "In twenty two days", "en")["passed"])
        for text in ("In 23 days", "In 22 22 days", "22 In days", "In days"):
            self.assertFalse(compare_line(line, text, "en")["passed"])
        line["check_text"] = "In twenty two days"
        self.assertFalse(compare_line(line, "In 22 days", "en")["passed"])


@unittest.skipUnless(AUDIO, "Requires the audio runtime")
class AudioTests(unittest.TestCase):
    def test_seed_collision_across_batches_and_explicit_replay(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prev = root / "batch"
            prev.mkdir()
            (prev / "provenance.json").write_text(json.dumps({"takes": {"a": {"generation": {"seed": 5002}}}}))
            args = argparse.Namespace(out=root / "retake", lines=root / "lines.json", provenance=None, seed=None)
            with patch.object(narrate.secrets, "randbelow", return_value=5000):
                narrate.prepare_run(args, 3)
                self.assertNotIn(5002, range(args.seed, args.seed + 3))
                args.seed = 5000
                narrate.prepare_run(args, 3)
                self.assertEqual(args.seed, 5000)

    def test_raw_margins_and_invalid(self):
        for rate in (16000, 48000):
            tone = np.sin(2*np.pi*120*np.arange(rate)/rate)*.25
            x = np.pad(tone, rate//10)
            self.assertEqual(edges(x, rate)["flags"], [])
            self.assertEqual(edges(x[rate//10:], rate)["flags"], ["short_start"])
            for tail_ms in (0, 5, 29, 30, 50):
                result = edges(np.pad(tone, (rate//10, tail_ms*rate//1000)), rate)
                self.assertEqual(result["flags"], [])
                self.assertAlmostEqual(result["end_margin_ms"], max(0, tail_ms-5), delta=1)
            self.assertEqual(edges(tone, rate)["flags"], ["short_start"])
        for x in (np.zeros(1), np.array([]), np.array([np.nan])):
            self.assertEqual(edges(x, 16000)["flags"], ["invalid_audio"])

    def test_duplicate_and_identical_intro_are_distinct(self):
        rng = np.random.default_rng(42)
        x, y = rng.normal(0, .08, (2, 48000))
        self.assertIsNone(similarity(x, y, 16000))
        self.assertEqual(similarity(x, .8*x + .002*y, 16000)["kind"], "near_duplicate")
        y[:32000] = x[:32000]
        self.assertEqual(similarity(x, y, 16000)["kind"], "same_start")
        self.assertIsNone(similarity(np.zeros_like(x), x, 16000))
        with tempfile.TemporaryDirectory() as td:
            h = TakeHistory()
            for i, audio in enumerate((x, x, .7*x)):
                path = Path(td) / f"{i}.wav"
                sf.write(path, audio, 16000)
                result = h.inspect("same", path, hashlib.sha256(path.read_bytes()).hexdigest())
                self.assertEqual(result.get("match", {}).get("kind"), [None, "identical", "near_duplicate"][i])

    def test_contiguous_pitch_in_three_nuclei(self):
        for sr in (16000, 48000):
            for hz in (80, 100, 120, 130, 160, 220):
                t = np.arange(sr * 3 // 5) / sr
                tone = np.sin(2*np.pi*hz*t)
                self.assertAlmostEqual(pitch(tone[:int(.06*sr)], sr), hz, delta=2)
                env = sum(np.exp(-((t-c)/.045)**2) for c in (.1, .3, .5))
                peaks = nuclei(tone * env, sr)
                self.assertEqual(len(peaks), 3)
                for peak in peaks:
                    self.assertAlmostEqual(100*2**(peak["st"]/12), hz, delta=2)
        self.assertEqual(nuclei(np.array([]), 16000), [])
        self.assertTrue(np.isnan(pitch(np.zeros(960), 16000)))
