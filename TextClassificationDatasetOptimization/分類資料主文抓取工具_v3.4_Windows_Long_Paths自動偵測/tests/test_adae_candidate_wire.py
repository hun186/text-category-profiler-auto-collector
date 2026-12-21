"""Real Stage2 ZIP -> history parser, with synthetic HTTP and renderer only."""
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import zipfile

import requests
import scrape_articles as scraper
from adae_offline_render import RenderOutcome
from test_adae_body_contract import framed, HEADER, BODY
from test_adae_body_quality import MIXED

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taxonomy_review.adae_history import read_archived_report, aggregate
from taxonomy_review.adae_provenance_audit import audit_stage2

BASE = "https://example.org/article"
ARTICLE = "Synthetic public cooling and energy report describes the power and water requirements. " * 20


def response(url):
    r = requests.Response()
    r.status_code = 200
    r.url = url
    r.encoding = "utf-8"
    r.headers["Content-Type"] = "text/html; charset=utf-8"
    if url.endswith("/static"):
        data = json.dumps({"@context":"https://schema.org","@type":"NewsArticle",
                           "url":url,"isAccessibleForFree":True,"articleBody":ARTICLE})
        html = '<html><body><article><p>' + ARTICLE + '</p></article><script type="application/ld+json">' + data + '</script></body></html>'
    else:
        html = "<html><body><p>Loading article</p></body></html>"
    r._content = html.encode("utf-8")
    r._content_consumed = True
    return r


class CandidateWireIntegration(unittest.TestCase):
    def test_real_stage2_zip_and_history_wire(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source, raw = root / "source.zip", root / "raw.zip"
            fixtures = [
                ("static", "", "VERIFIED_ONLY", "否"),
                ("render", "", "VERIFIED_ONLY", "否"),
                ("fallback", MIXED, "RETRIEVED_RAW", "是"),
                ("reuse", BODY, "RETRIEVED_RAW", "是"),
            ]
            with zipfile.ZipFile(source, "w") as zf:
                for suffix, body, state, retrieved in fixtures:
                    header = HEADER.replace(BASE, BASE + "/" + suffix)
                    zf.writestr(suffix + ".txt", framed(body, state, retrieved, header))
                zf.writestr("duplicate.txt", framed("", "VERIFIED_ONLY", "否",
                    HEADER.replace(BASE, BASE + "/static").replace("Data Centers", "Water Demand")))
            before = source.read_bytes()
            session = Mock()
            session.get.side_effect = lambda url, **kwargs: response(url)
            args = ["scrape_articles.py", "--input-zip", str(source), "--output-zip", str(raw),
                    "--output-dir", str(root / "out"), "--log-dir", str(root / "logs"),
                    "--body-mode", "adaptive", "--offline-render", "--workers", "1",
                    "--ai-service", "Antigravity", "--ai-model", "Gemini Carbon",
                    "--ai-reasoning", "Low", "--ai-elapsed-seconds", "120",
                    "--ai-quota", "5", "--ai-quota-unit", "credits"]
            # URLs are synthetic; only transport and browser are stubbed.
            # The actual static extractors, quality gate, CSV/ZIP and history reader execute.
            with patch.object(sys, "argv", args), patch.object(scraper, "get_session", return_value=session), \
                    patch.object(scraper, "robots_allowed", return_value=True), \
                    patch.object(scraper, "domain_wait"), \
                    patch.object(scraper, "fetch_index_one", side_effect=AssertionError("index network")), \
                    patch.object(scraper, "render_offline", side_effect=[
                        RenderOutcome(reason="RENDER_UNAVAILABLE"),
                        RenderOutcome((ARTICLE,), "RENDERED")]) as render:
                self.assertEqual(scraper.main(), 0)
            self.assertEqual(session.get.call_count, 3)
            self.assertEqual(render.call_count, 2)
            self.assertEqual(source.read_bytes(), before)
            with zipfile.ZipFile(raw) as zf:
                self.assertIsNone(zf.testzip())
                rows = list(csv.DictReader(io.StringIO(zf.read("抓取結果.csv").decode("utf-8-sig"))))
            by = {r["原文連結"].rsplit("/",1)[-1]:r for r in rows}
            self.assertEqual(len(rows), 5)
            self.assertEqual(by["render"]["擷取方法"], "playwright-offline")
            self.assertEqual(by["render"]["離線渲染決策"], "RENDER_BETTER")
            self.assertEqual(by["fallback"]["正文取得方式"], "Stage1Reuse")
            self.assertEqual(by["fallback"]["離線渲染決策"], "RENDER_UNAVAILABLE")
            self.assertEqual(by["reuse"]["靜態引擎試驗JSON"], "")
            for key in ("static", "render", "fallback"):
                self.assertEqual(len(json.loads(by[key]["靜態引擎試驗JSON"])["trials"]), 4)
            archived_before = raw.read_bytes()
            h = read_archived_report(raw, {"archives":0,"bytes":0})
            self.assertEqual(h["Status"], "REPORT_AVAILABLE", h)
            self.assertEqual(h["EngineTrialHistory"]["ReceiptStatusCounts"], {"MISSING":1,"VALID":3})
            for t in h["EngineTrialHistory"]["ByDomainAndEngine"]:
                self.assertEqual(t["ReportedTrials"], 3)
            self.assertEqual(h["DeliveryEvaluation"]["NativeAccepted"], 5)
            self.assertEqual(h["DeliveryEvaluation"]["AIObservation"]["Model"], "Gemini Carbon")
            combined = aggregate([{"Month":"2026-12","ADAEHistory":h}])
            models = combined["DeliveryEvaluation"]["ModelObservations"]["ByModel"]
            self.assertEqual(len(models), 1)
            self.assertEqual(models[0]["QuotaByUnit"], [{"Unit":"credits","ReportedTasks":1,"Total":"5",
                                                       "NativeAccepted":5,"NativeAcceptedPerUnit":"1.00"}])
            self.assertEqual(models[0]["TimedNativeAccepted"], 5)
            self.assertEqual(models[0]["NativeAcceptedPerMinute"], "2.50")
            self.assertEqual(models[0]["NativeAcceptancePct"], 100)
            self.assertEqual(combined["EngineTrialHistory"]["ReceiptStatusCounts"], {"MISSING":1,"VALID":3})
            self.assertEqual(audit_stage2(source,raw)["Status"], "BYTE_HASHES_MATCH")
            self.assertEqual(raw.read_bytes(), archived_before)


if __name__ == "__main__":
    unittest.main()
