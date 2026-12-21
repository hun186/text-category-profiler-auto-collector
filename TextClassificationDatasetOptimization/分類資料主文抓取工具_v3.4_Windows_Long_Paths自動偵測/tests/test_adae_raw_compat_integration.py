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
from adae_launcher_gui import prepare_run

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taxonomy_review.task_zip_plan import plan_three_stage
from taxonomy_review.adae_provenance_audit import audit_stage2
from taxonomy_review.archive_staging import _stage1_keep
from taxonomy_review.adae_history import read_archived_report, aggregate


class RawCompatibilityIntegrationTests(unittest.TestCase):
    def test_raw_zip_produces_standard_stage2_and_excludes_source_subtrees(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            source, cleaned = root/"source.zip",root/"clean.zip"
            archive(source)
            with zipfile.ZipFile(source,"a") as zf:
                zf.writestr("新增邊.csv","#母類別,子類別,日期,關係,備註\n")
            before=source.read_bytes()
            command, run_root, raw = prepare_run(source, "reuse-only", observation={
                "service":"Antigravity","model":"Gemini Carbon","reasoning":"Low",
                "elapsed":"60","quota":"0","unit":"credits"}, evaluate_v15=True)
            self.assertIn("--evaluate-v15",command)
            args=command[2:]+["--min-chars","10"]
            self.assertEqual(raw.parent,run_root)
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
            self.assertEqual(history["DeliveryEvaluation"]["V15Contract"]["Status"],"NONCONFORMING_HEADER")
            self.assertIsNone(history["DeliveryEvaluation"]["V15Contract"]["ContractCompliancePct"])
            self.assertEqual(history["EngineTrialHistory"]["ReceiptStatusCounts"],{"MISSING":2})
            model, = aggregate([{"Month":"2026-12","ADAEHistory":history}])["DeliveryEvaluation"]["ModelObservations"]["ByModel"]
            self.assertEqual(model["NativeAcceptancePct"],0)
            self.assertEqual(model["PostCompatibilityAcceptancePct"],100)
            self.assertEqual(model["NativeAcceptedPerMinute"],"0.00")
            self.assertIsNone(model["QuotaByUnit"][0]["NativeAcceptedPerUnit"])
            plan=plan_three_stage(source,raw,cleaned)
            self.assertIn(A,plan["Stage1"]["ExcludeFiles"])
            self.assertIn(B,plan["Stage1"]["ExcludeFiles"])
            self.assertFalse(_stage1_keep(tuple(A.split("/"))))
            self.assertEqual(plan["Stage3"]["Labels"],["Data Centers"])
            self.assertEqual(source.read_bytes(),before)

    def test_v15_blocked_parser_still_emits_independent_preflight_without_output(self):
        import json
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/"invalid.zip"
            archive(source, conflict=True)
            before=source.read_bytes()
            command, run_root, raw=prepare_run(source,"reuse-only",evaluate_v15=True)
            stdout=io.StringIO()
            with patch.object(sys,"argv",command[2:]), redirect_stdout(stdout), \
                    patch.object(scraper,"fetch_one",side_effect=AssertionError("network")), \
                    patch.object(scraper,"fetch_index_one",side_effect=AssertionError("network")):
                with self.assertRaises(ValueError):
                    scraper.main()
            records=[json.loads(line.split(" ",1)[1]) for line in stdout.getvalue().splitlines()
                     if line.startswith("V15_PREFLIGHT ")]
            self.assertEqual(len(records),1)
            self.assertEqual(records[0]["V15Contract"]["Status"],"NONCONFORMING_HEADER")
            self.assertIsNone(records[0]["V15Contract"]["ContractCompliancePct"])
            self.assertFalse(raw.exists())
            self.assertEqual(list(run_root.iterdir()),[])
            self.assertEqual(source.read_bytes(),before)

    def test_default_run_does_not_evaluate_v15(self):
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/"original.zip"
            archive(source)
            command,_,_=prepare_run(source,"reuse-only",dry=True)
            self.assertNotIn("--evaluate-v15",command)
            with patch.object(sys,"argv",command[2:]), \
                    patch("adae_v15_contract.evaluate_v15",side_effect=AssertionError("unexpected assessment")):
                self.assertEqual(scraper.main(),0)
