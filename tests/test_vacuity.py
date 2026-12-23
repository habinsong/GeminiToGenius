"""종료 코드가 0이어도 시험을 하나도 실행하지 않았으면 통과로 치지 않는지 확인합니다."""

from pathlib import Path
import sys
import tempfile
import unittest

from gtg.certificate import build, replay
from gtg.runner import execute, status
from gtg.store import Store
from gtg.vacuity import nothing_ran


class SummaryTests(unittest.TestCase):
    def test_known_runners_reporting_zero_tests(self):
        cases = [
            (["python3", "-m", "unittest"], "----\nRan 0 tests in 0.000s\n\nOK\n"),
            (["python3", "-m", "unittest", "discover"], "Ran 2 tests in 0.1s\n\nOK (skipped=2)\n"),
            (["pytest"], "collected 0 items\n\n===== no tests ran in 0.01s =====\n"),
            (["python3", "-m", "pytest", "-q"], "3 skipped in 0.02s\n"),
            (["npx", "jest", "--passWithNoTests"], "No tests found, exiting with code 0\n"),
            (["npm", "test"], "Test Suites: 0 total\nTests:       0 total\n"),
            (["vitest", "run", "--passWithNoTests"], "No test files found, exiting with code 0\n"),
            (["go", "test", "./..."], "?   \tex/a\t[no test files]\nok  \tex/b\t0.1s [no tests to run]\n"),
            (["cargo", "test", "nothing"], "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 3 filtered out\n"),
        ]
        for argv, output in cases:
            with self.subTest(argv=argv):
                self.assertTrue(nothing_ran(argv, output))

    def test_runs_that_executed_something_or_unknown_commands_are_trusted(self):
        cases = [
            (["python3", "-m", "unittest"], "Ran 3 tests in 0.1s\n\nOK (skipped=1)\n"),
            (["pytest", "-q"], "2 passed, 1 skipped in 0.10s\n"),
            (["npm", "test"], "Tests:       4 passed, 4 total\n"),
            (["go", "test", "./..."], "?   \tex/a\t[no test files]\nok  \tex/b\t0.1s\n"),
            (["cargo", "test"], "test result: ok. 0 passed; 0 failed\ntest result: ok. 4 passed; 0 failed\n"),
            (["python3", "check.py"], "Ran 0 tests in 0.000s\n"),
        ]
        for argv, output in cases:
            with self.subTest(argv=argv, output=output):
                self.assertFalse(nothing_ran(argv, output))


class RunnerTests(unittest.TestCase):
    def test_zero_tests_with_exit_zero_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "source.py").write_text("value = 1\n")
            # 시험 모듈이 없는 폴더에서 탐색하면 3.11까지는 종료 코드가 0입니다. 그 출력을 그대로 흉내 냅니다.
            (root / "unittest.py").write_text("print('Ran 0 tests in 0.000s\\n\\nOK')\n")
            store = Store(root / ".gtg/state.sqlite3")
            self.addCleanup(store.close)
            task = store.create(root, {"schema_version": 1, "goal": "시험을 실행합니다.", "checks": [
                {"id": "t", "criterion": "시험이 통과합니다.", "argv": [sys.executable, "-m", "unittest"],
                 "watch": ["source.py"]}]})
            self.assertEqual(execute(store, task, "t")["status"], "no_tests")
            self.assertFalse(status(store, task)["verified"])

    def test_replay_that_runs_no_test_is_not_a_reconstruction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "source.py").write_text("value = 1\n")
            module = root / "unittest.py"
            module.write_text("print('Ran 1 test in 0.000s\\n\\nOK')\n")
            store = Store(root / ".gtg/state.sqlite3")
            self.addCleanup(store.close)
            task = store.create(root, {"schema_version": 1, "goal": "시험을 실행합니다.", "checks": [
                {"id": "t", "criterion": "시험이 통과합니다.", "argv": [sys.executable, "-m", "unittest"],
                 "watch": ["source.py"]}]})
            self.assertEqual(execute(store, task, "t")["status"], "passed")
            document = build(store, task)
            # 감시 파일은 그대로인데 다시 실행하면 시험이 하나도 돌지 않는 환경입니다.
            module.write_text("print('Ran 0 tests in 0.000s\\n\\nOK')\n")
            report = replay(document, root)
            self.assertEqual((report["verdict"], report["checks"][0]["reason"]), ("invalid", "no_tests"))


if __name__ == "__main__":
    unittest.main()
