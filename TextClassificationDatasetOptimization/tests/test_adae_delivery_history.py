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


    def test_models_group_by_service_model_reasoning_and_unit(self):
        def observed(n,c,service,model,level,seconds,quota,unit):
            v=receipt(n,c)
            v.update(SchemaVersion=2,AIObservation={"Scope":"OPERATOR_REPORTED_STAGE1_NOT_VERIFIED",
                "AIService":service,"Model":model,"Reasoning":level,"ElapsedSeconds":seconds,
                "QuotaConsumed":quota,"QuotaUnit":unit})
            return d.parse_delivery(json.dumps(v).encode())
        items=[observed(0,3,"Antigravity","Carbon","Low","60","20","credits"),
               observed(1,0,"Antigravity","Carbon","Low",None,"5","credits"),
               observed(1,1,"Antigravity","Carbon","Low","30","2","percent"),
               observed(2,0,"Antigravity","Carbon","High","100","8","credits"),
               observed(1,0,"Other","Carbon","Low",None,"3","credits"),
               d.parse_delivery(json.dumps(receipt(1,0)).encode())]
        r=d.aggregate_delivery(items)["ModelObservations"]
        self.assertEqual(r["StatusCounts"],{"REPORTED":5,"UNRECORDED":1})
        self.assertEqual(len(r["ByModel"]),3)
        low=next(x for x in r["ByModel"] if x["AIService"]=="Antigravity" and x["Reasoning"]=="Low")
        self.assertEqual(low["NativeAcceptancePct"],33.33)
        self.assertEqual(low["ElapsedReportedTasks"],2)
        self.assertEqual(low["ElapsedSecondsTotal"],"90")
        self.assertEqual(low["TimedNativeAccepted"],1)
        self.assertEqual(low["NativeAcceptedPerMinute"],"0.67")
        self.assertEqual(low["QuotaByUnit"],[{"Unit":"credits","ReportedTasks":2,"Total":"25",
                                               "NativeAccepted":1,"NativeAcceptedPerUnit":"0.04"},
                                              {"Unit":"percent","ReportedTasks":1,"Total":"2",
                                               "NativeAccepted":1,"NativeAcceptedPerUnit":"0.50"}])
        self.assertNotIn("QuotaPerQualifiedDocument",low)

    def test_invalid_optional_model_preserves_delivery(self):
        v=receipt(1,2)
        v.update(SchemaVersion=2,AIObservation={"invalid":"data"})
        result=d.parse_delivery(json.dumps(v).encode())
        self.assertEqual(result["Status"],"REPORTED")
        self.assertEqual(result["AIObservationStatus"],"INVALID")
        self.assertEqual(d.aggregate_delivery([result])["NativeAccepted"],1)

    def test_model_views_use_archived_paired_data_and_keep_zero_distinct(self):
        from taxonomy_review import kpi_report as k
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            inputs=[("20261201",1,"60","0","credits"),
                    ("20261202",4,None,None,None),
                    ("20261203",2,"0","2","USD")]
            originals={}
            for date,n,seconds,quota,unit in inputs:
                folder=root/"Domain"/"Topic"/date
                folder.mkdir(parents=True)
                raw=folder/"2. raw.zip"
                v=receipt(n,0)
                v.update(SchemaVersion=2,AIObservation={
                    "Scope":"OPERATOR_REPORTED_STAGE1_NOT_VERIFIED","AIService":"Antigravity",
                    "Model":"Neon High","Reasoning":"High","ElapsedSeconds":seconds,
                    "QuotaConsumed":quota,"QuotaUnit":unit})
                with zipfile.ZipFile(raw,"w") as zf:
                    zf.writestr("抓取結果.csv",report([row()]))
                    zf.writestr(d.NAME,json.dumps(v))
                originals[raw]=raw.read_bytes()
            result=k.build_kpi_report(root,base_tree=None,base_class=None)
            note,tables=k._model_comparison(result)
            model=tables[0][2][0]
            self.assertEqual(model[3:7],(3,7,7,0))
            self.assertEqual(model[-4:],(2,"60",3,"3.00"))
            resources={r[3]:r[4:] for r in tables[1][2]}
            self.assertEqual(resources["credits"],("1/3","0",1,"無資料"))
            self.assertEqual(resources["USD"],("1/3","2",2,"1.00"))
            for rendered in (k.render_kpi_markdown(result),k.render_kpi_html(result)):
                self.assertIn("AI 模型交付效益",rendered)
                self.assertIn("Neon High",rendered)
                self.assertIn("直接接受／分鐘",rendered)
                self.assertIn("無資料",rendered)
                self.assertIn("不提供跨服務成本排名",rendered)
            self.assertEqual(k._model_comparison({})[1][0][2],[])
            self.assertEqual({raw:raw.read_bytes() for raw in originals},originals)

    def test_v15_optional_history_weighted_coverage_and_invalid(self):
        from taxonomy_review import kpi_report as k
        def v15(s,g,status="NONCONFORMING_ROWS"):
            return {"Scope":d.V15_SCOPE,"Status":status,"HeaderStatus":"PASS",
                    "SourceTxt":s,"ManifestRows":s,"CompliantSourceTxt":g,
                    "ContractCompliancePct":round(100*g/s,2),
                    "Issues":{} if status=="PASS" else {"CSV_TXT_MISMATCH":s-g}}
        def item(n,c,contract):
            v=receipt(n,c)
            v.update(SchemaVersion=3,AIObservation={"Scope":"OPERATOR_REPORTED_STAGE1_NOT_VERIFIED",
                "AIService":"ChatGPT","Model":"GPT","Reasoning":"High","ElapsedSeconds":None,
                "QuotaConsumed":None,"QuotaUnit":None},V15Contract=contract)
            return d.parse_delivery(json.dumps(v).encode())
        legacy=d.parse_delivery(json.dumps(receipt(2,0)).encode())
        a=item(1,0,v15(1,1,"PASS"))
        b=item(0,3,v15(3,1))
        invalid=item(1,0,{**v15(1,1,"PASS"),"CompliantSourceTxt":2})
        result=d.aggregate_delivery([legacy,a,b,invalid])
        self.assertEqual(result["NativeAccepted"],4)
        self.assertEqual(result["V15Contract"]["StatusCounts"],
                         {"PASS":1,"NONCONFORMING_ROWS":1,"INVALID":1,"UNRECORDED":1})
        self.assertEqual(result["V15Contract"]["ContractCompliancePct"],50)
        self.assertEqual(result["V15Contract"]["MeasuredSourceTxt"],4)
        self.assertEqual(invalid["Status"],"REPORTED")
        model=result["ModelObservations"]["ByModel"][0]
        self.assertEqual(model["V15Contract"]["ContractCompliancePct"],50)
        note,tables=k._model_comparison({"ADAEHistory":{"DeliveryEvaluation":result}})
        self.assertEqual(tables[2][0],"AI 模型 V15 契約")
        self.assertEqual(tables[2][2][0][-3],"50.00%")
        self.assertEqual(tables[2][2][0][-1],"50.00%")

    def test_v15_package_rate_includes_header_failure_but_not_unknown(self):
        header={"Scope":d.V15_SCOPE,"Status":"NONCONFORMING_HEADER","HeaderStatus":"FAIL",
                "SourceTxt":2,"ManifestRows":None,"CompliantSourceTxt":None,
                "ContractCompliancePct":None,"Issues":{"HEADER":1}}
        good={"Scope":d.V15_SCOPE,"Status":"PASS","HeaderStatus":"PASS",
              "SourceTxt":3,"ManifestRows":3,"CompliantSourceTxt":3,
              "ContractCompliancePct":100,"Issues":{}}
        items=[{"V15ContractStatus":"REPORTED","V15Contract":d.validate_v15(header,2)},
               {"V15ContractStatus":"REPORTED","V15Contract":d.validate_v15(good,3)},
               {"V15ContractStatus":"INVALID"},{}]
        r=d.aggregate_contract(items)
        self.assertEqual(r["PackageCompliancePct"],50)
        self.assertEqual(r["DeterminatePackageTasks"],2)
        self.assertEqual(r["ContractCompliancePct"],100)
        self.assertEqual(r["MeasuredSourceTxt"],3)
        self.assertIsNone(d.aggregate_contract([{}])["PackageCompliancePct"])
