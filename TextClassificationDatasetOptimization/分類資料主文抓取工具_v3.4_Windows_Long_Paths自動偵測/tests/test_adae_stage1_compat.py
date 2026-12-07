"""Source compatibility preserves exact labels and original bytes."""
import csv
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
import scrape_articles as scraper
from test_adae_body_contract import framed, BODY, HEADER

LABEL = "Data Centers"
A = "links/#T#Data Centers/a.txt"
B = "links/#T#Data Centers/b.txt"
FIELDS = ("檔案相對路徑","資料類型","實際標註類別","對應底層類別","原文或索引連結","正文取得","正文狀態")


def candidate(state="ACCESS_RESTRICTED"):
    return ("#T#Data Centers\n記錄類型：單篇直接來源候選\n實際標註類別：待正文核驗\n"
            "對應底層類別：Data Centers\n來源標題（原文）：Synthetic\n"
            "原文／索引連結：https://example.org/b\n正文取得：否（原因：" +
            ("HTTP 403" if state == "ACCESS_RESTRICTED" else "timeout") +
            "）\n中文候選分類摘要：\nNOT BODY\n")


def archive(path, *, conflict=False, state="ACCESS_RESTRICTED"):
    text = framed(header=HEADER.replace("#T#[Data Centers]", "#T#Data Centers\n實際標註類別：Data Centers", 1))
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(FIELDS)
    writer.writerow((A,"A","Other" if conflict else LABEL,LABEL,"https://example.org/article","是","RETRIEVED_RAW"))
    writer.writerow((B,"B1","待正文核驗",LABEL,"https://example.org/b","否",state))
    with zipfile.ZipFile(path,"w") as zf:
        zf.writestr(A,text)
        zf.writestr(B,candidate(state))
        zf.writestr("來源清單.csv",buf.getvalue())
    return text


