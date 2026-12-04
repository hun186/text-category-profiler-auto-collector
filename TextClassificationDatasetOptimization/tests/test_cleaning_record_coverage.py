import csv
import io
import unittest

from taxonomy_review.cleaning_record_coverage import (
    REQUIRED, CleaningRecordError, assess_cleaning_coverage,
)

A = "#T#[A]"
B = "#T#[B]"


def record(name, action="保留原文", dest=A, output=None, split="否", segment="", moved="否"):
    if output is None:
        output = name if dest else ""
    return (A, name, action, dest, output, split, segment, moved)


def payload(rows, header=REQUIRED):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


class CleaningCoverageTests(unittest.TestCase):
    def check(self, rows, raw, cleaned):
        result = assess_cleaning_coverage(payload(rows), raw, cleaned)
        self.assertFalse(result["SameTaskVerified"])
        self.assertFalse(result["Approved"])
        self.assertFalse(result["FilesModified"])
        return result

    def kinds(self, report):
        return {x["Kind"] for x in report["Issues"]}

    def test_keep_move_split_exclude_and_wrapper(self):
        rows = [record("keep.txt"), record("move.txt", "移動類別", B, moved="是"),
                record("split.txt", "切割並轉存", A, "split_P1.txt", "是", "1"),
                record("split.txt", "切割並轉存", B, "split_P2.txt", "是", "2", "是"),
                record("duplicate.txt", "排除－重複文本", ""),
                record("failed.txt", "排除－抓取失敗", ""),
                record("unrelated.txt", "排除－不符任何類別", "")]
        raw = [f"bundle/{A}/{name}.txt" for name in
               ("keep", "move", "split", "duplicate", "failed", "unrelated")]
        cleaned = [f"{A}/keep.txt", f"{B}/move.txt", f"{A}/split_P1.txt", f"{B}/split_P2.txt"]
        report = self.check(rows, raw, cleaned)
        self.assertEqual(report["Status"], "COVERAGE_CONSISTENT")
        self.assertEqual((report["RecordRows"], report["RawArticles"],
                          report["CleanedArticles"]), (7, 6, 4))

    def test_missing_original_and_unlogged_article(self):
        r = self.check([record("a.txt")], [f"{A}/b.txt"], [f"{A}/a.txt"])
        self.assertTrue({"RAW_ARTICLE_WITHOUT_RECORD", "RECORD_ORIGINAL_NOT_IN_RAW"} <= self.kinds(r))

    def test_missing_output_and_unlogged_cleaned_article(self):
        r = self.check([record("a.txt")], [f"{A}/a.txt"], [f"{A}/b.txt"])
        self.assertTrue({"CLEANED_ARTICLE_WITHOUT_RECORD", "RECORD_OUTPUT_NOT_IN_CLEANED"} <= self.kinds(r))

    def test_case_difference_never_silently_normalized(self):
        r = self.check([record("a.txt")], [f"{A}/A.txt"], [f"{A}/a.txt"])
        self.assertIn("RECORD_ORIGINAL_NOT_IN_RAW", self.kinds(r))

    def test_duplicate_output_and_original(self):
        r = self.check([record("a.txt"), record("a.txt")], [f"{A}/a.txt"], [f"{A}/a.txt"])
        self.assertTrue({"DUPLICATE_ORIGINAL_RECORD", "DUPLICATE_OUTPUT_RECORD"} <= self.kinds(r))

    def test_split_missing_segment_or_mixed_disposition(self):
        r = self.check([record("a.txt", "切割並轉存", A, "a_P1.txt", "是", "1"),
                        record("a.txt", "切割並轉存", A, "a_P3.txt", "是", "3")],
                       [f"{A}/a.txt"], [f"{A}/a_P1.txt", f"{A}/a_P3.txt"])
        self.assertIn("AMBIGUOUS_SPLIT_GROUP", self.kinds(r))

    def test_historical_prefixed_split_segments_with_move(self):
        r = self.check([record("a.txt", "切割並轉存", A, "a_P1.txt", "是", "P1"),
                        record("a.txt", "切割並轉存", B, "a_P2.txt", "是", "P2", "是")],
                       [f"{A}/a.txt"], [f"{A}/a_P1.txt", f"{B}/a_P2.txt"])
        self.assertEqual(r["Status"], "COVERAGE_CONSISTENT")
        self.assertEqual((r["RawArticles"], r["CleanedArticles"]), (1, 2))

    def test_split_styles_mixed_duplicates_or_gaps_remain_ambiguous(self):
        for first, second in (("1", "P2"), ("1", "P1"), ("P1", "P1"),
                              ("P1", "P3"), ("1", "1")):
            with self.subTest(first=first, second=second):
                r = self.check([record("a.txt", "切割並轉存", A, "a_P1.txt", "是", first),
                                record("a.txt", "切割並轉存", B, "a_P2.txt", "是", second, "是")],
                               [f"{A}/a.txt"], [f"{A}/a_P1.txt", f"{B}/a_P2.txt"])
                self.assertIn("AMBIGUOUS_SPLIT_GROUP", self.kinds(r))

    def test_prefixed_split_invalid_indices_remain_invalid(self):
        for bad in ("P0", "P01", "p1", "P1000000", " P1", "P-1", "P"):
            with self.subTest(bad=bad):
                r = self.check([record("a.txt", "切割並轉存", A, "a_P1.txt", "是", bad),
                                record("a.txt", "切割並轉存", B, "a_P2.txt", "是", "P2", "是")],
                               [f"{A}/a.txt"], [f"{A}/a_P1.txt", f"{B}/a_P2.txt"])
                self.assertTrue({"INVALID_SPLIT_SEGMENT", "AMBIGUOUS_SPLIT_GROUP"} <= self.kinds(r))

    def test_prefixed_split_fields_on_non_split_row_remain_invalid(self):
        r = self.check([record("a.txt", segment="P1")],
                       [f"{A}/a.txt"], [f"{A}/a.txt"])
        self.assertIn("UNEXPECTED_SPLIT_FIELDS", self.kinds(r))

    def test_excluded_with_output_and_wrong_move_flag(self):
        r = self.check([record("a.txt", "排除－抓取失敗"),
                        record("b.txt", "移動類別", B)],
                       [f"{A}/a.txt", f"{A}/b.txt"], [f"{A}/a.txt", f"{B}/b.txt"])
        self.assertTrue({"EXCLUDED_ROW_HAS_OUTPUT", "MOVE_FLAG_MISMATCH"} <= self.kinds(r))

    def test_duplicate_identity_under_two_wrappers(self):
        r = self.check([record("a.txt")],
                       [f"one/{A}/a.txt", f"two/{A}/a.txt"], [f"{A}/a.txt"])
        self.assertIn("AMBIGUOUS_ARTICLE_IDENTITY", self.kinds(r))

    def test_invalid_header_and_unsafe_reference(self):
        with self.assertRaises(CleaningRecordError):
            assess_cleaning_coverage(b"invalid", [], [])
        with self.assertRaises(CleaningRecordError):
            self.check([record("../a.txt")], [], [])

    def test_unknown_action_and_empty_records(self):
        self.assertIn("UNKNOWN_CLEANING_ACTION", self.kinds(
            self.check([record("a.txt", "未知")], [f"{A}/a.txt"], [f"{A}/a.txt"])))
        self.assertIn("EMPTY_CLEANING_RECORD", self.kinds(self.check([], [], [])))
