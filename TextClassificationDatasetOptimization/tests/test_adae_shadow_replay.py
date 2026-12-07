"""Offline replay tests with synthetic, report-only archive evidence."""
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from taxonomy_review.adae_shadow_replay import replay, Training, Holdout
from taxonomy_review.adae_trial_history import FIELD, ENGINES
from taxonomy_review.adae_provenance_audit import REQUIRED
from test_adae_history import row, report


def receipt(*, weak=False, lower=False):
    trials = []
    for engine in ENGINES:
        ok = not (weak and engine == "json-ld")
        effective = 1000 if ok else 10
        if lower and engine == "json-ld":
            effective = 900
        trials.append(dict(engine=engine, outcome="USABLE" if ok else "REJECTED",
            elapsed_us=1000 if engine == "json-ld" else 5000,
            effective_chars=effective, noise_chars=0, suspect=not ok,
            quality_reason="BODY_CANDIDATE" if ok else "INSUFFICIENT_BODY",
            selected_static=engine == "trafilatura"))
    return json.dumps(dict(version=1,scope="STATIC_HTML_EXTRACTION_ONLY",trials=trials))


def write_archive(path, urls):
    rows = [{**row(url=url,method="Stage2Crawler",name=f"body{i}.txt"),FIELD:raw}
            for i,(url,raw) in enumerate(urls)]
    with zipfile.ZipFile(path,"w") as zf:
        zf.writestr("抓取結果.csv",report(rows,tuple(REQUIRED)+(FIELD,)))


class ReplayTests(unittest.TestCase):
    def test_real_archive_reader_holdout_overlap_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            train, test = Path(td)/"train.zip", Path(td)/"test.zip"
            prefix = "https://example.org/"
            write_archive(train, [(prefix+f"train{i}", receipt()) for i in range(30)])
            write_archive(test, [(prefix+"train0",receipt()),(prefix+"good",receipt()),
                 (prefix+"weak",receipt(weak=True)),(prefix+"lower",receipt(lower=True)),
                 ("https://other.org/new",receipt())])
            before = [p.read_bytes() for p in (train,test)]
            r = replay([train],[test])
            self.assertFalse(r["StrategyActivated"])
            self.assertEqual(r["Profiles"][0]["Engine"],"json-ld")
            self.assertEqual(r["HoldoutEvidenceCounts"],{"TRAIN_URL_OVERLAP":1,"VALID":4})
            m = r["Totals"]
            self.assertEqual(m["Evaluated"],4)
            self.assertEqual(m["HypotheticalEarlyStop"],2)
            self.assertEqual(m["FallbackFullScan"],1)
            self.assertEqual(m["NoProfileFullScan"],1)
            self.assertEqual(m["EqualHeuristicRank"],1)
            self.assertEqual(m["LowerHeuristicRank"],1)
            self.assertEqual(m["EstimatedAvoidedExtractionUs"],30000)
            self.assertEqual(m["EstimatedAvoidedAttempts"],6)
            self.assertEqual([p.read_bytes() for p in (train,test)],before)

    def test_small_sample_full_scan(self):
        with tempfile.TemporaryDirectory() as td:
            train,test=Path(td)/"a.zip",Path(td)/"b.zip"
            write_archive(train,[("https://example.org/a",receipt())])
            write_archive(test,[("https://example.org/b",receipt())])
            r=replay([train],[test])
            self.assertEqual(r["Profiles"],[])
            self.assertEqual(r["Totals"]["NoProfileFullScan"],1)
            self.assertEqual(r["Totals"]["EstimatedAvoidedAttempts"],0)

    def test_duplicate_archive_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"a.zip"
            write_archive(p,[])
            with self.assertRaises(ValueError):
                replay([p],[p])

    def test_bad_rank_and_missing_receipts_not_training_samples(self):
        with tempfile.TemporaryDirectory() as td:
            train,test=Path(td)/"a.zip",Path(td)/"b.zip"
            bad=json.loads(receipt())
            bad["trials"][0]["selected_static"]=False
            bad["trials"][1]["selected_static"]=True
            write_archive(train,[("https://example.org/a",json.dumps(bad)),
                                 ("https://example.org/b","")])
            write_archive(test,[("https://example.org/c",receipt())])
            r=replay([train],[test])
            self.assertEqual(r["TrainingEvidenceCounts"],{"INVALID_RANK":1,"MISSING":1})
            self.assertEqual(r["Profiles"],[])

if __name__ == "__main__":
    unittest.main()
