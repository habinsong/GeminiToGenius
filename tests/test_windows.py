"""Windows에서 훅, 잠금, 링크, 프로세스 묶음이 실제로 동작하는지 확인합니다."""

import _thread
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from gtg import links, locks, output, package, processes
from gtg.install import doctor, install, uninstall
from gtg.notices import save
from gtg.spec import evidential, relative
from host import ROOT, WINDOWS, junction
from isolated_cache import isolate_cache


class HookCommandTests(unittest.TestCase):
    """명령 문자열은 어느 운영체제에서나 같은 규칙으로 만듭니다."""

    def test_each_host_shell_gets_a_command_it_can_start(self):
        runner, python = Path("run.py"), r"C:\a b\python.exe"
        self.assertEqual(package.hook_command("antigravity", runner, "Stop", python),
                         r'@"C:\a b\python.exe" -S -E "run.py" hook antigravity Stop'.replace(
                             "-S -E", " ".join(package.INTERPRETER[1:])))
        self.assertTrue(package.hook_command("gemini-cli", runner, "AfterAgent", r"C:\it's\python.exe").startswith(
            r"& 'C:\it''s\python.exe' "))
        self.assertTrue(package.hook_command("antigravity", runner, "Stop", None).startswith("python3 "))


class LockTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "lock"

    def descriptor(self):
        found = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, found)
        return found

    def test_second_holder_waits_and_the_file_stays_readable(self):
        first, second = self.descriptor(), self.descriptor()
        os.write(first, b"record")
        self.assertTrue(locks.acquire(first))
        self.assertFalse(locks.acquire(second))
        self.assertEqual(self.path.read_bytes(), b"record", "잠긴 동안에도 다른 프로세스가 내용을 읽어야 합니다.")
        with self.assertRaises(TimeoutError):
            locks.wait(second, 0.05)
        timer = threading.Timer(0.1, locks.release, (first,))
        timer.start()
        locks.wait(second, 5)
        timer.join()
        self.assertFalse(locks.acquire(first))
        self.assertEqual(os.lseek(first, 0, os.SEEK_CUR), len(b"record"), "잠그면서 읽고 쓸 위치를 옮기지 않습니다.")


