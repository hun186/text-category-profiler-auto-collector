import tempfile
import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import patch
from taxonomy_review import task_gui


class GuiAdapterTests(unittest.TestCase):
    def test_select_three_paths_with_unicode_and_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / f"階段 {n}.ZIP" for n in range(3)]
            for path in paths:
                path.touch()
            self.assertEqual(task_gui.selected_paths(list(map(str, paths))),
                             tuple(p.resolve() for p in paths))
            for values in (["", "", ""], [str(paths[0])]*3, [str(paths[0])]):
                with self.assertRaises(ValueError):
                    task_gui.selected_paths(values)

    def test_worker_delegates_to_existing_read_only_engine(self):
        q = Queue()
        inputs = tuple(Path(f"{i}.zip") for i in range(3))
        with patch.object(task_gui, "preview_task", return_value={"Approved": False}) as engine:
            task_gui.run_preview(inputs, q)
        engine.assert_called_once_with(*inputs)
        self.assertEqual(q.get_nowait(), ("result", {"Approved": False}))

    def test_worker_error_does_not_report_success(self):
        q = Queue()
        with patch.object(task_gui, "preview_task", side_effect=ValueError("bad ZIP")):
            task_gui.run_preview(("a", "b", "c"), q)
        kind, message = q.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("bad ZIP", message)

    def test_summary_explicitly_read_only_and_conflicts(self):
        report = {"Archive": {"PayloadIntegrityVerified": True,
                  "Stage1": {"ExcludeFiles": ["link"]}, "Stage2": {"MemberFiles": 2},
                  "Stage3": {"LabelledTextFiles": 1, "Labels": ["A"]}},
                  "TaxonomyDelta": {"Conflicts": [{"Kind": "MISSING_LABEL"}],
                  "ProposedEdgeAdditions": [("Root", "A", "", "contains", "")],
                  "NewGraphNodes": ["A"], "ProposedMetadataAdditions": {},
                  "IdenticalExistingEdges": [], "IdenticalExistingMetadata": {}}}
        value = task_gui.summary_text(report)
        self.assertIn("尚未入庫", value)
        self.assertIn("尚未驗證", value)
        self.assertIn("MISSING_LABEL", value)
        self.assertIn("Root", value)
