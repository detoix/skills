"""Check installation promotion, rollback, and backend validation without network or native builds."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import ace


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "runtime"
        self.root.mkdir()

    def args(self, *, backend="cpu", rebuild=False, build_only=False, gpu_targets=None,
             strix_halo_opt=False, hip_vmm=None, cudnn_conv2d=False, model=None):
        return SimpleNamespace(
            backend=backend, rebuild=rebuild, build_only=build_only, jobs=1,
            gpu_targets=gpu_targets, strix_halo_opt=strix_halo_opt, hip_vmm=hip_vmm,
            cudnn_conv2d=cudnn_conv2d, model=model,
        )

    def existing_installation(self, *, matching=True, backend="cpu", gpu_targets=None):
        (self.root / "bin").mkdir()
        for name in ace.BINARIES:
            ace.binary_path(self.root, name).write_bytes(b"original executable fixture")
        configuration = {
            "installer_version": ace.INSTALLER_VERSION,
            "engine_revision": ace.ENGINE_REV,
            "platform": sys.platform,
            "architecture": ace.platform.machine(),
            "backend": backend,
            "gpu_targets": gpu_targets,
            "strix_halo_opt": False,
            "hip_vmm": None,
            "cudnn_conv2d": False,
            "model_set": "custom",
            "models": ace.FAMILY,
            "runtime_patches": ace.patch_fingerprints(),
        } if matching else {"fixture": "original installation"}
        ace.write_json(self.root / "install.json", configuration)
        return (self.root / "install.json").read_bytes()

    def assert_original_installation(self, metadata):
        for name in ace.BINARIES:
            self.assertEqual(ace.binary_path(self.root, name).read_bytes(), b"original executable fixture")
        self.assertEqual((self.root / "install.json").read_bytes(), metadata)

    @contextmanager
    def mocked_build(self, check_error=None):
        (self.root / "engine").mkdir()
        build_bin = self.root / "build" / "cpu" / "bin"
        build_bin.mkdir(parents=True)
        for name in ace.BINARIES:
            filename = ace.binary_path(self.root, name).name
            (build_bin / filename).write_bytes(b"replacement executable fixture")
        with ExitStack() as stack:
            stack.enter_context(patch.object(ace.shutil, "which", return_value="available-tool"))
            stack.enter_context(patch.object(ace, "run"))
            stack.enter_context(patch.object(ace.subprocess, "check_output", return_value=ace.ENGINE_REV))
            stack.enter_context(patch.object(ace.subprocess, "run", return_value=SimpleNamespace(returncode=0)))
            checked = stack.enter_context(patch.object(ace, "check", side_effect=check_error))
            yield checked

    def test_changed_patch_needs_a_build(self):
        self.existing_installation()
        with patch.object(ace, "patch_fingerprints", return_value={"plan-controls.patch": "changed"}), \
                patch.object(ace.shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "Missing native tools"):
                ace.setup(self.args(build_only=True), self.root)

    def test_patches_apply_once_and_reject_a_different_checkout(self):
        for codes, applied, error in (((0,), 1, None), ((1, 0), 0, None), ((1, 1), 0, ValueError)):
            results = [SimpleNamespace(returncode=code) for code in codes]
            with self.subTest(codes=codes), patch.object(ace.subprocess, "run", side_effect=results), \
                    patch.object(ace, "run") as run:
                if error:
                    with self.assertRaisesRegex(error, "does not match"):
                        ace.apply_patches(self.root)
                else:
                    ace.apply_patches(self.root)
                self.assertEqual(run.call_count, applied)

    def test_full_setup_checks_dependencies_before_promoting_build_only_installation(self):
        metadata = self.existing_installation()
        available = lambda name: None if name == "ffmpeg" else "available-tool"
        with patch.object(ace.shutil, "which", side_effect=available), \
                patch.object(ace, "ensure_models") as models, patch.object(ace, "check") as checked:
            with self.assertRaisesRegex(ValueError, "ffmpeg"):
                ace.setup(self.args(), self.root)
        models.assert_not_called()
        checked.assert_not_called()
        self.assert_original_installation(metadata)

    def test_full_setup_can_reuse_binaries_without_a_build_toolchain(self):
        metadata = self.existing_installation()
        available = lambda name: "available-tool" if name in ("curl", "ffmpeg", "ffprobe") else None
        with patch.object(ace.shutil, "which", side_effect=available), \
                patch.object(ace, "ensure_models", return_value={"name": "ace-music-v1-flash-q8_0.gguf"}) as models, \
                patch.object(ace, "check") as checked, \
                patch.object(ace, "run") as native_commands:
            ace.setup(self.args(), self.root)
        models.assert_called_once_with(self.root, model=None)
        checked.assert_called_once_with(self.root, binaries_only=False, model="ace-music-v1-flash-q8_0.gguf")
        native_commands.assert_not_called()
        self.assert_original_installation(metadata)

    def test_detected_hip_target_reuses_matching_build(self):
        metadata = self.existing_installation(backend="hip", gpu_targets="gfx1151")
        with patch.object(ace, "_detect_hip_targets", return_value="gfx1151") as detect, \
                patch.object(ace, "_resolve_rocm_compilers") as compilers, \
                patch.object(ace.shutil, "which", return_value=None), patch.object(ace, "check") as check:
            ace.setup(self.args(backend="hip", build_only=True), self.root)
        detect.assert_called_once()
        compilers.assert_not_called()
        check.assert_called_once()
        self.assert_original_installation(metadata)

    def test_changed_hip_target_needs_a_build(self):
        self.existing_installation(backend="hip", gpu_targets="gfx1151")
        with patch.object(ace, "_detect_hip_targets", return_value="gfx1100"), \
                patch.object(ace.shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "Missing native tools"):
                ace.setup(self.args(backend="hip", build_only=True), self.root)

    def test_explicit_hip_target_avoids_detection(self):
        self.existing_installation(backend="hip", gpu_targets="gfx1100;gfx1151")
        with patch.object(ace, "_detect_hip_targets") as detect, patch.object(ace, "check") as check:
            ace.setup(self.args(backend="hip", gpu_targets="gfx1151,gfx1100,gfx1100",
                                build_only=True), self.root)
        detect.assert_not_called()
        check.assert_called_once()

    def test_activation_rename_failure_restores_original_binaries(self):
        metadata = self.existing_installation(matching=False)
        original_rename = Path.rename

        def rename(source, destination):
            if source == self.root / ".bin-pending":
                raise PermissionError("injected activation failure")
            return original_rename(source, destination)

        with self.mocked_build() as checked, patch.object(Path, "rename", new=rename):
            with self.assertRaisesRegex(PermissionError, "injected activation failure"):
                ace.setup(self.args(rebuild=True, build_only=True), self.root)
        checked.assert_not_called()
        self.assert_original_installation(metadata)

    def test_binary_check_failure_restores_original_binaries(self):
        metadata = self.existing_installation(matching=False)
        with self.mocked_build(ValueError("injected dependency failure")) as checked:
            with self.assertRaisesRegex(ValueError, "injected dependency failure"):
                ace.setup(self.args(rebuild=True, build_only=True), self.root)
        checked.assert_called_once()
        self.assert_original_installation(metadata)

    def test_successful_activation_updates_metadata_and_binaries(self):
        self.existing_installation(backend="vulkan")
        with self.mocked_build():
            ace.setup(self.args(build_only=True), self.root)
        self.assertEqual(ace.read_json(self.root / "install.json")["backend"], "cpu")
        for name in ace.BINARIES:
            self.assertEqual(ace.binary_path(self.root, name).read_bytes(), b"replacement executable fixture")
        self.assertFalse(list(self.root.glob(".install-*")))

    def test_partial_metadata_write_restores_binaries_and_preserves_metadata(self):
        metadata = self.existing_installation(backend="vulkan")

        def partial_write(path, data):
            Path(path).write_bytes(b"{")
            raise OSError("disk full")

        with self.mocked_build(), patch.object(ace, "write_json", side_effect=partial_write):
            with self.assertRaisesRegex(OSError, "disk full"):
                ace.setup(self.args(build_only=True), self.root)
        self.assert_original_installation(metadata)
        self.assertFalse(list(self.root.glob(".install-*")))

    def test_metadata_replace_failure_on_first_install_leaves_no_active_build(self):
        with self.mocked_build(), patch.object(ace.os, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                ace.setup(self.args(build_only=True), self.root)
        self.assertFalse((self.root / "install.json").exists())
        self.assertFalse((self.root / "bin").exists())
        self.assertFalse(list(self.root.glob(".install-*")))

    def test_backend_specific_setup_flags_are_validated(self):
        with self.assertRaisesRegex(ValueError, "--strix-halo-opt requires --backend hip"):
            ace.setup(self.args(backend="vulkan", strix_halo_opt=True), self.root)
        with self.assertRaisesRegex(ValueError, "--strix-halo-opt requires --gpu-targets gfx1151"):
            ace.setup(self.args(backend="hip", gpu_targets="gfx1100", strix_halo_opt=True), self.root)
        with self.assertRaisesRegex(ValueError, "--cudnn-conv2d requires --backend cuda"):
            ace.setup(self.args(backend="vulkan", cudnn_conv2d=True), self.root)
        with self.assertRaisesRegex(ValueError, "--hip-vmm is only valid with --backend hip"):
            ace.setup(self.args(backend="cpu", hip_vmm="off"), self.root)


if __name__ == "__main__":
    unittest.main()
