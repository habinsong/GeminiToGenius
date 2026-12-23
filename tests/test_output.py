"""검사 출력이 모델 컨텍스트를 채우지 않으면서 실패 원인은 남기는지 확인합니다."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

from gtg.output import FAILURE_BUDGET, SUCCESS_BUDGET, compact, open_log


ROOT = Path(__file__).resolve().parents[1]


class CompactTests(unittest.TestCase):
    def test_short_output_is_passed_through(self):
        self.assertEqual(compact("ok\n", True), "ok")
        self.assertEqual(compact("a\nb\n", False), "a\nb")

    def test_long_failure_keeps_the_error_in_the_middle_and_the_end(self):
        noise = [f"step {i} fine" for i in range(3000)]
        noise[1500] = "ValueError: 가격이 음수입니다"
        text = compact("\n".join([*noise, "FAILED (errors=1)"]), False)
        self.assertLess(len(text), FAILURE_BUDGET + 500)
        self.assertIn("1501: ValueError: 가격이 음수입니다", text)
        self.assertTrue(text.endswith("FAILED (errors=1)"))
        self.assertIn("생략", text)

    def test_passing_output_keeps_only_the_summary(self):
        text = compact("\n".join([*(f"case {i} ok" for i in range(2000)), "Ran 2000 tests", "OK"]), True)
        self.assertLess(len(text), SUCCESS_BUDGET + 100)
        self.assertTrue(text.endswith("Ran 2000 tests\nOK"))

    def test_control_sequences_and_repeats_are_collapsed(self):
        text = compact("\x1b[31mred\x1b[0m\nwarn\nwarn\nwarn\n10%\r100%\n", False)
        self.assertEqual(text, "red\nwarn\n  (위 줄이 2번 더 반복)\n100%")

    def test_a_single_enormous_line_is_bounded(self):
        self.assertLess(len(compact("x" * 10**6, False)), 1000)

    def test_symlinked_log_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "logs").mkdir()
            (root / "target").write_text("keep")
            (root / "logs/a.log").symlink_to(root / "target")
            with self.assertRaises(ValueError):
                open_log(root / "logs", "a")
            self.assertEqual((root / "target").read_text(), "keep")


class VerifyOutputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "value.py").write_text("VALUE = 1\n")

    def run_cli(self, *arguments):
        return subprocess.run([sys.executable, "-m", "gtg", "--state", str(self.root / ".gtg/state.sqlite3"),
                               *arguments, "--workspace", str(self.root)], cwd=ROOT,
                              capture_output=True, text=True, timeout=60)

    def test_verify_shows_the_failure_and_keeps_the_full_log_private(self):
        script = ("print('\\n'.join('line %d' % i for i in range(20000)))\n"
                  "raise SystemExit('boom: 실패 원인')")
        spec = {"schema_version": 1, "goal": "긴 출력", "checks": [{
            "id": "noisy", "criterion": "출력 확인", "watch": ["value.py"], "argv": [sys.executable, "-c", script]}]}
        (self.root / "spec.json").write_text(json.dumps(spec))
        started = self.run_cli("start", "--spec", str(self.root / "spec.json"))
        self.assertEqual(started.returncode, 0, started.stdout)
        report = json.loads(started.stdout)
        self.assertNotIn("spec", report, "방금 만든 명세를 되돌려주지 않습니다.")

        done = self.run_cli("verify", report["task_id"])
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("boom: 실패 원인", done.stderr)
        self.assertLess(len(done.stderr), FAILURE_BUDGET + 1000)
        self.assertNotIn("spec", json.loads(done.stdout))
        [log] = (self.root / ".gtg/logs").iterdir()
        self.assertIn("line 12345\n", log.read_text(encoding="utf-8"))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        full = self.run_cli("status", report["task_id"])
        self.assertIn("spec", json.loads(full.stdout))


if __name__ == "__main__":
    unittest.main()
