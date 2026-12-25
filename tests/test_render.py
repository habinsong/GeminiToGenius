"""터미널이 아닌 곳에 쓰는 결과가 더 짧으면서 같은 내용의 유효한 JSON인지 확인합니다."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from gtg.render import lean


ROOT = Path(__file__).resolve().parents[1]


class RenderTests(unittest.TestCase):
    def test_lean_output_is_the_same_document(self):
        for document in ({}, {"a": 1}, {"값": "줄\n바꿈", "빈": [], "하나": [{"x": 1}], "섞임": [1, {"x": 2}]},
                         {"findings": [{"line": 1, "m": {"k": [1, 2]}}, {"line": 2, "m": {}}], "passed": False}):
            with self.subTest(document=document):
                self.assertEqual(json.loads(lean(document)), document)

    def test_each_listed_object_has_its_own_line(self):
        text = lean({"findings": [{"line": 1}, {"line": 2}], "passed": True})
        self.assertIn('\n{"line":2}', text)
        self.assertLess(len(text), len(json.dumps({"findings": [{"line": 1}, {"line": 2}], "passed": True}, indent=2)))

    def test_cli_results_are_lean_when_piped(self):
        with tempfile.TemporaryDirectory() as folder:
            process = subprocess.run([sys.executable, "-m", "gtg", "tasks", "--workspace", folder], cwd=ROOT,
                                     capture_output=True, text=True, timeout=20)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIsInstance(json.loads(process.stdout), dict)
        self.assertNotIn("\n  ", process.stdout)


if __name__ == "__main__":
    unittest.main()
