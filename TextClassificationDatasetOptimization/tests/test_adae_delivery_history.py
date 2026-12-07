import json
import tempfile
import unittest
from pathlib import Path
import zipfile

from taxonomy_review import adae_delivery_history as d, adae_history as h
from test_adae_history import row, report


def receipt(n,c):
    return {"SchemaVersion":1,"Scope":d.SCOPE,"TotalTxt":n+c,"SourceTxt":n+c,
            "NativeAccepted":n,"CompatibilityAccepted":c,"RejectedSourceTxt":0,"AncillaryTxt":0,
            "NativeAcceptancePct":0,"PostCompatibilityAcceptancePct":100,"BatchExecutable":True}


class DeliveryHistoryTests(unittest.TestCase):
    def test_weighted_and_missing_not_zero(self):
        a=d.parse_delivery(json.dumps(receipt(1,0)).encode())
        b=d.parse_delivery(json.dumps(receipt(0,3)).encode())
        r=d.aggregate_delivery([a,b,None])
        self.assertEqual(r["NativeAcceptancePct"],25)
        self.assertEqual(r["PostCompatibilityAcceptancePct"],100)
        self.assertEqual(r["StatusCounts"],{"REPORTED":2,"UNRECORDED":1})

    def test_archive_optional_invalid_does_not_destroy_existing_kpi(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"raw.zip"
            for raw,expected in [(json.dumps(receipt(1,2)),"REPORTED"),("invalid","INVALID")]:
                with zipfile.ZipFile(p,"w") as zf:
                    zf.writestr("抓取結果.csv",report([row()]))
                    zf.writestr(d.NAME,raw)
                before=p.read_bytes()
                r=h.read_archived_report(p,{"archives":0,"bytes":0})
                self.assertEqual(r["Status"],"REPORT_AVAILABLE")
                self.assertEqual(r["DeliveryEvaluation"]["Status"],expected)
                self.assertEqual(p.read_bytes(),before)

    def test_bad_counters_rejected(self):
        for patch in ({"NativeAccepted":True},{"SourceTxt":99},{"BatchExecutable":False}):
            with self.assertRaises(ValueError):
                d.parse_delivery(json.dumps({**receipt(1,2),**patch}).encode())


    def test_existing_kpi_exports_distinguish_reported_and_missing(self):
        import csv
        import io
        from taxonomy_review import kpi_report
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for date,has_receipt in (("20261205",True),("20261206",False)):
                folder=root/"Domain"/"Topic"/date
                folder.mkdir(parents=True)
                with zipfile.ZipFile(folder/"2. raw.zip","w") as zf:
                    zf.writestr("抓取結果.csv",report([row()]))
                    if has_receipt:
                        zf.writestr(d.NAME,json.dumps(receipt(1,3)))
            result=kpi_report.build_kpi_report(root,base_tree=None,base_class=None)
            summary=kpi_report._delivery_summary(result)
            self.assertIn("原始解析接受率 25.00%",summary)
            self.assertIn("相容後解析接受率 100.00%",summary)
            self.assertIn("無紀錄 1",summary)
            self.assertIn("Stage1 交付解析效益",kpi_report.render_kpi_markdown(result))
            self.assertIn("Stage1 交付解析效益",kpi_report.render_kpi_html(result))
            rows=list(csv.DictReader(io.StringIO(kpi_report.render_kpi_csv(result).decode("utf-8-sig"))))
            by={r["交付評估紀錄狀態"]:r for r in rows}
            self.assertEqual(by["REPORTED"]["原始解析接受率(%)"],"25.0")
            self.assertEqual(by["UNRECORDED"]["原始解析接受率(%)"],"")
