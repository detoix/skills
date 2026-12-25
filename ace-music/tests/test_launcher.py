"""Validate the real CLI without weights, downloads, or generated audio."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import ace


class LauncherTests(unittest.TestCase):
    def test_dry_run_request_and_session_options_have_no_side_effects(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "prompt.json"
            request = {
                "caption": "Warm acoustic folk guitar with steady brush drums",
                "lyrics": "[Verse]\nStay beside the river",
                "duration_sec": 45,
                "language": "en",
                "num_inference_steps": 12,
                "sampler_mode": "euler",
                "loop_depth": 1,
                "generate_score": True,
                "seed": 17,
                "mode": "streaming",
                "out_format": "pcm24",
                "session": {
                    "mem_saver": False,
                    "decoder_tile_frames": 96,
                    "exec_plan": {"text_encoder": {"backend": "cpu"}, "decoder": {"impl": "ggml"}},
                },
            }
            source.write_text(json.dumps(request), encoding="utf-8")
            out = base / "take"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "ace.py"), "--runtime", str(base), "generate",
                 "--request", str(source), "--backend", "vulkan", "--device", "Vulkan0",
                 "--threads", "6", "--mem-saver", "on", "--out-dir", str(out), "--dry-run"],
                capture_output=True, text=True, check=True,
            )
            data = json.loads(result.stdout)
            self.assertEqual(data["backend"], "vulkan")
            self.assertEqual(data["device"], "Vulkan0")
            self.assertEqual(data["threads"], 6)
            self.assertEqual(data["request"]["duration_sec"], 45)
            self.assertEqual(data["request"]["num_inference_steps"], 12)
            self.assertEqual(data["request"]["sampler_mode"], "euler")
            self.assertEqual(data["request"]["loop_depth"], 1)
            self.assertTrue(data["request"]["generate_score"])
            self.assertTrue(data["session"]["mem_saver"])
            self.assertEqual(data["session"]["decoder_tile_frames"], 96)
            self.assertEqual(data["session"]["exec_plan"], {"text_encoder": {"backend": "cpu"}, "decoder": {"impl": "ggml"}})
            self.assertFalse(out.exists())

    def test_invalid_options_fail_before_creating_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            out = base / "take"
            for extra in (
                ["--decoder-tile-frames", "32"],
                ["--decoder-tile-frames", "129"],
                ["--duration", "0.01"],
                ["--duration", "601"],
                ["--steps", "0"],
                ["--exec-plan", "not-json"],
                ["--backend", "vulkan", "--decoder-direct-output-conv", "on"],
                ["--backend", "hip", "--exec-plan", '{"decoder":{"impl":"cudnn"}}'],
                ["--bpm", "5"],
                ["--bpm", "nan"],
                ["--keyscale", "H minor"],
                ["--timesignature", "0"],
                ["--music-temperature", "0"],
                ["--music-penalty", "0.9"],
                ["--plan-caption", " "],
                ["--plan-caption", "a" * 2049],
            ):
                with self.subTest(extra=extra):
                    result = subprocess.run(
                        [sys.executable, str(SCRIPTS / "ace.py"), "generate", "--caption", "ambient pad",
                         *extra, "--out-dir", str(out), "--dry-run"],
                        capture_output=True, text=True,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(out.exists())

    def test_plan_score_and_repetition_controls_reach_the_native_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            score = base / "bed.abc"
            score.write_bytes(b"X:1\r\nM:4/4\r\nQ:1/4=66\r\nK:Dm\r\nD8A8d16|\r\n")
            args = ["ace", "generate", "--caption", "slow harp", "--score-file", str(score), "--plan-caption", "Slow  harp,\nstill",
                    "--bpm", "66", "--keyscale", "Bb minor", "--timesignature", "4", "--music-temperature", "0.7",
                    "--music-penalty", "1", "--out-dir", str(base / "take"), "--dry-run"]
            printed = io.StringIO()
            with patch.object(sys, "argv", args), contextlib.redirect_stdout(printed):
                ace.main()
        request = json.loads(printed.getvalue())["request"]
        self.assertEqual(request["plan_caption"], "Slow harp, still")
        self.assertEqual(request["keyscale"], "B♭ minor")
        self.assertEqual(request["score"], "X:1\nM:4/4\nQ:1/4=66\nK:Dm\nD8A8d16|\n")
        command = ace.build_cli_command(Path("runtime"), "model.gguf", Path("take"), request, {},
                                        backend="cpu", device=None, threads=4)
        for option in ("plan_caption=Slow harp, still", "bpm=66", "keyscale=B♭ minor", "timesignature=4",
                       "music_temperature=0.7", "music_penalty=1", f"score={request['score']}"):
            self.assertIn(option, command)

    def test_score_needs_a_key_header(self):
        request = {"caption": "harp", "score": "D8A8d16|"}
        with patch.object(sys, "argv", ["ace", "generate", "--request", "r.json", "--out-dir", "unused", "--dry-run"]), \
                patch.object(ace, "read_json", return_value=request), self.assertRaisesRegex(ValueError, "K: header"):
            ace.main()

    def test_dry_run_rejects_bad_model_and_embedded_nul(self):
        args = ["generate", "--caption", "melody", "--dry-run", "--out-dir", "unused"]
        with patch.object(sys, "argv", ["ace", "--model", "unknown.gguf", *args]):
            with self.assertRaisesRegex(ValueError, "Unknown model"):
                ace.main()
        with patch.object(sys, "argv", ["ace", *args, "--lyrics", "a\0b"]):
            with self.assertRaisesRegex(ValueError, "NUL"):
                ace.main()

    def test_prompt_codepoint_limit_is_enforced(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "take"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "ace.py"), "generate",
                 "--caption", "a" * 4100, "--out-dir", str(out), "--dry-run"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("4096", result.stderr)
            self.assertFalse(out.exists())

    def test_build_cli_command_routes_device_index_vs_name_and_options(self):
        root = Path("/tmp/runtime")
        out = Path("/tmp/take")
        request = {
            "caption": "Piano trio",
            "lyrics": "",
            "duration_sec": 30.0,
            "language": "auto",
            "num_inference_steps": 15,
            "sampler_mode": "ab3",
            "loop_depth": 2,
            "generate_score": False,
            "seed": 42,
            "mode": "offline",
            "out_format": "pcm24",
        }
        session = {"mem_saver": True, "exec_plan": {"decoder": {"impl": "ggml"}}}
        cmd_idx = ace.build_cli_command(root, "ace-music-v1-flash-q8_0.gguf", out, request, session,
                                        backend="vulkan", device="0", threads=4)
        self.assertIn("--device", cmd_idx)
        self.assertNotIn("--device-name", cmd_idx)
        self.assertNotIn("lyrics=", " ".join(cmd_idx))
        self.assertFalse([part for part in cmd_idx if part.split("=")[0] in ace.CONTROL_KEYS])
        self.assertIn("duration_sec=30", cmd_idx)
        self.assertIn('exec_plan={"decoder":{"impl":"ggml"}}', cmd_idx)
        self.assertIn("mem_saver=true", cmd_idx)

        cmd_name = ace.build_cli_command(root, "ace-music-v1-flash-q8_0.gguf", out, request, {},
                                         backend="vulkan", device="Vulkan0", threads=4)
        self.assertIn("--device-name", cmd_name)
        self.assertIn("Vulkan0", cmd_name)
        self.assertNotIn("--device", cmd_name)

    def test_model_selection_handles_default_single_and_multiple_packages(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            models = root / "models"
            models.mkdir()
            manifest = ace.model_manifest()
            names = [entry["name"] for entry in manifest["files"]]
            self.assertEqual(ace.model_entry(root, default_if_missing=True)["name"], manifest["default_model"])
            with self.assertRaisesRegex(ValueError, "Select --model"):
                ace.model_entry(root)
            (models / names[0]).touch()
            self.assertEqual(ace.model_entry(root)["name"], names[0])
            (models / names[1]).touch()
            with self.assertRaisesRegex(ValueError, "Select --model"):
                ace.model_entry(root)
            self.assertEqual(ace.model_entry(root, names[1])["name"], names[1])
            with self.assertRaisesRegex(ValueError, "Unknown model"):
                ace.model_entry(root, "missing.gguf")

    def test_json_artifacts_preserve_unicode_with_legacy_shell_decoding(self):
        data = {"lyrics": "Zażółć gęślą jaźń. 日本語"}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "request.json"
            ace.write_json(path, data)
            self.assertEqual(json.loads(path.read_bytes().decode("cp1250")), data)
            self.assertEqual(ace.read_json(path), data)

    def test_session_requires_object_before_applying_cli_overrides(self):
        for value in (None, 0, False, [], [["mem_saver", True]], "oops"):
            args = ["ace", "generate", "--request", "prompt.json", "--mem-saver", "off",
                    "--out-dir", "unused", "--dry-run"]
            with self.subTest(value=value), patch.object(sys, "argv", args), \
                    patch.object(ace, "read_json", return_value={"caption": "piano", "session": value}):
                with self.assertRaisesRegex(ValueError, "session must be a JSON object"):
                    ace.main()

    def test_reject_inconsistent_session_before_generation(self):
        for backend, session in (
            ("cpu", {"mem_saver": None}),
            ("vulkan", {"decoder_direct_output_conv": True}),
            ("cuda", {"exec_plan": {"decoder": {"impl": "cudnn"}}, "decoder_direct_output_conv": True}),
            ("metal", {"exec_plan": {"decoder": {"impl": "ane"}}, "vae_weight_type": "f32"}),
            ("cuda", {"exec_plan": {"decoder": {"impl": "ane"}}}),
            ("hip", {"exec_plan": {"decoder": {"impl": "cudnn"}}}),
            ("best", {"exec_plan": {"decoder": {"impl": "cudnn", "backend": "metal"}}}),
            ("cpu", {"exec_plan": {"decoder": {"impl": "typo"}}}),
            ("cpu", {"exec_plan": {"text_encoder": {"backend": "hip"}}}),
            ("cpu", {"exec_plan": {"text_encoder": {"impl": "cudnn"}}}),
            ("cpu", {"exec_plan": {"unknown": {}}}),
            ("cpu", {"exec_plan": {"decoder": False}}),
            ("cpu", {"exec_plan": {"decoder": {"typo": 1}}}),
        ):
            with self.subTest(backend=backend, session=session), self.assertRaises(ValueError):
                ace._validate_session_options(session, backend)

    def test_compatible_execution_plans(self):
        for backend, decoder in (("cuda", "cudnn"), ("metal", "ane"), ("hip", "ggml")):
            plan = {"decoder": {"impl": decoder}, "text_encoder": {"backend": "cpu"}}
            self.assertEqual(ace._validate_session_options({"exec_plan": plan}, backend)["exec_plan"], plan)
        for override in ({"decoder_direct_output_conv": True}, {"vae_weight_type": "f32"}):
            result = ace._validate_session_options(dict(override, exec_plan={"text_encoder": {"backend": "cpu"}}), "cuda")
            self.assertEqual(result["exec_plan"], {"decoder": {"impl": "ggml"}, "text_encoder": {"backend": "cpu"}})

    def test_lyrics_file_overrides_request_without_shell_text_conversion(self):
        lyrics = "[Verse]\nZażółć gęślą jaźń.\n日本語\n"
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            text = base / "tekst żółć.txt"
            text.write_bytes(b"\xef\xbb\xbf" + lyrics.replace("\n", "\r\n").encode("utf-8"))
            request = base / "request.json"
            request.write_text(json.dumps({"caption": "indie rock", "lyrics": "incorrect text"}), encoding="utf-8-sig")
            out = base / "take"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "ace.py"), "generate", "--request", str(request),
                 "--lyrics-file", str(text), "--out-dir", str(out), "--dry-run"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertEqual(json.loads(result.stdout)["request"]["lyrics"], lyrics)
            self.assertFalse(out.exists())

    def test_dry_run_from_unicode_path_has_no_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            skill = Path(temporary) / "Music żółć" / "ace-music"
            scripts = skill / "scripts"
            scripts.mkdir(parents=True)
            for name in ("ace.py", "runtime_support.py"):
                shutil.copy2(SCRIPTS / name, scripts / name)
            out = Path(temporary) / "audio with spaces" / "take"
            result = subprocess.run(
                [sys.executable, str(scripts / "ace.py"), "generate", "--caption", "eurodance synth pop",
                 "--lyrics", "[Verse]\nDance in the light", "--duration", "90", "--steps", "15",
                 "--out-dir", str(out), "--dry-run"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            data = json.loads(result.stdout)
            self.assertEqual(Path(data["runtime"]), skill / ".runtime")
            self.assertEqual(data["request"]["duration_sec"], 90)
            self.assertEqual(data["request"]["num_inference_steps"], 15)
            self.assertFalse((skill / ".runtime").exists())
            self.assertFalse(out.exists())


class GenerationTests(unittest.TestCase):
    """Use a simulated native process. The output files and locks are real."""

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        base = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root, self.out = base / "runtime", base / "take"
        args = ["ace", "--runtime", str(self.root), "generate", "--caption", "piano", "--out-dir", str(self.out)]
        stack.enter_context(patch.object(sys, "argv", args))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(patch.object(ace, "model_entry", return_value={"name": "fixture.gguf"}))
        self.check = stack.enter_context(patch.object(ace, "check"))
        self.launch = stack.enter_context(patch.object(ace.subprocess, "Popen"))
        self.launch.return_value.stdout = ["native output\n"]
        self.launch.return_value.wait.return_value = 0

    def test_missing_audio_and_failed_inspection_cannot_report_success(self):
        with self.assertRaises(FileNotFoundError):
            ace.main()
        info = ace.read_json(self.out / "run-info.json")
        self.assertEqual((info["status"], info["failed_stage"], info["returncode"]), ("failed", "inspection", 0))

    def test_failed_checks_preserve_report(self):
        with patch("inspect_audio.inspect_audio", return_value={"technical_pass": False}):
            with self.assertRaisesRegex(ValueError, "technical checks failed"):
                ace.main()
        self.assertEqual(ace.read_json(self.out / "run-info.json")["status"], "failed")
        self.assertFalse(ace.read_json(self.out / "quality-check.json")["technical_pass"])

    def test_native_error_is_distinct_from_inspection_failure(self):
        self.launch.return_value.wait.return_value = 4
        with self.assertRaisesRegex(ValueError, "exited with 4"):
            ace.main()
        info = ace.read_json(self.out / "run-info.json")
        self.assertEqual((info["status"], info["failed_stage"], info["returncode"]), ("failed", "generation", 4))

    def test_success_only_after_verification(self):
        self.out.mkdir()
        def verify(path):
            self.assertEqual(path, self.out / "audio.wav")
            self.assertFalse((self.out / "run-info.json").exists())
            return {"technical_pass": True}
        with patch("inspect_audio.inspect_audio", side_effect=verify):
            ace.main()
        info = ace.read_json(self.out / "run-info.json")
        self.assertEqual(info["status"], "complete")
        self.assertIsNone(info["failed_stage"])
        self.assertTrue(ace.read_json(self.out / "quality-check.json")["technical_pass"])

    def test_output_becoming_occupied_during_preflight(self):
        self.out.mkdir()
        audio = self.out / "audio.wav"
        self.check.side_effect = lambda *a, **k: audio.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError, "not empty"):
            ace.main()
        self.launch.assert_not_called()
        self.assertEqual(list(self.out.iterdir()), [audio])
        self.assertEqual(audio.read_bytes(), b"previous")

    def test_competing_runtime_cannot_overwrite_request(self):
        self.out.mkdir()
        request = self.out / "request-input.json"
        def race(path):
            self.assertEqual(path, self.out)
            request.write_bytes(b"other take")
            return iter(())
        with patch.object(Path, "iterdir", race), self.assertRaises(FileExistsError):
            ace.main()
        self.launch.assert_not_called()
        self.assertEqual(request.read_bytes(), b"other take")


if __name__ == "__main__":
    unittest.main()
