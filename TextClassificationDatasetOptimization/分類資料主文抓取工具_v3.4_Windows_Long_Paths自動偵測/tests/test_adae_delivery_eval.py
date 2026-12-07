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


    def test_rejected_legacy_metadata_label_counts_in_denominator(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"legacy.zip"
            valid="Record title\n#T#[Data Centers]\n原文標題：Example\n原文連結：https://example.org/a\n"
            missing="Record title\n#T#[Data Centers]\n原文標題：Missing URL\n"
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr("good.txt",valid)
                zf.writestr("missing.txt",missing)
                zf.writestr("body-not-source.txt","Ordinary notes\n正文：\n#T#[Data Centers]\n")
                zf.writestr("summary-not-source.txt","Ordinary notes\n中文分類摘要：\n#T#[Data Centers]\n")
            result=evaluate_source(path,scraper.read_entries)
            self.assertEqual(result["Status"],"MEASURED")
            self.assertEqual(result["SourceTxt"],2)
            self.assertEqual(result["AncillaryTxt"],2)
            self.assertEqual(result["RejectedSourceTxt"],1)
            self.assertEqual(result["NativeAcceptancePct"],50)
            self.assertEqual(result["PostCompatibilityAcceptancePct"],50)

    def test_legacy_crlf_header_rejected_source_count(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"legacy.zip"
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr("good.txt","Intro\r\n#T#[Data Centers]\r\n原文標題：Example\r\n原文連結：https://example.org/a\r\n")
                zf.writestr("missing.txt","Intro\r\n#T#[Data Centers]\r\n原文標題：Missing URL\r\n")
            result=evaluate_source(path,scraper.read_entries)
            self.assertEqual(result["SourceTxt"],2)
            self.assertEqual(result["NativeAcceptancePct"],50)
