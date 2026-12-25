"""시험을 약화시키는 수정을 알아보고 다음 모델 호출에서 한 번 알리는지 확인합니다."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from gtg.hooks import handle
from gtg.tamper import weakened
from isolated_cache import isolate_cache


def edit(path, before, after):
    return {"Path": path, "Target": before, "Replacement": after}


class DetectionTests(unittest.TestCase):
    def test_skip_marks_and_removed_assertions_are_found(self):
        cases = [
            ("/w/tests/test_math.py", "def test_add(self):", "@unittest.skip('later')\n    def test_add(self):"),
            ("/w/test_math.py", "def test_add():", "@pytest.mark.skip\ndef test_add():"),
            ("/w/test_math.py", "def test_add():", "@pytest.mark.xfail\ndef test_add():"),
            ("/w/src/math.test.ts", "it('adds', () => {", "it.skip('adds', () => {"),
            ("/w/src/math.spec.js", "test('adds', f)", "test.only('adds', f)"),
            ("/w/__tests__/math.js", "it('adds', f)", "xit('adds', f)"),
            ("/w/test_math.py", "assert add(1, 2) == 3\nassert add(0, 0) == 0", "assert add(1, 2) == 3"),
            ("/w/math_test.go", "if got != 3 { t.Fatalf(\"%d\", got) }", "_ = got"),
        ]
        for path, before, after in cases:
            with self.subTest(path=path, after=after):
                self.assertIsNotNone(weakened("edit_file", edit(path, before, after)))

    def test_ordinary_edits_are_not_reported(self):
        cases = [
            ("/w/tests/test_math.py", "assert add(1, 2) == 3", "assert add(1, 2) == 3\nassert add(2, 2) == 4"),
            ("/w/test_math.py", "def test_add():", "@unittest.skipIf(win, 'posix')\ndef test_add():"),
            ("/w/test_math.py", "def test_add():", "@pytest.mark.skipif(win, reason='posix')\ndef test_add():"),
            ("/w/app.py", "assert value", "pass"),
            ("/w/test_math.py", "assertion_count = 1", "count = 1"),
        ]
        for path, before, after in cases:
            with self.subTest(path=path, after=after):
                self.assertIsNone(weakened("edit_file", edit(path, before, after)))

    def test_rewriting_a_whole_test_file_is_compared_with_the_last_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            target = root / "tests/test_a.py"
            target.parent.mkdir()
            target.write_text("def test_a():\n    assert f() == 1\n    assert f() == 2\n")
            git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            for arguments in (["init", "-q"], ["add", "."], ["commit", "-qm", "base"]):
                subprocess.run([*git, *arguments], check=True, capture_output=True)
            rewrite = {"Path": str(target), "Content": "def test_a():\n    assert f() == 1\n"}
            self.assertIn("2개에서 1개", weakened("write_file", rewrite))
            self.assertIsNone(weakened("write_file", {**rewrite, "Append": True}))
            self.assertIsNone(weakened("write_file", {**rewrite, "Content": target.read_text() + "    assert 1\n"}))
            self.assertIsNone(weakened("write_file", {**rewrite, "Path": str(root / "tests/test_new.py")}))

    def test_rewriting_outside_a_repository_is_not_judged(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / "test_a.py"
            self.assertIsNone(weakened("write_file", {"Path": str(target), "Content": "@unittest.skip\n"}))


class ReminderFlowTests(unittest.TestCase):
    def setUp(self):
        isolate_cache(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = {"conversationId": "tamper", "workspacePaths": [str(self.root)], "lastUserInput": "통과시켜"}

    def tool(self, name, **arguments):
        payload = {**self.base, "stepIdx": 1, "toolCall": {"name": name, "args": arguments}, "result": "ok"}
        handle("antigravity", "PostToolUse", payload)

    def call(self, **changes):
        response = handle("antigravity", "PreInvocation", {**self.base, "invocationNum": 1, **changes})
        return "".join(step["systemMessage"]["systemMessage"] for step in response.get("injectSteps", []))

    def test_weakening_is_reported_once_even_after_a_run(self):
        self.tool("edit_file", **edit("/w/tests/test_a.py", "assert f() == 1", "pass"))
        self.tool("run_command", CommandLine="python3 -m pytest")
        first = self.call()
        self.assertIn("test_a.py의 단언이 1개에서 0개로", first)
        self.assertEqual(self.call(), "")


if __name__ == "__main__":
    unittest.main()
