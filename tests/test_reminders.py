"""코드를 고치고 실행하지 않은 채 다음 호출로 넘어갈 때만 알림을 넣는지 확인합니다."""

from pathlib import Path
import tempfile
import unittest

from gtg.hooks import handle
from gtg.reminders import LIMIT
from isolated_cache import isolate_cache


class ReminderTests(unittest.TestCase):
    def setUp(self):
        isolate_cache(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = {"conversationId": "remind", "workspacePaths": [str(self.root)], "lastUserInput": "고쳐줘"}

    def tool(self, name, **arguments):
        payload = {**self.base, "stepIdx": 1, "toolCall": {"name": name, "args": arguments}, "result": "ok"}
        self.assertEqual(handle("antigravity", "PostToolUse", payload), {}, "짧은 도구 출력은 바꾸지 않습니다.")

    def call(self, **changes):
        response = handle("antigravity", "PreInvocation", {**self.base, "invocationNum": 1, **changes})
        return "".join(step["systemMessage"]["systemMessage"] for step in response.get("injectSteps", []))

    def test_edit_without_a_run_is_reminded_once_per_edit(self):
        self.assertEqual(self.call(), "")
        self.tool("edit_file", Path="/work/app.py", Target="a", Replacement="b")
        self.assertIn("실행하지 않았습니다", self.call())
        self.assertEqual(self.call(), "", "새 수정이 없으면 다시 넣지 않습니다.")

    def test_running_after_the_edit_clears_it_but_reading_does_not(self):
        self.tool("write_file", Path="/work/app.ts", Content="x")
        self.tool("run_command", CommandLine="cd /work && npm test")
        self.assertEqual(self.call(), "")
        self.tool("write_file", Path="/work/app.ts", Content="y")
        self.tool("run_command", CommandLine="git diff | head -40")
        self.assertIn("확인", self.call())

    def test_documents_failed_edits_and_other_turns_are_ignored(self):
        self.tool("edit_file", Path="/work/README.md")
        self.assertEqual(self.call(), "")
        handle("antigravity", "PostToolUse", {**self.base, "error": "no match", "toolCall": {
            "name": "edit_file", "args": {"Path": "/work/app.py"}}})
        self.assertEqual(self.call(), "")
        self.tool("edit_file", Path="/work/app.py")
        self.assertEqual(self.call(lastUserInput="다음 작업"), "")

    def test_reminders_stop_at_the_limit_within_one_turn(self):
        shown = 0
        for _ in range(LIMIT + 2):
            self.tool("edit_file", Path="/work/app.py")
            shown += bool(self.call())
        self.assertEqual(shown, LIMIT)
        self.base["lastUserInput"] = "새 요청"
        self.tool("edit_file", Path="/work/app.py")
        self.assertTrue(self.call(), "새 턴에서는 다시 셉니다.")

    def test_editing_through_the_shell_is_an_edit_not_a_run(self):
        self.tool("run_command", CommandLine="sed -i '' 's/a/b/' src/app.py")
        self.assertIn("실행하지 않았습니다", self.call())
        self.tool("write_file", Path="/work/app.py", Content="x")
        self.tool("run_command", CommandLine="git commit -am wip")
        self.assertIn("실행하지 않았습니다", self.call(), "커밋은 고친 코드를 실행한 것이 아닙니다.")

    def test_the_same_weakening_is_not_repeated_in_one_turn(self):
        for _ in range(2):
            self.tool("edit_file", Path="/work/tests/test_a.py", Target="assert f() == 1", Replacement="pass")
            self.tool("run_command", CommandLine="pytest")
        self.assertIn("단언", self.call())
        self.tool("edit_file", Path="/work/tests/test_a.py", Target="assert f() == 1", Replacement="pass")
        self.assertNotIn("단언", self.call())

    def test_only_one_notice_is_shown_at_a_time(self):
        self.tool("edit_file", Path="/work/tests/test_a.py", Target="assert f() == 1", Replacement="pass")
        self.assertIn("단언", self.call())
        self.assertIn("실행하지 않았습니다", self.call())
        self.assertEqual(self.call(), "")


if __name__ == "__main__":
    unittest.main()
