"""Run the real Stage 2 CLI and ATEI audit on synthetic ZIPs, without network."""
import csv
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from adae_launcher_gui import prepare_run, start_scraper

# Both source trees are present in the integration workflow sparse checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taxonomy_review.adae_provenance_audit import audit_stage2
from taxonomy_review.task_zip_plan import verify_three_stage
from taxonomy_review.task_pairing import assess_pairing
from taxonomy_review.task_gui import attach_adae_preview, adae_preview_text

BODY = "Synthetic cooling and water resource test paragraph. " * 20
URL = "https://example.invalid/article"


def record(label, url, *, available=True):
    state = "RETRIEVED_RAW" if available else "VERIFIED_ONLY"
    retrieved = "是" if available else "否"
    return (f"#T#[{label}]\n格式版本：ADAE-1.0\nAI服務：Antigravity\n"
            f"記錄類型：單篇來源\n來源標題（原文）：測試文章\n"
            f"原文／索引連結：{url}\n正文取得：{retrieved}\n正文狀態：{state}\n"
            f"<<<BODY_START>>>\n{BODY if available else ''}\n<<<BODY_END>>>\n"
            "<<<SUMMARY_START>>>\nAI SUMMARY ONLY\n<<<SUMMARY_END>>>\n")


class IntegrationTests(unittest.TestCase):
    def test_actual_stage2_output_and_three_stage_readonly_audit(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "中文來源.zip"
            with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("新增邊.csv", "#母類別,子類別,日期,關係,備註\n")
                for i, (label, url, available) in enumerate((
                    ("Data Centers", URL, True), ("Water Demand", URL, True),
                    ("Data Centers", URL + "/missing", False),
                )):
                    zf.writestr(f"links/#T#[{label}]/source{i}.txt", record(label, url, available=available))
            command, run_root, raw = prepare_run(source, "reuse-only")
            log = run_root / "launcher.log"
            before_source = source.read_bytes()
            with patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252:strict", "PYTHONUTF8": "0"}):
                with log.open("wb") as handle:
                    child = start_scraper(command, handle)
                    try:
                        rc = child.wait(timeout=60)
                    finally:
                        if child.poll() is None:
                            child.kill()
                            child.wait()
            self.assertEqual(rc, 0, log.read_text(encoding="utf-8"))
            self.assertTrue(raw.is_file())
            self.assertEqual(source.read_bytes(), before_source)
            receipt = audit_stage2(source, raw)
            self.assertEqual(receipt["Status"], "BYTE_HASHES_MATCH", receipt)
            self.assertEqual(receipt["ReportedUniqueUrls"], 2)
            self.assertEqual(receipt["ReportedReusedUrls"], 1)
            self.assertEqual(receipt["ReportedNotFetchedUrls"], 1)
            self.assertEqual(receipt["OutputBodyFiles"], 2)

            # Synthetic Stage 3 fixture, NOT an AI semantic-cleaning run.
            clean = root / (raw.stem + "_Cleaned.zip")
            with zipfile.ZipFile(raw) as z, zipfile.ZipFile(clean, "w", compression=zipfile.ZIP_DEFLATED) as out:
                buf = io.StringIO(newline="")
                writer = csv.writer(buf)
                writer.writerow(("原始類別目錄", "原始檔名", "處理動作", "輸出類別目錄",
                                 "輸出檔名", "是否切割", "切割片段編號", "是否移動類別"))
                for name in z.namelist():
                    if name.startswith("#T#[") and name.endswith(".txt"):
                        data = z.read(name)
                        self.assertNotIn(b"AI SUMMARY ONLY", data)
                        self.assertEqual(data, (BODY.strip()+"\n").encode("utf-8"))
                        directory, filename = name.split("/")
                        writer.writerow((directory, filename, "保留原文", directory, filename, "否", "", "否"))
                        out.writestr(name, data)
                    elif name in ("抓取摘要.txt", "抓取結果.csv", "索引展開結果.csv"):
                        out.writestr(name, z.read(name))
                out.writestr("文本清校處理紀錄.csv", buf.getvalue().encode("utf-8-sig"))
            snapshots = [p.read_bytes() for p in (source, raw, clean)]
            archive, _ = verify_three_stage(source, raw, clean)
            self.assertTrue(archive["PayloadIntegrityVerified"])
            self.assertEqual(archive["CleaningCoverage"]["Issues"], [])
            pairing = assess_pairing(archive, source, raw, clean)
            self.assertEqual(pairing["Status"], "CORROBORATED_NOT_VERIFIED")
            gui = {"Archive": archive}
            attach_adae_preview(gui, (source, raw, clean))
            self.assertEqual(gui["ADAEProvenancePreview"]["Status"], "BYTE_HASHES_MATCH")
            self.assertIn("50.0%", adae_preview_text(gui))
            self.assertFalse(gui["ADAEProvenancePreview"]["Approved"])
            self.assertEqual(snapshots, [p.read_bytes() for p in (source, raw, clean)])


if __name__ == "__main__":
    unittest.main()
