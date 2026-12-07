"""Independent V15 structural contract versus runtime compatibility path."""
import csv
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from adae_v15_contract import HEADER, evaluate_v15


def fixture(kind="B1"):
    label="Data Centers"
    path="中文/#T#[Data Centers]/"+kind+".txt"
    rec={"A":"單篇來源","B1":"單篇直接來源候選","B2":"搜尋結果集合"}[kind]
    actual={"A":label,"B1":"待正文核驗","B2":"未完成逐篇核驗"}[kind]
    url="https://www.bing.com/news/search?q=energy" if kind=="B2" else "https://example.org/"+kind
    header=(f"#T#[{label}]\n語言版本：中文\n記錄類型：{rec}\n"
            f"對應底層類別：{label}\n實際標註類別：{actual}\n來源標題（原文）：Test, source\n"
            f"來源網站：example.org\n發布時間：未確認\n原文／索引連結：{url}\n正文取得：否\n正文狀態：NOT_RETRIEVED\n")
    if kind=="A":
        text=header+"格式版本：ADAE-1.0\nAI服務：ChatGPT\n<<<BODY_START>>>\n<<<BODY_END>>>\n<<<SUMMARY_START>>>\nSummary\n<<<SUMMARY_END>>>\n"
    else:
        text=header+"中文候選分類摘要：\nNOT BODY\n"
    row=["ZH",kind,label,actual,"Test, source","example.org","未確認",url,path,"否","NOT_RETRIEVED","0","",""]
    return path,text,row


class ContractTests(unittest.TestCase):
    def test_three_kinds_and_original_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.zip"
            entries=[fixture(k) for k in ("A","B1","B2")]
            self.write(path,entries)
            before=path.read_bytes()
            report=evaluate_v15(path)
            self.assertEqual(report["Status"],"PASS",report)
            self.assertEqual(report["CompliantSourceTxt"],3)
            self.assertEqual(report["ContractCompliancePct"],100)
            self.assertEqual(path.read_bytes(),before)

    def test_header_mismatch_no_fake_rate(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.zip"
            self.write(path,[fixture()],header=(*HEADER[:-1],"Other"))
            report=evaluate_v15(path)
            self.assertEqual(report["Status"],"NONCONFORMING_HEADER")
            self.assertIsNone(report["ContractCompliancePct"])

    def test_mismatch_and_missing_and_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"input.zip"
            a,b=fixture("A"),fixture("B1")
            b[2][7]="https://example.org/wrong"
            self.write(path,[a,b])
            result=evaluate_v15(path)
            self.assertEqual(result["CompliantSourceTxt"],1)
            self.assertEqual(result["Issues"],{"CSV_TXT_MISMATCH":1})
            self.write(path,[a,b],rows=[a[2],a[2]])
            result=evaluate_v15(path)
            self.assertEqual(result["CompliantSourceTxt"],0)
            self.assertEqual(result["Issues"],{"DUPLICATE_ROW":1,"MISSING_ROW":1})

    @staticmethod
    def write(path,entries,*,header=HEADER,rows=None):
        buf=io.StringIO(newline="")
        writer=csv.writer(buf)
        writer.writerow(header)
        writer.writerows([x[2] for x in entries] if rows is None else rows)
        with zipfile.ZipFile(path,"w") as z:
            z.writestr("來源清單.csv",buf.getvalue())
            for member,text,_ in entries:
                z.writestr(member,text)


    def test_b2_index_language_alias_and_conflicts(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"b2.zip"
            member,text,row=fixture("B2")
            for fields,expected in (
                ("來源語言索引：中文",True),
                ("語言版本：中文\n來源語言索引：中文",True),
                ("語言版本：中文\n來源語言索引：英文",False),
                ("來源語言索引：中文\nIndexed source language: Chinese",False),
                ("",False)):
                with self.subTest(fields=fields):
                    self.write(path,[(member,text.replace("語言版本：中文",fields),row)])
                    result=evaluate_v15(path)
                    self.assertEqual(result["Status"],"PASS" if expected else "NONCONFORMING_ROWS",result)
            # Complete English template metadata, including the B2-specific
            # language field. The alias is not accepted for A or B1.
            member="英文/#T#[Data Centers]/B2.txt"
            english=("#T#[Data Centers]\nRecord type: search-result collection\n"
                     "Intended fine-grained label: Data Centers\nActual assigned label: Not individually verified\n"
                     "Source title: Public news index: energy\nSource domain: bing.com\n"
                     "Publication date: Unconfirmed\nOriginal or index URL: https://www.bing.com/news/search?q=energy\n"
                     "Body retrieved: no\nBody status: NOT_RETRIEVED\nEnglish candidate classification summary:\nIndex only\n")
            row=["EN","B2","Data Centers","未完成逐篇核驗","Public news index: energy","bing.com","未確認",
                 "https://www.bing.com/news/search?q=energy",member,"否","NOT_RETRIEVED","0","",""]
            for fields,expected in (
                ("Indexed source language: English\n",True),
                ("Language version: English\nIndexed source language: English\n",True),
                ("Language version: English\nIndexed source language: Chinese\n",False)):
                with self.subTest(fields=fields):
                    self.write(path,[(member,english.replace("Record type:",fields+"Record type:"),row)])
                    self.assertEqual(evaluate_v15(path)["Status"],"PASS" if expected else "NONCONFORMING_ROWS")
            for kind in ("A","B1"):
                member,text,row=fixture(kind)
                self.write(path,[(member,text.replace("語言版本：中文","來源語言索引：中文"),row)])
                self.assertEqual(evaluate_v15(path)["Issues"],{"TXT_METADATA":1})