class NoticeTests(unittest.TestCase):
    def test_failed_replacement_leaves_no_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "conversation"
            with patch("gtg.notices.os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                save(path, {"a": 1})
            self.assertEqual(list(Path(directory).iterdir()), [])


@unittest.skipUnless(WINDOWS, "Windows 전용 동작입니다.")
class WindowsTests(unittest.TestCase):
    def setUp(self):
        isolate_cache(self)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "한글 공백 & 100% (1)"
        self.root.mkdir()

    def test_installed_hook_commands_run_through_the_host_shells(self):
        shells = {"antigravity": lambda command: f'cmd /c {command}',
                  "antigravity-cli": lambda command: f'cmd /d /s /c "{command}"',
                  "gemini-cli": lambda command: ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]}
        agy = {"conversationId": "windows", "workspacePaths": [str(self.root)], "invocationNum": 0}
        cli = {"session_id": "windows", "cwd": str(self.root), "hook_event_name": "BeforeAgent", "prompt": "고쳐 줘"}
        for platform, shell in shells.items():
            with self.subTest(platform=platform):
                target = Path(install(ROOT, self.root, platform, "global")["target"])
                self.assertTrue(doctor(self.root, platform, "global")["ok"])
                hooks = json.loads((target / ("hooks/hooks.json" if platform == "gemini-cli" else "hooks.json")).read_text(encoding="utf-8"))
                event = "BeforeAgent" if platform == "gemini-cli" else "PreInvocation"
                command = next(text for text in self.commands(hooks) if text.endswith(" " + event))
                done = subprocess.run(shell(command), input=json.dumps(cli if platform == "gemini-cli" else agy).encode(),
                                      cwd=self.root, capture_output=True, timeout=30)
                self.assertEqual((done.returncode, done.stderr), (0, b""))
                answer = json.dumps(json.loads(done.stdout), ensure_ascii=False)
                self.assertIn("한글 공백 & 100% (1)", answer)
                self.assertIn("python.exe", answer, "모델이 쓸 실제 Python을 알려야 합니다.")
                uninstall(self.root, platform, "global")

    def commands(self, value):
        if isinstance(value, dict):
            if isinstance(value.get("command"), str):
                yield value["command"]
            value = list(value.values())
        for item in value if isinstance(value, list) else []:
            yield from self.commands(item)

    def test_doctor_reports_a_removed_interpreter(self):
        with patch("gtg.package.interpreter", return_value=str(self.root / "python.exe")):
            package.build(ROOT, self.root / "package", self.root / "package", "antigravity")
        with self.assertRaisesRegex(ValueError, "다시 설치"):
            package.verify(self.root / "package")

    def test_junctions_count_as_links(self):
        (self.root / "real").mkdir()
        junction(self.root / "linked", self.root / "real")
        self.addCleanup(os.rmdir, self.root / "linked")
        self.assertTrue(links.is_link(self.root / "linked"))
        self.assertTrue(links.through_link(self.root / "linked" / "inside.txt"))
        self.assertFalse(links.through_link(self.root / "real"))

    def test_names_that_open_another_file_are_refused(self):
        for name in ("/etc", "C:/Windows", "C:notes.txt", r"\notes.txt", ".env.", ".env ", ".env::$DATA", "notes.txt:stream",
                     "ENV~1", "GIT~1/config"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                relative(name)
        self.assertEqual(relative(r"src\app.py").as_posix(), "src/app.py")
        for program in (r"C:\Windows\System32\where\echo.exe", "echo.exe", r"C:\Git\usr\bin\true.exe"):
            with self.subTest(program=program), self.assertRaises(ValueError):
                evidential({"checks": [{"argv": [program]}]})

    def run_check(self, argv, **options):
        process = processes.start(argv, cwd=self.root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, **options)
        self.addCleanup(processes.terminate, process)
        return process

    def test_program_names_resolve_the_way_a_shell_would(self):
        (self.root / "gradlew.bat").write_text("@exit /b 7\n")
        self.assertEqual(self.run_check(["./gradlew", "test"]).wait(20), 7)
        self.assertEqual(self.run_check(["python3", "-c", "raise SystemExit(5)"]).wait(20), 5)
        (self.root / "git.bat").write_text("@exit /b 9\n")
        with patch.object(os, "getcwd", return_value=str(self.root)):
            self.assertNotEqual(processes.find_program("git"), str(self.root / "git.bat"), "작업공간의 파일이 먼저 실행되면 안 됩니다.")

    def test_grandchildren_belong_to_the_check_and_end_with_it(self):
        inner = "import time; time.sleep(30)"
        middle = f"import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', {inner!r}]).pid)"
        with tempfile.TemporaryFile() as stream:
            process = processes.start([sys.executable, "-c", middle], cwd=self.root, stdin=subprocess.DEVNULL, stdout=stream,
                                      stderr=subprocess.DEVNULL)
            self.assertEqual(process.wait(20), 0)
            stream.seek(0)
            grandchild = int(stream.read())
        self.assertTrue(processes.pid_alive(grandchild))
        self.assertTrue(processes.group_alive(process))
        processes.terminate(process)
        self.assertFalse(processes.group_alive(process))
        self.assertFalse(processes.pid_alive(grandchild))

    def test_logs_mixing_two_encodings_stay_readable(self):
        self.assertEqual(output.decode("첫 줄\r\n".encode() + b"\xff\n"), output.decode("첫 줄\r\n".encode()) + b"\xff".decode("mbcs", "replace") + "\n")

    def test_finished_check_is_not_reported_as_leaving_processes(self):
        for _ in range(30):
            process = self.run_check([sys.executable, "-S", "-c", "import subprocess, sys; subprocess.run([sys.executable, '-S', '-c', ''])"])
            self.assertEqual(process.wait(20), 0)
            self.assertFalse(processes.group_alive(process))

    def test_interrupt_does_not_wait_for_the_check_to_end(self):
        def late(signum, frame):
            # 나눠 기다리는 시간이 지난 뒤에 중단을 처리하게 합니다. Python 3.10의 표준 wait는 여기서 멈췄습니다.
            time.sleep(0.15)
            raise KeyboardInterrupt

        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, late))
        process = self.run_check([sys.executable, "-c", "import time; time.sleep(8)"])
        started = time.monotonic()
        threading.Timer(0.3, _thread.interrupt_main).start()
        with self.assertRaises(KeyboardInterrupt):
            process.wait(timeout=6)
        self.assertLess(time.monotonic() - started, 3)

    def test_timeout_is_measured_from_the_start(self):
        process = self.run_check([sys.executable, "-c", "import time; time.sleep(30)"])
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            process.wait(0.5)
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
