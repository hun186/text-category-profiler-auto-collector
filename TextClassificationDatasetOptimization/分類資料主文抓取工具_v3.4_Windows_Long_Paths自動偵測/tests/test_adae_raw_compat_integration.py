"""Raw Stage1 compatibility through actual Stage2 ZIP and downstream read-only plan."""
import csv
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

import scrape_articles as scraper
from test_adae_stage1_compat import archive, A, B

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taxonomy_review.task_zip_plan import plan_three_stage
from taxonomy_review.adae_provenance_audit import audit_stage2
from taxonomy_review.archive_staging import _stage1_keep
from taxonomy_review.adae_history import read_archived_report


class RawCompatibilityIntegrationTests(unittest.TestCase):
    def test_raw_zip_produces_standard_stage2_and_excludes_source_subtrees(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            source, raw, cleaned = root/"source.zip",root/"raw.zip",root/"clean.zip"
            archive(source)
            with zipfile.ZipFile(source,"a") as zf:
                zf.writestr("新增邊.csv","#母類別,子類別,日期,關係,備註\n")
            before=source.read_bytes()
            args=["scrape_articles.py","--input-zip",str(source),"--output-zip",str(raw),
                  "--output-dir",str(root/"out"),"--log-dir",str(root/"log"),
                  "--body-mode","reuse-only","--min-chars","10",
                  "--ai-service","Antigravity","--ai-model","Gemini Carbon","--ai-reasoning","Low"]
            with patch.object(sys,"argv",args), \
                    patch.object(scraper,"fetch_one",side_effect=AssertionError("network")), \
                    patch.object(scraper,"fetch_index_one",side_effect=AssertionError("network")):
                self.assertEqual(scraper.main(),0)
            self.assertEqual(source.read_bytes(),before)
            with zipfile.ZipFile(raw) as zf:
                rows=list(csv.DictReader(io.StringIO(zf.read("抓取結果.csv").decode("utf-8-sig"))))
                self.assertEqual(len(rows),2)
                by={r["正文取得方式"]:r for r in rows}
                self.assertEqual(by["Stage1Reuse"]["重用來源元素據檔"],A)
                self.assertEqual(by["NotFetched"]["正文決策"],"ACCESS_RESTRICTED")
                texts=[n for n in zf.namelist() if n.startswith("#T#[")]
                self.assertEqual(len(texts),1)
                self.assertTrue(texts[0].startswith("#T#[Data Centers]/"))
                # Synthetic Stage3 fixture, not actual AI cleaning.
                with zipfile.ZipFile(cleaned,"w") as out:
                    out.writestr(texts[0],zf.read(texts[0]))
                    out.writestr("文本清校處理紀錄.csv","fixture")
            self.assertEqual(audit_stage2(source,raw)["Status"],"BYTE_HASHES_MATCH")
            history=read_archived_report(raw,{"archives":0,"bytes":0})
            self.assertEqual(history["DeliveryEvaluation"]["CompatibilityAccepted"],2)
            self.assertEqual(history["DeliveryEvaluation"]["NativeAccepted"],0)
            self.assertEqual(history["DeliveryEvaluation"]["AIObservation"]["Reasoning"],"Low")
            self.assertEqual(history["EngineTrialHistory"]["ReceiptStatusCounts"],{"MISSING":2})
            plan=plan_three_stage(source,raw,cleaned)
            self.assertIn(A,plan["Stage1"]["ExcludeFiles"])
            self.assertIn(B,plan["Stage1"]["ExcludeFiles"])
            self.assertFalse(_stage1_keep(tuple(A.split("/"))))
            self.assertEqual(plan["Stage3"]["Labels"],["Data Centers"])
            self.assertEqual(source.read_bytes(),before)
