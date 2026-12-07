import tempfile
import json
import os
import sys
import zipfile
from pathlib import Path
import unittest
from unittest.mock import patch
from adae_launcher_gui import prepare_run, start_scraper, observation_args
from adae_delivery_eval import RECEIPT_NAME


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

    def test_redirected_child_utf8_with_incompatible_parent_encoding(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "child.log"
            with patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252:strict", "PYTHONUTF8": "0"}):
                with log.open("wb") as handle:
                    child = start_scraper([sys.executable, "-c", "print(chr(20013)+chr(25991))"], handle)
                    self.assertEqual(child.wait(timeout=30), 0)
                self.assertEqual(os.environ["PYTHONIOENCODING"], "cp1252:strict")
            self.assertEqual(log.read_text(encoding="utf-8").strip(), "中文")

    def test_actual_scraper_dry_run_redirected_utf8(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "中文來源.zip"
            record = ("#T#[Data Centers]\n"
                      "來源標題（原文）：測試文章\n"
                      "原文／索引連結：https://example.invalid/article\n")
            with zipfile.ZipFile(source, "w") as zf:
                zf.writestr("source.txt", record)
            command, root, output = prepare_run(source, "reuse-only", dry=True)
            log = root / "launcher.log"
            with patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252:strict", "PYTHONUTF8": "0"}):
                with log.open("wb") as handle:
                    child = start_scraper(command, handle)
                    rc = child.wait(timeout=60)
            text = log.read_text(encoding="utf-8")
            self.assertEqual(rc, 0, text)
            self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in text), text)
            self.assertNotIn("UnicodeEncodeError", text)
            self.assertFalse(output.exists())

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

    def test_optional_observation_validation_before_output_creation(self):
        self.assertEqual(observation_args(), [])
        self.assertEqual(observation_args({"service": "  ", "model": ""}), [])
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "source.zip"
            source.touch()
            before = set(Path(td).iterdir())
            for values in ({"service": "ChatGPT"}, {"model": "Neon"},
                           {"service": "ChatGPT", "model": "GPT", "quota": "3"},
                           {"service": "ChatGPT", "model": "GPT", "elapsed": "NaN"}):
                with self.subTest(values=values), self.assertRaises(ValueError):
                    prepare_run(source, "reuse-only", observation=values)
                self.assertEqual(set(Path(td).iterdir()), before)

    def test_observation_reaches_actual_dry_run_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "source.zip"
            with zipfile.ZipFile(source, "w") as zf:
                zf.writestr("source.txt", "#T#[Data Centers]\n來源標題（原文）：測試文章\n原文／索引連結：https://example.invalid/article\n")
            original = source.read_bytes()
            values = {"service": " Antigravity ", "model": "Neon High",
                      "reasoning": "High", "elapsed": "420", "quota": "0", "unit": "credits"}
            for observation in (None, values):
                command, root, output = prepare_run(source, "reuse-only", dry=True,
                                                    observation=observation)
                with (root / "launcher.log").open("wb") as handle:
                    child = start_scraper(command, handle)
                    rc = child.wait(timeout=60)
                self.assertEqual(rc, 0, (root / "launcher.log").read_text(encoding="utf-8"))
                receipt = json.loads((root / "logs" / RECEIPT_NAME).read_text(encoding="utf-8"))
                if observation is None:
                    self.assertEqual(receipt["SchemaVersion"], 1)
                    self.assertNotIn("AIObservation", receipt)
                else:
                    self.assertEqual(receipt["SchemaVersion"], 2)
                    self.assertEqual(receipt["AIObservation"]["AIService"], "Antigravity")
                    self.assertEqual(receipt["AIObservation"]["Model"], "Neon High")
                    self.assertEqual(receipt["AIObservation"]["Reasoning"], "High")
                    self.assertEqual(receipt["AIObservation"]["ElapsedSeconds"], "420")
                    self.assertEqual(receipt["AIObservation"]["QuotaConsumed"], "0")
                    self.assertEqual(receipt["AIObservation"]["QuotaUnit"], "credits")
                self.assertFalse(output.exists())
                self.assertEqual(source.read_bytes(), original)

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
