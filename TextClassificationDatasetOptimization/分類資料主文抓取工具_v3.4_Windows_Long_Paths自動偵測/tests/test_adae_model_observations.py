import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import sys
from adae_delivery_eval import run_observation, RECEIPT_NAME
from test_adae_stage1_compat import archive
import scrape_articles as scraper


class ObservationTests(unittest.TestCase):
    def test_optional_and_validation(self):
        self.assertIsNone(run_observation())
        r=run_observation("Antigravity","Gemini Carbon","Low","3060","20","credits")
        self.assertEqual(r["ElapsedSeconds"],"3060")
        self.assertNotIn("Stage3QualifiedDocuments",r)
        for args in [(None,"Carbon"),("Gemini",None),("Gemini","Carbon",None,None,"2",None),
                     ("Gemini","Carbon",None,"NaN"),("Gemini","Carbon","<bad>")]:
            with self.assertRaises(ValueError):
                run_observation(*args)

    def test_real_stage2_dry_run_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            source=p/"source.zip"
            archive(source)
            before=source.read_bytes()
            args=["scrape_articles.py","--input-zip",str(source),"--output-dir",str(p/"out"),
                  "--output-zip",str(p/"raw.zip"),"--log-dir",str(p/"logs"),"--dry-run",
                  "--body-mode","reuse-only","--ai-service","Antigravity","--ai-model","Gemini Carbon",
                  "--ai-reasoning","Low","--ai-elapsed-seconds","3060","--ai-quota","20","--ai-quota-unit","credits"]
            with patch.object(sys,"argv",args), patch.object(scraper,"fetch_one",side_effect=AssertionError("network")), \
                    patch.object(scraper,"fetch_index_one",side_effect=AssertionError("network")):
                self.assertEqual(scraper.main(),0)
            receipt=json.loads((p/"logs"/RECEIPT_NAME).read_text(encoding="utf-8"))
            self.assertEqual(receipt["SchemaVersion"],2)
            self.assertEqual(receipt["AIObservation"]["Reasoning"],"Low")
            self.assertEqual(receipt["NativeAccepted"],0)
            self.assertEqual(source.read_bytes(),before)
            self.assertFalse((p/"raw.zip").exists())
