import tempfile
import unittest
from pathlib import Path
import zipfile

from adae_delivery_eval import evaluate_source, cost_metrics
from test_adae_body_contract import framed
from test_adae_stage1_compat import archive
import scrape_articles as scraper


class DeliveryEvaluationTests(unittest.TestCase):
    def test_raw_compatibility_not_native_credit(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"raw.zip"
            archive(path)
            before=path.read_bytes()
            r=evaluate_source(path,scraper.read_entries)
            self.assertEqual(r["Status"],"MEASURED")
            self.assertEqual(r["NativeAccepted"],0)
            self.assertEqual(r["CompatibilityAccepted"],2)
            self.assertEqual(r["PostCompatibilityAcceptancePct"],100)
            self.assertEqual(path.read_bytes(),before)

    def test_ancillary_not_denominator(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"native.zip"
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr("source.txt",framed())
                zf.writestr("notes.txt","not a source")
            r=evaluate_source(path,scraper.read_entries)
            self.assertEqual(r["SourceTxt"],1)
            self.assertEqual(r["AncillaryTxt"],1)
            self.assertEqual(r["NativeAcceptancePct"],100)

    def test_blocked_batch_distinct_from_member_acceptance(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"mixed.zip"
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr("good.txt",framed())
                zf.writestr("bad.txt",framed().replace("#T#[Data Centers]","#T#Data Centers",1))
            r=evaluate_source(path,scraper.read_entries)
            self.assertEqual(r["Status"],"BATCH_BLOCKED")
            self.assertFalse(r["BatchExecutable"])
            self.assertEqual(r["NativeAcceptancePct"],50)

    def test_cost_requires_explicit_units_and_denominator(self):
        self.assertEqual(cost_metrics(None,None,None)["Status"],"UNRECORDED")
        self.assertIsNone(cost_metrics("20","credits",None)["QuotaPerQualifiedDocument"])
        self.assertIsNone(cost_metrics("20","credits",0)["QuotaPerQualifiedDocument"])
        self.assertEqual(cost_metrics("20","credits",8,80)["QuotaPerQualifiedDocument"],"2.500000")
        for value in ("NaN","Infinity","-1","1e99999"):
            with self.assertRaises(ValueError):
                cost_metrics(value,"credits",8)
