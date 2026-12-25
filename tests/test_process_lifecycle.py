"""검증 명령의 중단과 남은 하위 프로세스를 실제 프로세스로 확인합니다."""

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

from gtg.processes import pid_alive, start, terminate
from gtg.runner import execute, status
from gtg.store import Store
from host import WINDOWS, kill


ROOT = Path(__file__).resolve().parents[1]


class ProcessLifecycleTests(unittest.TestCase):
    def setUp(self):
        # 백그라운드 셸이나 nohup 아래에서는 SIGINT 무시가 상속되어 자식도 신호를 받지 않습니다. 기본값으로 맞춥니다.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.state = self.root / "state.sqlite3"
        self.store = Store(self.state)
        self.addCleanup(self.store.close)
        (self.root / "value.txt").write_text("value")

    def task(self, code):
        return self.store.create(self.root, {"schema_version": 1, "goal": "프로세스 종료 확인", "checks": [{
            "id": "process", "criterion": "검증 프로세스 전체가 종료됩니다.", "watch": ["value.txt"],
            "argv": [sys.executable, "-c", code], "timeout_seconds": 10}]})

    def cleanup_group(self, pid):
        """정리 중인 그룹이 우리가 만든 것일 때만 종료합니다.

        검사 프로세스는 새 세션에서 시작하므로 자기 자신이 그룹 리더입니다. 이미 끝난 뒤
        PID가 재사용되면 남의 그룹을 겨냥해 `PermissionError`가 나므로 확인 후 종료합니다.
        """
        if not pid:
            return
        if WINDOWS:
            kill(pid)
            return
        try:
            if os.getpgid(pid) != pid:
                return
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def assert_interruption(self, signum):
        task = self.task("from pathlib import Path; import os,time; Path('ready.tmp').write_text(str(os.getpid())); Path('ready.tmp').replace('ready'); time.sleep(8)")
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen([sys.executable, "-m", "gtg", "--state", str(self.state), "verify", task],
                                       cwd=ROOT, stdout=output, stderr=output, start_new_session=True,
                                       creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            child = None
            try:
                deadline = time.monotonic() + 4
                while not (self.root / "ready").exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue((self.root / "ready").is_file())
                child = int((self.root / "ready").read_text())
                process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signum)
                process.wait(timeout=4)
                self.assertEqual(process.returncode, 128 + signum)
                self.assertEqual(status(self.store, task)["checks"][0]["status"], "interrupted")
                self.assertFalse(pid_alive(child))
            finally:
                self.cleanup_group(child)
                if process.poll() is None:
                    process.kill()
                process.wait()

    @unittest.skipUnless(WINDOWS, "Windows가 다른 프로세스에 보낼 수 있는 중단 신호입니다.")
    def test_ctrl_break_cancels_child_and_records_interruption(self):
        self.assert_interruption(signal.SIGBREAK)

    @unittest.skipIf(WINDOWS, "Windows의 SIGTERM은 신호가 아니라 즉시 종료입니다.")
    def test_sigterm_cancels_child_and_records_interruption(self):
        self.assert_interruption(signal.SIGTERM)

    @unittest.skipIf(WINDOWS, "Ctrl+C는 새 프로세스 그룹에 전달되지 않아 Ctrl+Break로 시험합니다.")
    def test_sigint_cancels_child_and_records_interruption(self):
        self.assert_interruption(signal.SIGINT)

    @unittest.skipIf(WINDOWS, "Windows의 표준 wait에는 이 잠금이 없습니다.")
    def test_termination_does_not_depend_on_the_lock_an_interrupted_wait_left_held(self):
        process = start([sys.executable, "-c", "import time; time.sleep(8)"], cwd=self.root)
        process._waitpid_lock.acquire()
        ending = threading.Thread(target=terminate, args=(process,), daemon=True)
        ending.start()
        ending.join(4)
        self.assertFalse(ending.is_alive(), "남은 잠금을 기다리며 멈췄습니다.")
        self.assertEqual(process.returncode, -signal.SIGKILL)
        self.assertFalse(pid_alive(process.pid))

    def test_successful_parent_with_background_child_is_not_verified(self):
        task = self.task("import subprocess,sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'])")
        try:
            result = execute(self.store, task, "process")
            self.assertEqual(result["status"], "background_processes")
            self.assertFalse(status(self.store, task)["verified"])
        finally:
            row = self.store.connection.execute("SELECT child_pid FROM runs WHERE task_id=?", (task,)).fetchone()
            self.cleanup_group(row[0] if row else None)

    def test_failure_to_record_process_does_not_leave_it_running(self):
        task = self.task("import time; time.sleep(8)")
        captured = []
        def fail(run, pid):
            captured.append(pid)
            raise ValueError("기록 실패 주입")
        try:
            with patch.object(self.store, "attach_process", side_effect=fail):
                result = execute(self.store, task, "process")
            self.assertEqual(result["status"], "error")
            self.assertEqual(len(captured), 1)
            self.assertFalse(pid_alive(captured[0]))
        finally:
            for pid in captured:
                self.cleanup_group(pid)


if __name__ == "__main__":
    unittest.main()