class SourceCompatibilityTests(unittest.TestCase):
    def test_original_member_hash_and_b1_restriction(self):
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.zip"
            original=archive(path)
            before=path.read_bytes()
            entries={e.source_member:e for e in scraper.read_entries(path)}
            self.assertEqual(entries[A].category,LABEL)
            self.assertEqual(entries[A].body_record.body,BODY.strip())
            self.assertEqual(entries[A].source_sha256,hashlib.sha256(original.encode()).hexdigest())
            self.assertEqual(entries[B].body_record.state,"ACCESS_RESTRICTED")
            self.assertFalse(entries[B].body_record.body)
            self.assertEqual(path.read_bytes(),before)

    def test_failure_is_not_promoted_to_body(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.zip"
            archive(path,state="RETRIEVAL_FAILED")
            e=next(e for e in scraper.read_entries(path) if e.source_member==B)
            self.assertEqual(e.body_record.state,"RETRIEVAL_FAILED")
            self.assertEqual(e.body_record.body,"")

    def test_conflicting_manifest_fails_entire_input(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.zip"
            archive(path,conflict=True)
            with self.assertRaisesRegex(ValueError,"相容性核對失敗"):
                scraper.read_entries(path)


    def test_alternative_manifest_columns_and_relative_container_paths(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"input.zip"
            text = candidate().replace("#T#Data Centers", "#T#[Data Centers]", 1).replace(
                "否（原因：HTTP 403）", "否／尚未取得足夠正文")
            buf = io.StringIO(newline="")
            writer = csv.writer(buf)
            writer.writerow(("TXT相對路徑","資料等級","實際標註類別","對應底層類別",
                             "原文／索引連結","正文取得","正文狀態"))
            writer.writerow(("#T#[Data Centers]/b.txt","B1","待正文核驗",LABEL,
                             "https://example.org/b","否","ACCESS_RESTRICTED"))
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr("訓練資料/#T#[Data Centers]/b.txt",text)
                zf.writestr("來源清單.csv",buf.getvalue())
            entry, = scraper.read_entries(path)
            self.assertEqual(entry.body_record.state,"ACCESS_RESTRICTED")

    def test_ambiguous_relative_source_paths_fail(self):
        from adae_stage1_compat import load_source_manifest
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.zip"
            buf=io.StringIO(newline="")
            writer=csv.writer(buf)
            writer.writerow(FIELDS)
            writer.writerow(("#T#Data Centers/b.txt","B1","待正文核驗",LABEL,
                             "https://example.org/b","否","ACCESS_RESTRICTED"))
            with zipfile.ZipFile(path,"w") as zf:
                for prefix in ("first","second"):
                    zf.writestr(prefix+"/#T#Data Centers/b.txt",candidate())
                zf.writestr("來源清單.csv",buf.getvalue())
            with zipfile.ZipFile(path) as zf, self.assertRaisesRegex(ValueError,"唯一"):
                load_source_manifest(zf)


    def test_real_manifest_alias_shapes_preserve_exact_b1_contract(self):
        # Field names observed in original Neon High, Orchestrator and Medium
        # deliveries. Only schema names vary; contradictory data still blocks.
        for path_field, type_field, url_field in (
                ("檔案路徑", "資料類型", "原文連結"),
                ("TXT相對路徑", "資料分級", "原文／索引連結"),
                ("TXT相對路徑", "資料類型", "直接URL"),
                ("TXT路徑", "類型", "URL")):
            with self.subTest(path=path_field, kind=type_field, url=url_field):
                with tempfile.TemporaryDirectory() as td:
                    path = Path(td)/"original.zip"
                    text = candidate().replace("#T#Data Centers", "#T#[Data Centers]", 1)
                    member = "training/#T#[Data Centers]/b.txt"
                    buf = io.StringIO(newline="")
                    writer = csv.writer(buf)
                    writer.writerow((path_field,type_field,"實際標註類別","對應底層類別",
                                     url_field,"正文取得","正文狀態"))
                    writer.writerow(("#T#[Data Centers]/b.txt","B1","待正文核驗",LABEL,
                                     "https://example.org/b","否","ACCESS_RESTRICTED"))
                    with zipfile.ZipFile(path,"w") as zf:
                        zf.writestr(member,text)
                        zf.writestr("來源清單.csv",buf.getvalue())
                    before = path.read_bytes()
                    entry, = scraper.read_entries(path)
                    self.assertEqual(entry.category,LABEL)
                    self.assertEqual(entry.body_record.state,"ACCESS_RESTRICTED")
                    self.assertFalse(entry.body_record.body)
                    self.assertEqual(path.read_bytes(),before)

    def test_multiple_url_aliases_never_silently_choose_one(self):
        from adae_stage1_compat import load_source_manifest
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"ambiguous.zip"
            buf=io.StringIO(newline="")
            writer=csv.writer(buf)
            writer.writerow((*FIELDS,"URL"))
            writer.writerow((B,"B1","待正文核驗",LABEL,"https://example.org/b","否",
                             "ACCESS_RESTRICTED","https://example.org/other"))
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr(B,candidate())
                zf.writestr("來源清單.csv",buf.getvalue())
            with zipfile.ZipFile(path) as zf, self.assertRaisesRegex(ValueError,"歧義"):
                load_source_manifest(zf)


    def test_compact_b1_manifest_does_not_invent_body_or_state(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"compact.zip"
            member="training/#T#[Data Centers]/b.txt"
            for retrieved,expected in (("否","NOT_RETRIEVED"),("否（原因：HTTP 402）","ACCESS_RESTRICTED")):
                text=candidate().replace("#T#Data Centers","#T#[Data Centers]",1).replace("否（原因：HTTP 403）",retrieved)
                buf=io.StringIO(newline="")
                writer=csv.writer(buf)
                writer.writerow(("TXT路徑","類型","目標底層類別","URL"))
                writer.writerow((member,"B1",LABEL,"https://example.org/b"))
                with zipfile.ZipFile(path,"w") as zf:
                    zf.writestr(member,text)
                    zf.writestr("來源清單.csv",buf.getvalue())
                before=path.read_bytes()
                entry,=scraper.read_entries(path)
                self.assertEqual(entry.body_record.state,expected)
                self.assertFalse(entry.body_record.body)
                self.assertEqual(path.read_bytes(),before)

    def test_basename_requires_unique_label_and_url(self):
        from adae_stage1_compat import load_source_manifest
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"basename.zip"
            first="training/#T#[Data Centers]/b.txt"
            second="training/#T#[Other]/b.txt"
            text=candidate().replace("#T#Data Centers","#T#[Data Centers]",1)
            other=text.replace("Data Centers","Other").replace("example.org/b","example.org/other")
            buf=io.StringIO(newline="")
            writer=csv.writer(buf)
            writer.writerow(("TXT檔名","資料類型","實際標註類別","目標底層類別","原文／索引連結","正文取得","正文狀態"))
            writer.writerow(("b.txt","B1","待正文核驗",LABEL,"https://example.org/b","否","ACCESS_RESTRICTED"))
            writer.writerow(("b.txt","B1","待正文核驗","Other","https://example.org/other","否","ACCESS_RESTRICTED"))
            with zipfile.ZipFile(path,"w") as zf:
                zf.writestr(first,text)
                zf.writestr(second,other)
                zf.writestr("來源清單.csv",buf.getvalue())
            before=path.read_bytes()
            entries=scraper.read_entries(path)
            self.assertEqual({e.source_member for e in entries},{first,second})
            self.assertTrue(all(not e.body_record.body for e in entries))
            self.assertEqual(path.read_bytes(),before)
            with zipfile.ZipFile(path,"a") as zf:
                zf.writestr("duplicate/#T#[Data Centers]/b.txt",text)
            with zipfile.ZipFile(path) as zf,self.assertRaisesRegex(ValueError,"唯一"):
                load_source_manifest(zf)
