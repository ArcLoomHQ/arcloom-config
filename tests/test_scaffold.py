import tempfile
import unittest
from arcloom_config.scaffold import build_plugin


class Starter(unittest.TestCase):
    def test_never_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = build_plugin(tmp, "demo-notes")
            self.assertTrue((project / "arcloom_demo_notes.py").is_file())
            self.assertIn("Apache License", (project / "LICENSE").read_text(encoding="utf8"))
            with self.assertRaises(FileExistsError):
                build_plugin(tmp, "demo-notes")
            with self.assertRaises(ValueError):
                build_plugin(tmp, "../path")
