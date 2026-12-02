import tempfile
import unittest
import zipfile
from pathlib import Path
from taxonomy_review import task_zip_plan as plan


class TaskZipPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = [self.root / f"{i}.zip" for i in range(3)]
        self.first = {"bundle/新增邊.csv": "header", "bundle/README.md": "report",
                      "bundle/links/#T#[A]/url.txt": "https://example.invalid/"}
        self.raw = {"#T#[A]/original.txt": "raw"}
        self.clean = {"#T#[A]/article.txt": "clean", "文本清校處理紀錄.csv": "record",
                      "文本清校摘要.txt": "summary"}

    def write(self, path, items):
        with zipfile.ZipFile(path, "w") as z:
            for name, body in items.items():
                z.writestr(name, body)

    def run_plan(self):
        for path, items in zip(self.paths, (self.first, self.raw, self.clean)):
            self.write(path, items)
        before = [p.read_bytes() for p in self.paths]
        result = plan.plan_three_stage(*self.paths)
        self.assertEqual(before, [p.read_bytes() for p in self.paths])
        self.assertEqual(set(self.root.iterdir()), set(self.paths))
        return result

    def test_stage_policy_no_training_allowlist(self):
        result = self.run_plan()
        self.assertEqual(result["Stage1"]["ExcludeFiles"], ["bundle/links/#T#[A]/url.txt"])
        self.assertEqual(result["Stage1"]["KeepFiles"], ["bundle/README.md", "bundle/新增邊.csv"])
        self.assertEqual(result["Stage2"]["Action"], "COPY_ZIP_UNEXTRACTED")
        self.assertEqual(result["Stage3"]["LabelledTextFiles"], 1)
        self.assertFalse(result["TrainingManifestRequired"])
        self.assertFalse(result["PayloadIntegrityVerified"])
        self.assertFalse(result["SameTaskVerified"])
        self.assertFalse(result["FilesModified"])

    def test_reject_traversal_reserved_and_case_collision(self):
        for name in ("../escape.txt", "C:/evil.txt", "a/CON.txt", "a/file. ",
                     "BUNDLE/readme.md", "bundle/README.md/nested.txt"):
            with self.subTest(name=name):
                self.first[name] = "bad"
                with self.assertRaises(plan.ImportPlanError):
                    self.run_plan()
                del self.first[name]

    def test_stage_role_mismatch(self):
        self.clean.pop("文本清校處理紀錄.csv")
        with self.assertRaisesRegex(plan.ImportPlanError, "cleaning record"):
            self.run_plan()

    def test_raw_cleaned_package_rejected(self):
        self.raw["文本清校處理紀錄.csv"] = "record"
        with self.assertRaisesRegex(plan.ImportPlanError, "cleaned package"):
            self.run_plan()

    def test_unexpected_training_input_rejected(self):
        self.first["unexpected.AI2"] = "bad"
        with self.assertRaises(plan.ImportPlanError):
            self.run_plan()
        del self.first["unexpected.AI2"]
        self.clean["#T#[A]/#T#[B]/article.txt"] = "bad"
        with self.assertRaises(plan.ImportPlanError):
            self.run_plan()
