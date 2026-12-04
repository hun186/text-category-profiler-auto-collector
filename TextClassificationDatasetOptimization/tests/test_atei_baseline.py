import unittest
from pathlib import Path
from unittest import mock
import contextlib
import io
from taxonomy_review import class_table_metadata as metadata
from taxonomy_review import class_table_ai_proposals as gate


class PromptBaselineTests(unittest.TestCase):
    def test_prompt_baseline_paths_and_readability(self):
        root = Path(__file__).resolve().parents[1] / "ChatGPT提問模板"
        self.assertEqual(metadata.DEFAULT_CSV, root / "2-2.ClassTable_old.csv")
        self.assertEqual(metadata.DEFAULT_TREE, root / "2-1.TopicTree_old.csv")
        before = [p.read_bytes() for p in (metadata.DEFAULT_CSV, metadata.DEFAULT_TREE)]
        table = metadata.load_class_table()
        nodes = metadata.topic_nodes(metadata.DEFAULT_TREE)
        self.assertTrue(table)
        self.assertTrue(nodes)
        metadata.check_round_trip(table)
        self.assertEqual([p.read_bytes() for p in (metadata.DEFAULT_CSV, metadata.DEFAULT_TREE)], before)

    def test_external_base_requires_explicit_graph_pair(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            gate.main(["--base", "external.csv", "--candidates", "missing.csv",
                       "--edges", "edges.csv", "--json"])
        self.assertEqual(raised.exception.code, 2)
