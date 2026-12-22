"""Runtime configuration precedence without loading a model."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import narrate


class NativeConfigTests(unittest.TestCase):
    def test_prefer_local_file_and_keep_standard_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            standard = root / "narrate.json"
            local = root / "narrate.local.json"
            self.assertEqual(narrate.default_native_config(root), standard)
            standard.touch()
            self.assertEqual(narrate.default_native_config(root), standard)
            local.touch()
            self.assertEqual(narrate.default_native_config(root), local)
            standard.unlink()
            self.assertEqual(narrate.default_native_config(root), local)
