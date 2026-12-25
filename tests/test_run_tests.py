"""병렬 시험 실행기가 실패, 빠진 시험, 잘못된 이름을 통과로 처리하지 않는지 확인합니다."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/run_tests.py"
SPEC = importlib.util.spec_from_file_location("run_tests", SCRIPT)
run_tests = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run_tests)
GOOD = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n\n    def test_b(self):\n        pass\n"


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "tests").mkdir()
        (self.root / "tests/test_good.py").write_text(GOOD)

    def run_main(self, *arguments):
        output = io.StringIO()
        with patch.object(run_tests, "SUITES", (("t", self.root, "tests"),)), redirect_stdout(output), \
                redirect_stderr(output), patch("sys.argv", ["run_tests.py", "--workers", "2", *arguments]):
            try:
                return run_tests.main(), output.getvalue()
            except SystemExit as error:
                return error.code, output.getvalue()

    def test_all_found_tests_are_run_and_counted(self):
        code, output = self.run_main()
        self.assertEqual(code, 0, output)
        self.assertIn("시험 2/2개 실행", output)

    def test_a_failing_test_fails_the_run_and_shows_its_output(self):
        (self.root / "tests/test_bad.py").write_text(GOOD.replace("pass", "self.fail('고장')", 1))
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("고장", output)

    def test_a_process_that_stops_early_is_not_a_pass(self):
        (self.root / "tests/test_quit.py").write_text(GOOD.replace("pass", "import os; os._exit(0)", 1))
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("예상 2개, 실행 0개", output)

    def test_an_import_error_or_unknown_module_is_reported(self):
        self.assertEqual(self.run_main("test_missing")[0], 2)
        (self.root / "tests/test_broken.py").write_text("import nothing_like_this\n")
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("nothing_like_this", output)


if __name__ == "__main__":
    unittest.main()
