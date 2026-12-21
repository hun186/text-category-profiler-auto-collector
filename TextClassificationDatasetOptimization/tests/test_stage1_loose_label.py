"""Only Stage1 may exclude unbracketed source subtrees."""
import unittest
from taxonomy_review import task_zip_plan as p
from taxonomy_review.archive_staging import _stage1_keep

class Stage1LooseLabelTests(unittest.TestCase):
    def test_excluded_from_stage1_not_accepted_as_training_label(self):
        source=("links","#T#Data Centers","a.txt")
        raw=("#T#[Data Centers]","raw.txt")
        result=p._plan_inventory([("新增邊.csv",),source],[raw],
            [("#T#[Data Centers]","clean.txt"),(p.CLEANING_RECORD,)])
        self.assertIn("/".join(source),result["Stage1"]["ExcludeFiles"])
        self.assertNotIn("/".join(source),result["Stage1"]["KeepFiles"])
        self.assertFalse(_stage1_keep(source))
        self.assertIsNone(p._label(source))
        for raw_members,clean_members in [
            ([raw,source],[("#T#[Data Centers]","clean.txt"),(p.CLEANING_RECORD,)]),
            ([raw],[("#T#[Data Centers]","clean.txt"),source,(p.CLEANING_RECORD,)])]:
            with self.assertRaises(p.ImportPlanError):
                p._plan_inventory([("新增邊.csv",),source],raw_members,clean_members)

    def test_nested_ambiguous_source_paths_fail(self):
        with self.assertRaises(p.ImportPlanError):
            p._stage1_link_path(("#T#A","#T#[B]","x.txt"))
