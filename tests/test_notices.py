"""대화에 남는 안내를 반복해서 넣지 않되, 필요할 때는 다시 넣는지 확인합니다."""

import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest

from gtg.hooks import handle
from gtg.lessons import record
from gtg.notices import REFRESH_STEPS, folder
from gtg.sessions import Sessions, key
from gtg.store import Store
from isolated_cache import isolate_cache


def text(response: dict) -> str:
    return "".join(step["systemMessage"]["systemMessage"] for step in response.get("injectSteps", []))


class NoticeTests(unittest.TestCase):
    def setUp(self):
        isolate_cache(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "source.py").write_text("value = 1\n", encoding="utf-8")

    def turn(self, conversation="one", steps=2):
        return handle("antigravity", "PreInvocation", {"conversationId": conversation, "workspacePaths": [str(self.root)],
                                                       "invocationNum": 0, "initialNumSteps": steps})

    def test_unchanged_notice_is_not_repeated_in_the_same_conversation(self):
        self.assertIn("GTG 호스트 메타데이터", text(self.turn(steps=2)))
        self.assertEqual(self.turn(steps=12), {}, "이미 대화에 있는 안내는 다시 넣지 않습니다.")
        self.assertIn("GTG 호스트 메타데이터", text(self.turn("two")), "다른 대화는 따로 받습니다.")

    def test_only_the_changed_part_is_sent(self):
        self.turn()
        record(self.root, "빌드는 make build가 아니라 python3 build.py입니다.", ["source.py"])
        later = text(self.turn(steps=12))
        self.assertIn("python3 build.py", later)
        self.assertNotIn("GTG 호스트 메타데이터", later)

    def test_notice_returns_after_long_growth_or_a_shorter_history(self):
        self.turn(steps=20)
        self.assertEqual(self.turn(steps=20 + REFRESH_STEPS - 1), {})
        self.assertIn("메타데이터", text(self.turn(steps=20 + REFRESH_STEPS)), "압축됐을 수 있는 길이입니다.")
        self.assertIn("메타데이터", text(self.turn(steps=5)), "궤적이 줄면 앞의 안내가 없을 수 있습니다.")

    def test_unchanged_task_state_is_sent_once_and_again_when_it_changes(self):
        store = Store(self.root / ".gtg/state.sqlite3")
        self.addCleanup(store.close)
        task = store.create(self.root, {"schema_version": 1, "goal": "검증", "checks": [{
            "id": "check", "criterion": "읽을 수 있어야 합니다.", "watch": ["source.py"],
            "argv": [sys.executable, "-c", "import sys; sys.exit(1)"]}]})
        self.turn()
        Sessions(store).bind(key("antigravity", "one"), task)
        first = text(self.turn(steps=10))
        self.assertIn('"check":"pending"', first)
        self.assertNotIn("GTG 호스트 메타데이터", first)
        self.assertEqual(self.turn(steps=20), {})
        run = store.begin(task, "check")
        store.finish(run, {"status": "failed", "returncode": 1})
        self.assertIn('"check":"failed"', text(self.turn(steps=30)))

    def test_record_keeps_no_plain_text_and_survives_damage(self):
        self.turn()
        [saved] = folder().iterdir()
        self.assertNotIn(str(self.root), saved.read_text(encoding="utf-8"))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
        saved.write_bytes(b"\xff not json")
        self.assertIn("메타데이터", text(self.turn(steps=3)))
        self.assertEqual(self.turn(steps=4), {}, "깨진 기록은 새로 써야 합니다.")

    def test_unwritable_cache_still_delivers_the_notice(self):
        blocker = self.root / "blocker"
        blocker.write_text("파일이라 폴더를 만들 수 없습니다.", encoding="utf-8")
        os.environ["XDG_CACHE_HOME"] = str(blocker)
        for _ in range(2):
            self.assertIn("메타데이터", text(self.turn()))

    def test_gemini_cli_keeps_receiving_the_context_each_turn(self):
        payload = {"session_id": "one", "cwd": str(self.root), "hook_event_name": "BeforeAgent"}
        for _ in range(2):
            self.assertIn("additionalContext", handle("gemini-cli", "BeforeAgent", payload)["hookSpecificOutput"])


if __name__ == "__main__":
    unittest.main()
