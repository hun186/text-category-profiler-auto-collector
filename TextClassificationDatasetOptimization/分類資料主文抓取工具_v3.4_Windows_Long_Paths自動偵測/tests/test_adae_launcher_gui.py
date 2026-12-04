import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from adae_launcher_gui import prepare_run


class ADAELauncherTests(unittest.TestCase):
    def test_modes_forwarded_without_shell_or_clean_output(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "中文 & 空格.zip"
            source.touch()
            roots = set()
            for mode in ("adaptive", "recrawl", "reuse-only"):
                command, root, output = prepare_run(source, mode, test=True, dry=True)
                self.assertEqual(command[command.index("--input-zip") + 1], str(source.resolve()))
                self.assertEqual(command[command.index("--body-mode") + 1], mode)
                self.assertIn("--test-mode", command)
                self.assertIn("--dry-run", command)
                self.assertNotIn("--clean-output", command)
                self.assertNotIn("--ignore-robots", command)
                self.assertEqual(output.parent, root)
                self.assertTrue(output.name.startswith("Article_Text_Package_TEST_"))
                roots.add(root)
            self.assertEqual(len(roots), 3)
            self.assertTrue(source.exists())

    def test_invalid_source_or_mode_no_directory_created(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "bad.txt"
            source.touch()
            before = set(Path(td).iterdir())
            with self.assertRaises(ValueError):
                prepare_run(source, "adaptive")
            with self.assertRaises(ValueError):
                prepare_run(source, "invalid")
            self.assertEqual(set(Path(td).iterdir()), before)

    def test_independent_runs_never_reuse_output_root(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "valid.zip"
            source.touch()
            _, first, output = prepare_run(source, "adaptive")
            output.write_bytes(b"previous")
            _, second, _ = prepare_run(source, "adaptive")
            self.assertNotEqual(first, second)
            self.assertEqual(output.read_bytes(), b"previous")


if __name__ == "__main__":
    unittest.main()
