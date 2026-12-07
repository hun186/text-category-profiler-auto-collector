"""Stage1 diagnosis; synthetic records only, no source payloads or network."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
import zipfile
import scrape_articles as scraper
from test_adae_body_contract import framed


class InputDiagnosticsTests(unittest.TestCase):
    def read(self, records):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "input.zip"
            with zipfile.ZipFile(path, "w") as zf:
                for name, body in records:
                    zf.writestr(name, body)
            before = path.read_bytes()
            try:
                return scraper.read_entries(path)
            finally:
                self.assertEqual(path.read_bytes(), before)

    def test_unbracketed_labels_have_actionable_counts(self):
        bad = framed().replace("#T#[Data Centers]", "#T#Data Centers", 1)
        with self.assertRaises(ValueError) as ctx:
            self.read([("source1.txt",bad),("source2.txt",bad)])
        message = str(ctx.exception)
        self.assertIn("TXT 總數=2", message)
        self.assertIn("可辨識=0", message)
        self.assertIn("分類標籤疑似缺少中括號=2", message)
        self.assertIn("缺少來源標題=0", message)
        self.assertIn("缺少來源網址=0", message)
        self.assertIn("source1.txt", message)
        self.assertIn("#T#[類別名稱]", message)

    def test_mixed_valid_and_malformed_source_fails_before_partial_run(self):
        bad = framed().replace("#T#[Data Centers]", "#T#Data Centers", 1)
        with self.assertRaisesRegex(ValueError,"可辨識=1"):
            self.read([("good.txt",framed()),("bad.txt",bad)])

    def test_ancillary_text_warns_without_blocking_valid_source(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            entries = self.read([("good.txt",framed()),("notes.txt","ordinary report")])
        self.assertEqual(len(entries),1)
        self.assertIn("TXT 總數=2",output.getvalue())
        self.assertIn("缺少標準分類標籤=1",output.getvalue())

    def test_no_source_reports_missing_fields(self):
        with self.assertRaises(ValueError) as ctx:
            self.read([("notes.txt","ordinary report")])
        self.assertIn("缺少來源標題=1",str(ctx.exception))
        self.assertIn("缺少來源網址=1",str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
