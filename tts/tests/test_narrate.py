"""Library planning and narration contracts, with no voice model or accelerator."""
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import narrate

HAS_AUDIO_RUNTIME = all(importlib.util.find_spec(name) for name in ("numpy", "soundfile"))


class NarrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "voice.wav").write_bytes(b"reference")
        self.lines = [{"id": "first", "say": "Pierwsze zdanie.", "direction": "spokojnie"},
                      {"id": "second", "say": "Drugie zdanie.", "direction": "żywo"}]
        self.lines_path = self.root / "lines.json"
        self.lines_path.write_text(json.dumps(self.lines))
        self.args = ["--library", str(self.root), "--lines", str(self.lines_path)]
        defaults = patch.object(narrate, "default_native_config", return_value=self.root / "native.json")
        defaults.start()
        self.addCleanup(defaults.stop)

    def call(self, extra):
        with contextlib.redirect_stdout(io.StringIO()):
            return narrate.main(self.args + extra)

    def test_plan_reads_only_and_never_generates(self):
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with patch.object(narrate, "generate") as generate:
            self.assertEqual(self.call(["--plan"]), 0)
        generate.assert_not_called()
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_missing_reference_fails_preflight(self):
        (self.root / "voice.wav").unlink()
        self.assertEqual(self.call(["--plan"]), 2)

    def test_each_line_requires_plain_direction(self):
        for bad in [None, " ", "(warm)", "a\nb"]:
            self.lines[0]["direction"] = bad
            self.lines_path.write_text(json.dumps(self.lines))
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.call(["--plan"])

    def test_unknown_ids_and_duplicate_ids_are_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.call(["--ids", "typo", "--plan"])
        self.lines[1]["id"] = "first"
        self.lines_path.write_text(json.dumps(self.lines))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.call(["--plan"])

    def test_retake_keeps_original_number_and_only_selected_lines(self):
        with patch.object(narrate, "generate") as generate:
            self.assertEqual(self.call(["--ids", "second", "--out", "retakes"]), 0)
        args, voice, lines, index = generate.call_args.args
        self.assertEqual([l["id"] for l in lines], ["second"])
        self.assertEqual(index["second"], 2)
        self.assertEqual(voice, self.root / "voice.wav")
        self.assertEqual(lines[0]["input"], "(żywo)Drugie zdanie.")
        self.assertEqual(lines[0]["seed"], args.seed + 1)

    def test_missing_explicit_native_config_never_falls_back(self):
        out = self.root / "takes"
        for options in (["--plan"], ["--out", str(out)], ["--engine", "native", "--out", str(out)]):
            with self.subTest(options=options), patch.object(narrate, "generate") as generate:
                with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as exc:
                    self.call(["--native-config", str(self.root / "typo.json"), *options])
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("typo.json", errors.getvalue())
                generate.assert_not_called()
                self.assertFalse(out.exists())

    def test_native_engine_requires_a_config_during_preflight(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.call(["--engine", "native", "--plan"])

    def test_explicit_native_config_overrides_default(self):
        import native_narration

        config = self.root / "selected.json"
        config.write_text("{}")
        with patch.object(native_narration, "generate") as generate:
            self.assertEqual(self.call(["--native-config", str(config), "--out", str(self.root / "out")]), 0)
        self.assertEqual(generate.call_args.args[0].native_config, config)

    def test_explicit_python_options_select_python_with_native_runtime_present(self):
        import native_narration

        (self.root / "native.json").write_text("{}")
        out = ["--out", str(self.root / "takes")]
        with patch.object(narrate, "generate") as generate_python, patch.object(native_narration, "generate") as generate_native:
            self.assertEqual(self.call(out), 0)
            generate_native.assert_called_once()
            generate_python.assert_not_called()
            generate_native.reset_mock()
            for options in (["--device", "auto"], ["--rows", "4"], ["--openvino-device", "GPU.0"],
                            ["--openvino-cache-dir", str(self.root / "cache")], ["--no-compile"]):
                with self.subTest(options=options):
                    self.assertEqual(self.call(out + options), 0)
                    generate_python.assert_called_once()
                    generate_native.assert_not_called()
                    generate_python.reset_mock()
                    with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        self.call(out + ["--engine", "native"] + options)
                    generate_python.assert_not_called()
                    generate_native.assert_not_called()

    @unittest.skipUnless(HAS_AUDIO_RUNTIME, "Needs NumPy and SoundFile")
    def test_native_gufo_reuses_one_worker_and_keeps_script_positions(self):
        import numpy as np
        import soundfile as sf

        sf.write(self.root / "voice.wav", np.full(3200, .1), 16000, subtype="PCM_16")
        self.lines.insert(1, dict(self.lines[0], id="skipped"))
        self.lines_path.write_text(json.dumps(self.lines))
        engine = self.root / "batch"
        engine.write_text(f"#!{sys.executable}\n" + r"""
import sys, wave
from pathlib import Path
_, model, reference, steps, cfg = sys.argv
assert Path(model).read_bytes() == b'model'
assert steps == '30' and cfg == '2.2'
with wave.open(reference) as audio:
    assert audio.getframerate() == 16000

def field():
    buf = bytearray()
    while True:
        ch = sys.stdin.buffer.read(1)
        if ch == b'\0':
            return buf.decode('utf-8')
        if not ch:
            raise EOFError
        buf.extend(ch)

for expected in [('Pierwsze zdanie.', 'spokojnie', '90'), ('Drugie zdanie.', 'żywo', '92')]:
    assert (field(), field(), field()) == expected
    dest = field()
    with wave.open(dest, 'wb') as out:
        out.setparams((1, 2, 48000, 0, 'NONE', ''))
        out.writeframes(b'\x00\x08' * 4800)
    print('gufo-ok 0.125', flush=True)
assert sys.stdin.buffer.read() == b''
""", encoding="utf-8")
        engine.chmod(0o755)
        model = self.root / "q8.gguf"
        model.write_bytes(b"model")
        config = self.root / "native.json"
        config.write_text(json.dumps({"backend": "gufo", "model": model.name, "executable": engine.name}))
        out = self.root / "batch output"
        manifest = self.root / "custom.json"
        args = ["--ids", "first,second", "--out", str(out), "--seed", "90", "--provenance", str(manifest)]
        self.assertEqual(self.call(args), 0)
        records = json.loads(manifest.read_text())["takes"]
        self.assertEqual(list(records), ["first", "second"])
        self.assertFalse((out / "output_002.wav").exists())
        self.assertEqual(records["second"]["sha256"], narrate.sha(out / "output_003.wav"))
        self.assertIn("qa", records["second"])
        g = records["second"]["generation"]
        self.assertEqual(g["invocation"], "batch CLI")
        self.assertEqual(g["backend"], "gufo")
        self.assertEqual(g["seed"], 92)
        self.assertEqual(g["model_sha256"], {model.name: narrate.sha(model)})
        self.assertEqual(g["synthesis_seconds"], .125)
        self.assertFalse(list(out.glob(".native-*")))

        engine.write_text(f"#!{sys.executable}\nprint('unexpected reply', flush=True)\n")
        with self.assertRaisesRegex(RuntimeError, 'Gufo failed for first'):
            self.call(args)
        self.assertEqual(json.loads(manifest.read_text())["takes"], records)

    @unittest.skipUnless(HAS_AUDIO_RUNTIME and importlib.util.find_spec("scipy"), "Needs NumPy, SciPy and SoundFile")
    def test_native_filters_reference_and_keeps_completed_take_on_failure(self):
        import numpy as np
        import soundfile as sf

        sample = self.root / "voice.wav"
        t = np.arange(4800) / 48000
        signal = 0.12 * np.sin(2*np.pi * 1000*t) + 0.3 * np.sin(2*np.pi * 10000*t)
        sf.write(sample, signal, 48000, subtype="PCM_24")
        original = narrate.sha(sample)
        engine = self.root / "engine"
        engine.write_text(f"#!{sys.executable}\n" + """\
import shutil, sys, wave
def arg(key):
    return sys.argv[sys.argv.index(key) + 1]
assert arg('--timesteps') == '30' and float(arg('--cfg')) == 2.2
with wave.open(arg('-r')) as voice:
    assert (voice.getsampwidth(), voice.getframerate()) == (2, 16000)
print('custom component backend=Vulkan0', file=sys.stderr, flush=True)
if arg('--seed') == '5001':
    assert arg('-t') == '(żywo)Drugie zdanie.'
    sys.exit('test second request failure')
assert arg('-t') == '(spokojnie)Pierwsze zdanie.' and arg('--seed') == '5000'
shutil.copyfile(arg('-r'), arg('-o'))
""", encoding="utf-8")
        engine.chmod(0o755)
        (self.root / "model.gguf").write_bytes(b"model")
        config = self.root / "native.json"
        config.write_text(json.dumps({"executable": "engine", "base_model": "model.gguf",
                                      "acoustic_model": "model.gguf",
                                      "backend_marker": "custom component backend=Vulkan0"}))
        out = self.root / "takes"
        with self.assertRaisesRegex(RuntimeError, "test second request failure"):
            self.call(["--engine", "native", "--out", str(out), "--seed", "5000"])

        take = json.loads((out / "provenance.json").read_text())["takes"]["first"]
        self.assertEqual(take["sha256"], narrate.sha(out / "output_001.wav"))
        prepared = take["generation"]["reference_cli"]
        self.assertEqual(prepared["converted_from"], "PCM_24")
        self.assertEqual(prepared["source_sample_rate"], 48000)
        self.assertEqual(prepared["sample_rate"], 16000)
        self.assertEqual(prepared["sha256"], take["sha256"])
        waveform, rate = sf.read(out / "output_001.wav")
        self.assertEqual(rate, 16000)
        self.assertEqual(len(waveform), 1600)
        # A bare 3:1 decimation would fold the 10 kHz tone down to 6 kHz.
        spectrum = np.abs(np.fft.rfft(waveform[80:-80]))
        fundamental = spectrum[90]
        self.assertGreater(fundamental, 10)
        self.assertLess(spectrum[540], fundamental / 200)
        self.assertEqual(narrate.sha(sample), original)
        self.assertEqual(take["generation"]["reference_sha256"], original)
        self.assertEqual(take["generation"]["control"], "spokojnie")
        self.assertEqual(take["text"], "Pierwsze zdanie.")
        self.assertFalse((out / "output_002.wav").exists())
        self.assertFalse(list(out.glob(".native-*")))

    @unittest.skipUnless(HAS_AUDIO_RUNTIME, "Needs NumPy and SoundFile")
    def test_fallback_provenance_matches_selected_bytes_and_actual_backend(self):
        import numpy as np
        estimator = types.SimpleNamespace(active_backend="openvino", fallback_reason=None)
        tts = types.SimpleNamespace(feat_decoder=types.SimpleNamespace(estimator=estimator), sample_rate=48000,
                                    build_prompt_cache=Mock(return_value="cache"))
        model = types.SimpleNamespace(tts_model=tts)
        fast = types.ModuleType("voxcpm_fast")
        fast.prepare = Mock()
        fast.CompiledOrEager = Mock()
        class Audio:
            def numpy(self): return np.pad(np.full(960, .1), 1920)
            def __len__(self): return 4800
        def generated(*args, **kwargs):
            self.assertEqual(args[1], ["(żywo)Drugie zdanie."])
            self.assertEqual(kwargs["inference_timesteps"], 30)
            self.assertEqual(kwargs["cfg_value"], 2.2)
            self.assertEqual(kwargs["seeds"], [args[3] + 1])
            estimator.active_backend = "cpu"
            estimator.fallback_reason = "test failure"
            yield 0, Audio(), {"attempts": 1}
        fast.generate_many = generated
        backend = types.ModuleType("voxcpm_openvino")
        backend.is_available = Mock(return_value=True)
        backend.configure = Mock()
        torch = types.ModuleType("torch")
        torch.cuda = types.SimpleNamespace(is_available=lambda: False)
        torch.inference_mode = contextlib.nullcontext
        voxcpm = types.ModuleType("voxcpm")
        voxcpm.VoxCPM = types.SimpleNamespace(from_pretrained=Mock(return_value=model))
        modules = {"torch": torch, "voxcpm": voxcpm, "voxcpm_fast": fast, "voxcpm_openvino": backend}
        with patch.dict(sys.modules, modules):
            self.assertEqual(self.call(["--ids", "second", "--out", str(self.root / "takes"),
                                        "--provenance", str(self.root / "manifests/provenance.json")]), 0)
        take = json.loads((self.root / "manifests/provenance.json").read_text())["takes"]["second"]
        self.assertEqual(take["sha256"], narrate.sha(self.root / "takes/output_002.wav"))
        self.assertEqual(take["qa"]["flags"], [])
        self.assertEqual(take["generation"]["device"], "cpu")
        self.assertTrue(take["generation"]["mixed_backend_possible"])
        self.assertIsNone(take["generation"]["precision"])
        self.assertEqual(voxcpm.VoxCPM.from_pretrained.call_count, 1)
        tts.build_prompt_cache.assert_called_once_with(reference_wav_path=str(self.root / "voice.wav"))


    @unittest.skipUnless(HAS_AUDIO_RUNTIME and importlib.util.find_spec("scipy"), "Needs NumPy, SoundFile and SciPy")
    def test_comparison_resamples_stereo_and_preserves_duration(self):
        import numpy as np
        import soundfile as sf
        import compare_takes

        # Load SciPy before patch.dict snapshots sys.modules, so NumPy's FFT extension is not unloaded.
        importlib.import_module("scipy.signal")
        old, new = self.root / "old", self.root / "new"
        old.mkdir()
        new.mkdir()
        sf.write(old / "output_002.wav", np.ones((24000, 2)) * 0.1, 24000)
        sf.write(new / "output_002.wav", np.ones(48000) * 0.1, 48000)
        whisper = types.ModuleType("faster_whisper")
        model = types.SimpleNamespace(hf_tokenizer=None, transcribe=lambda *a, **k: ([types.SimpleNamespace(text="Drugie zdanie.")], None))
        whisper.WhisperModel = Mock(return_value=model)
        tokenizer = types.ModuleType("faster_whisper.tokenizer")
        tokenizer.Tokenizer = Mock(return_value=None)
        confidence = types.ModuleType("word_confidence")
        confidence.score = Mock(return_value=[])
        with patch.dict(sys.modules, {"faster_whisper": whisper, "faster_whisper.tokenizer": tokenizer, "word_confidence": confidence}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(compare_takes.main(["--lines", str(self.lines_path), "--old", str(old), "--new", str(new)]), 0)
        info = sf.info(new / "comparison.wav")
        self.assertEqual((info.samplerate, info.channels, info.frames), (48000, 1, 144000))


if __name__ == "__main__":
    unittest.main()
