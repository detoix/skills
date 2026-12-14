"""Model-free mood registration, preview, and signal checks."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import narrate


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("numpy", "scipy", "soundfile")),
                     "Requires the audio runtime")
class MoodSampleTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        import soundfile as sf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ref = self.root / "voice.wav"
        self.ref.write_bytes(b"untouched reference")
        self.clip = self.root / "candidate.wav"
        t = np.arange(48000) / 48000
        x = sum(.12 * np.sin(2 * np.pi * f * t) for f in (190, 2500, 7780))
        sf.write(self.clip, x, 48000, subtype="PCM_24")
        self.args = ["--library", str(self.root), "--sample", str(self.clip)]
        self.add = ["--add-mood", "calm", "--text", "Hello there."]

    def call(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            narrate.main(self.args + list(args))
        return output.getvalue().strip()

    def test_preview_and_install_match_and_preserve_original(self):
        import numpy as np
        import soundfile as sf

        original = self.clip.read_bytes()
        preview = Path(self.call("--preview-mood"))
        self.assertFalse((self.root / "bank").exists())
        self.call(*self.add)
        row = narrate.read_bank(self.root)["calm"]
        installed = self.root / row["file"]
        self.assertEqual(preview.read_bytes(), installed.read_bytes())
        self.assertEqual(row["correction"], "soften-harshness")
        self.assertEqual(row["source_sha256"], narrate.sha(self.clip))
        self.assertEqual(row["sha256"], narrate.sha(installed))
        self.assertNotEqual(row["sha256"], row["source_sha256"])
        self.assertEqual(self.clip.read_bytes(), original)
        self.assertEqual((self.root / row["source"]).read_bytes(), original)
        self.assertEqual(self.ref.read_bytes(), b"untouched reference")
        self.assertEqual(sf.info(installed).subtype, "PCM_24")
        y, sr = sf.read(installed)
        self.assertEqual((len(y), sr), (48000, 48000))
        ratio = np.abs(np.fft.rfft(y)[[190, 2500, 7780]]) / (.12 * sr / 2)
        np.testing.assert_allclose(20 * np.log10(ratio), [0, 0, -4.5], atol=.45)
        lines = self.root / "lines.json"
        lines.write_text(json.dumps([{"id": "test", "say": "Test.", "mood": "calm"}]))
        self.call("--plan", "--lines", str(lines))
        self.assertEqual(narrate.sha(installed), row["sha256"])

    def test_previews_and_installed_copies_cannot_be_filtered_again(self):
        copy = self.root / "copy.wav"
        copy.write_bytes(Path(self.call("--preview-mood")).read_bytes())
        with self.assertRaisesRegex(ValueError, "Already processed"):
            self.call(*self.add, "--sample", str(copy))
        self.call(*self.add)
        next(self.root.glob("previews/*.wav")).unlink()
        with self.assertRaisesRegex(ValueError, "Already processed"):
            self.call("--preview-mood", "--sample", str(copy))

    def test_opt_out_preserves_bytes_and_does_not_mark_original_as_filtered(self):
        self.assertEqual(self.call("--preview-mood", "--no-soften-harshness"), str(self.clip))
        self.call(*self.add, "--no-soften-harshness")
        row = narrate.read_bank(self.root)["calm"]
        self.assertNotIn("correction", row)
        self.assertEqual(row["sha256"], narrate.sha(self.clip))
        self.assertTrue(Path(self.call("--preview-mood")).exists())

    def test_low_rate_is_kept_and_reported(self):
        import soundfile as sf
        sf.write(self.clip, sf.read(self.clip)[0], 16000)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.call(*self.add)
        self.assertIn("16000", err.getvalue())
        self.assertEqual(narrate.sha(self.clip), narrate.sha(self.root / "bank/calm.wav"))

    def test_stereo_channels_stay_separate(self):
        import numpy as np
        import soundfile as sf
        x = sf.read(self.clip)[0]
        sf.write(self.clip, np.column_stack([x, np.zeros_like(x)]), 44100)
        y, sr = sf.read(self.call("--preview-mood"))
        self.assertEqual((y.shape, sr), ((len(x), 2), 44100))
        self.assertFalse(y[:, 1].any())

    def test_plan_cannot_prepare_and_narration_cannot_request_filtering(self):
        for args in (["--plan", "--preview-mood"], ["--soften-harshness"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.call(*args)
        self.assertFalse((self.root / "previews").exists())

    def test_clipping_is_rejected_before_registration(self):
        import numpy as np
        import soundfile as sf
        sf.write(self.clip, np.ones(4800) * 1.1, 48000, subtype="FLOAT")
        with self.assertRaisesRegex(ValueError, "clip"):
            self.call(*self.add)
        self.assertFalse((self.root / "bank").exists())
