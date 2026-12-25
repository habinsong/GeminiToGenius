"""막혔다는 증거가 반복될 때만 한 번 알리고, 풀렸거나 일시적인 오류에는 알리지 않는지 확인합니다."""

from pathlib import Path
import tempfile
import unittest

from gtg.hooks import handle
from isolated_cache import isolate_cache


DENIED = "touch: /srv/app/data.db: Permission denied"


class ImpasseTests(unittest.TestCase):
    def setUp(self):
        isolate_cache(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = {"conversationId": "stuck", "workspacePaths": [str(Path(temporary.name).resolve())],
                     "lastUserInput": "배포해줘"}

    def run_command(self, command, output, code=1):
        handle("antigravity", "PostToolUse", {**self.base, "stepIdx": 1, "error": "", "toolCall": {
            "name": "run_command", "args": {"CommandLine": command}},
            "result": f"Command exited with code {code}.\n\nCommand output:\n{output}\n"})

    def call(self, **changes):
        response = handle("antigravity", "PreInvocation", {**self.base, "invocationNum": 1, **changes})
        return "".join(step["systemMessage"]["systemMessage"] for step in response.get("injectSteps", []))

    def test_repeated_denial_on_one_path_is_told_once(self):
        for number, command in enumerate(("touch /srv/app/data.db", "chmod u+w /srv/app/data.db", "cp x /srv/app/data.db")):
            self.assertEqual(self.call(), "", f"{number}번째까지는 증거가 부족합니다.")
            self.run_command(command, DENIED)
        message = self.call()
        for expected in ("/srv/app/data.db", "권한 거부", "3번", "필요한 도움", "다시 시작할 조건"):
            self.assertIn(expected, message)
        self.run_command("mv x /srv/app/data.db", DENIED)
        self.assertEqual(self.call(), "")

    def test_windows_denials_are_recognized(self):
        for output in ("Set-Content : Access to the path 'C:\\Windows\\app.ini' is denied.",
                       "PermissionError: [WinError 5] 액세스가 거부되었습니다: 'C:\\Windows\\app.ini'",
                       "C:\\Windows\\app.ini\n액세스가 거부되었습니다. C:\\Windows\\app.ini"):
            self.run_command("Set-Content C:\\Windows\\app.ini x", output)
        message = self.call()
        self.assertIn("C:\\Windows\\app.ini", message)
        self.assertIn("권한 거부", message)
        self.run_command("sc.exe create x", "요청한 작업을 수행하려면 권한 상승이 필요합니다.")
        self.assertIn("관리자 권한", self.call())

    def test_different_paths_do_not_add_up(self):
        for name in "abcd":
            self.run_command(f"touch /srv/{name}", f"touch: /srv/{name}: Permission denied")
        self.assertEqual(self.call(), "")

    def test_success_on_the_path_clears_the_evidence(self):
        for _ in range(2):
            self.run_command("./deploy.sh", "zsh: permission denied: ./deploy.sh")
        self.run_command("chmod +x ./deploy.sh", "", code=0)
        self.run_command("./deploy.sh", "zsh: permission denied: ./deploy.sh")
        self.assertEqual(self.call(), "")

    def test_read_only_and_full_disks_need_two_and_sudo_needs_one(self):
        self.run_command("touch /ro/a", "touch: /ro/a: Read-only file system")
        self.assertEqual(self.call(), "")
        self.run_command("cp b /ro/a", "cp: /ro/a: Read-only file system")
        self.assertIn("읽기 전용", self.call())
        self.run_command("sudo make install", "sudo: a password is required")
        self.assertIn("관리자 암호", self.call())

    def test_the_same_failing_run_is_told_at_the_third_time(self):
        for seconds in (1, 2, 3):
            self.assertEqual(self.call(), "")
            self.run_command("pytest -q", f"FAILED test_a.py::test_x - assert 1 == 2\n1 failed in 0.{seconds}s")
        self.assertIn("같은 출력으로 3번", self.call())

    def test_progress_and_transient_errors_and_searches_are_not_loops(self):
        for name in "xyz":
            self.run_command("pytest -q", f"FAILED test_a.py::test_{name}")
        for _ in range(4):
            self.run_command("curl https://example.invalid", "curl: (7) Connection refused")
            self.run_command("grep -r missing src", "")
        self.assertEqual(self.call(), "")

    def test_a_success_in_between_restarts_the_count(self):
        for code in (1, 1, 0, 1, 1):
            self.run_command("pytest -q", "FAILED test_a.py::test_x" if code else "1 passed", code=code)
            self.assertEqual(self.call(), "")

    def test_a_new_request_starts_over(self):
        for _ in range(2):
            self.run_command("touch /srv/app/data.db", DENIED)
        self.base["lastUserInput"] = "다시 해봐"
        self.run_command("touch /srv/app/data.db", DENIED)
        self.assertEqual(self.call(), "")

    def test_denied_edits_count_too(self):
        for _ in range(3):
            handle("antigravity", "PostToolUse", {**self.base, "error": "open file: permission denied", "toolCall": {
                "name": "write_file", "args": {"Path": "/srv/app/a.py", "Content": "x"}}})
        self.assertIn("/srv/app/a.py", self.call())

    def test_huge_outputs_are_scanned_within_the_hook_limit(self):
        import time

        output = "\n".join(f"find: /private/x{index}: Permission denied" for index in range(120_000))
        started = time.perf_counter()
        self.run_command("find / -name a", output)
        self.assertLess(time.perf_counter() - started, 2)
        self.assertEqual(self.call(), "")


if __name__ == "__main__":
    unittest.main()
