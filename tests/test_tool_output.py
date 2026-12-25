"""PostToolUse 출력 축약이 큰 명령 출력에만 적용되고 파일 본문과 원문을 잃지 않는지 확인합니다."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

from gtg.hooks import handle
from gtg.tool_output import FAILED_THRESHOLD, OTHER_THRESHOLD, PASSED_THRESHOLD


ROOT = Path(__file__).resolve().parents[1]


class TrimTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()

    def payload(self, result, command="pytest", **changes):
        return {"conversationId": "trim", "workspacePaths": [str(self.root)], "stepIdx": 7,
                "artifactDirectoryPath": str(self.artifacts), "result": result,
                "toolCall": {"name": "run_command", "args": {"CommandLine": command}}, **changes}

    def big(self, code, middle="tests/test_a.py:3:1: AssertionError"):
        lines = [f"Command exited with code {code}.", "", "Command output:"]
        lines += [f"ok case {index}" for index in range(3000)]
        lines += [middle] + [f"after {index}" for index in range(3000)]
        return "\n".join(lines)

    def test_large_failure_keeps_exit_status_error_line_and_full_copy(self):
        result = self.big(1)
        output = handle("antigravity", "PostToolUse", self.payload(result))["overwriteResult"]
        self.assertLess(len(output), 10_000)
        self.assertIn("Command exited with code 1.", output)
        self.assertIn("AssertionError", output)
        saved = self.artifacts / "gtg-outputs/step-7.log"
        self.assertIn(str(saved), output)
        self.assertEqual(saved.read_text(encoding="utf-8"), result, "원문은 그대로 남겨야 합니다.")
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)

    def test_large_success_is_reduced_more(self):
        output = handle("antigravity", "PostToolUse", self.payload(self.big(0)))["overwriteResult"]
        self.assertLess(len(output), 2500)
        self.assertIn("after 2999", output)

    def test_success_is_reduced_from_a_lower_size_than_failure(self):
        body = "".join(f"ok case {index}\n" for index in range(500))
        self.assertLess(PASSED_THRESHOLD, len(body))
        self.assertLess(len(body), FAILED_THRESHOLD)
        passed = handle("antigravity", "PostToolUse", self.payload("Command exited with code 0.\n" + body))
        self.assertLess(len(passed["overwriteResult"]), 2500)
        failed = handle("antigravity", "PostToolUse", self.payload("Command exited with code 1.\n" + body))
        self.assertEqual(failed, {})

    def test_unchanged_when_small_unsupported_or_unsaveable(self):
        big = self.big(1)
        cases = [self.payload("x" * FAILED_THRESHOLD),
                 self.payload("Command exited with code 0.\n" + "y\n" * (PASSED_THRESHOLD // 4)),
                 self.payload(big, command="cat server.log"),
                 self.payload(big, artifactDirectoryPath=str(self.root / "missing")),
                 self.payload(big, artifactDirectoryPath="relative"),
                 self.payload(big, stepIdx="7"),
                 self.payload(big, toolCall={"name": "read_file", "args": {"Path": "a"}}),
                 self.payload(None)]
        for payload in cases:
            with self.subTest(payload=str(payload)[:120]):
                self.assertEqual(handle("antigravity", "PostToolUse", payload), {})
        self.assertFalse((self.artifacts / "gtg-outputs").exists())

    def test_a_piped_success_is_not_treated_as_a_pass(self):
        """`pytest | tail`의 종료 코드 0은 tail의 것이라 실패 줄을 버리면 안 됩니다."""
        result = self.big(0)
        for command in ("pytest 2>&1 | tail -7000", "pytest; echo done"):
            output = handle("antigravity", "PostToolUse", self.payload(result, command=command))["overwriteResult"]
            self.assertIn("AssertionError", output, command)
        output = handle("antigravity", "PostToolUse", self.payload(result, command="cd app && pytest"))["overwriteResult"]
        self.assertNotIn("AssertionError", output)

    def test_search_output_keeps_both_ends_and_a_full_copy(self):
        lines = [f"src/file{index}.py:10: match {index}" for index in range(2000)]
        result = "Command exited with code 0.\n" + "\n".join(lines)
        self.assertGreater(len(result), OTHER_THRESHOLD)
        output = handle("antigravity", "PostToolUse", self.payload(result, command="rg match src"))["overwriteResult"]
        self.assertLess(len(output), 9000)
        self.assertIn(lines[0], output)
        self.assertIn(lines[-1], output)
        self.assertEqual((self.artifacts / "gtg-outputs/step-7.log").read_text(encoding="utf-8"), result)
        below = result[:OTHER_THRESHOLD]
        self.assertEqual(handle("antigravity", "PostToolUse", self.payload(below, command="rg match src")), {})

    def test_file_bodies_are_never_shortened(self):
        big = self.big(0)
        for command in ("cat a.py", "sed -n 1,9000p a.py", "cd x && git diff", "git -C x show HEAD:a.py",
                        "find . -name '*.py' | xargs cat", "pytest; cat a.py", "echo $(cat a.py)"):
            with self.subTest(command=command):
                self.assertEqual(handle("antigravity", "PostToolUse", self.payload(big, command=command)), {})

    def test_hook_process_accepts_output_larger_than_the_prompt_event_limit(self):
        result = "Command exited with code 1.\n" + ("FAILED case\n" * 90_000)
        self.assertGreater(len(result.encode()), 1024 * 1024)
        process = subprocess.run([sys.executable, "-m", "gtg.hooks", "antigravity", "PostToolUse"], cwd=ROOT,
                                 input=json.dumps(self.payload(result)), capture_output=True, text=True, timeout=5)
        self.assertIn("overwriteResult", json.loads(process.stdout), process.stderr)

    def test_hook_process_returns_json_even_when_saving_fails(self):
        (self.artifacts / "gtg-outputs").write_text("폴더 자리에 파일이 있습니다.", encoding="utf-8")
        process = subprocess.run([sys.executable, "-m", "gtg.hooks", "antigravity", "PostToolUse"], cwd=ROOT,
                                 input=json.dumps(self.payload(self.big(1))), capture_output=True, text=True)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(json.loads(process.stdout), {})


if __name__ == "__main__":
    unittest.main()
