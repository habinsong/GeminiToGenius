"""검사 명령을 하위 프로세스까지 한 묶음으로 시작하고 끝냅니다.

POSIX는 새 세션의 프로세스 그룹을, Windows는 Job Object를 씁니다. 두 방식 모두 명령이 끝난 뒤에 남은
하위 프로세스를 알아보고 함께 종료합니다. Windows에서는 GTG가 갑자기 죽어도 묶음이 함께 끝납니다.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

if os.name == "nt":
    from .windows_job import Job, process_exists, wait_for

# 프로그램이 끝난 직후에는 콘솔 창 프로세스처럼 함께 끝나는 중인 것이 남아 있을 수 있습니다.
ENDING_SECONDS = 0.5
# Windows의 대기 함수는 Ctrl+C로 깨어나지 않으므로 짧게 나눠 기다립니다.
WAIT_SLICE = 0.1


class Process(subprocess.Popen):
    """Windows에서는 하위 프로세스를 묶는 Job을 함께 가집니다."""

    job = None
    lingering = False

    def wait(self, timeout: float | None = None) -> int:
        if os.name != "nt":
            return super().wait(timeout)
        # 표준 wait는 중단을 받으면 남은 시간만큼 더 기다립니다. Python 3.10은 그 시간이 음수이면 끝없이 기다립니다.
        deadline = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            left = WAIT_SLICE if deadline is None else min(WAIT_SLICE, deadline - time.monotonic())
            if left <= 0:
                raise subprocess.TimeoutExpired(self.args, timeout)
            wait_for(int(self._handle), left)
        return self.returncode


def start(argv: list[str], *, cwd: Path, pass_fds: tuple[int, ...] = (), **options) -> Process:
    if os.name != "nt":
        return Process(argv, cwd=cwd, start_new_session=True, pass_fds=pass_fds, **options)
    options["env"] = windows_environment(options.get("env") or os.environ)
    # 멈춘 채로 만들고 묶음에 넣은 뒤 깨웁니다. 먼저 실행하면 그 사이에 만든 하위 프로세스가 묶음에서 빠집니다.
    job = Job()
    try:
        process = Process(windows_argv(argv, Path(cwd)), cwd=cwd,
                          creationflags=Job.SUSPENDED | subprocess.CREATE_NEW_PROCESS_GROUP, **options)
    except BaseException:
        job.close()
        raise
    process.job = job
    try:
        job.adopt(int(process._handle))
    except BaseException:
        process.kill()
        process.wait()
        job.close()
        raise
    return process


def windows_environment(env) -> dict:
    """Windows에서 검사 결과가 달라지는 두 가지를 맞춥니다. 사용자가 정한 값은 그대로 둡니다.

    Python의 파이프 출력은 지역 코드 페이지라 로그의 한글이 깨집니다. 빌드 도구가 다음 빌드를 위해 남겨 두는
    서버는 Windows에서 묶음을 벗어나지 못해, 끝난 빌드가 백그라운드 프로세스를 남긴 것으로 보입니다.
    """
    env = dict(env)
    for name, value in (("PYTHONIOENCODING", "utf-8"), ("MSBUILDDISABLENODEREUSE", "1"), ("UseSharedCompilation", "false")):
        env.setdefault(name, value)
    if "org.gradle.daemon" not in env.get("GRADLE_OPTS", ""):
        env["GRADLE_OPTS"] = (env.get("GRADLE_OPTS", "") + " -Dorg.gradle.daemon=false").strip()
    return env


def find_program(name: str) -> str | None:
    """PATH의 절대 경로에서만 실행 파일을 찾습니다.

    Windows는 이름만 주면 현재 폴더를 먼저 찾으므로, 작업공간에 있는 같은 이름의 파일이 실행될 수 있습니다.
    """
    if os.name != "nt":
        return shutil.which(name)
    extensions = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";")
    names = [name] if Path(name).suffix.upper() in map(str.upper, extensions) else [name + end for end in extensions if end]
    folders = [Path(folder) for folder in os.get_exec_path() if folder and Path(folder).is_absolute()]
    return next((str(folder / item) for folder in folders for item in names if (folder / item).is_file()), None)


def windows_argv(argv: list[str], cwd: Path) -> list[str]:
    """실행 파일 이름을 Windows가 시작할 수 있는 경로로 바꿉니다.

    `npm`은 실제로 npm.cmd이고 `./gradlew`는 작업 폴더 기준이라 이름 그대로는 시작하지 못합니다. python3는
    없거나, 있어도 설치 안내만 여는 Microsoft Store 별칭인 경우가 많아 지금 실행 중인 Python으로 대신합니다.
    """
    name = argv[0]
    if any(mark in name for mark in "/\\"):
        extensions = ["", *os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";")]
        found = next((str(cwd / (name + end)) for end in extensions
                      if (cwd / (name + end)).is_file() and (end or Path(name).suffix)), None)
    else:
        found = find_program(name)
        if name.casefold() in {"python", "python3", "python.exe", "python3.exe"} and (
                found is None or "windowsapps" in found.casefold()):
            found = sys.executable
    return [found or name, *argv[1:]]


def group_alive(process: subprocess.Popen) -> bool:
    """명령이나 명령이 띄운 하위 프로세스가 남아 있으면 참입니다."""
    if os.name != "posix":
        job = getattr(process, "job", None)
        if process.poll() is None:
            return True
        # 남은 것을 한 번 확인했으면 다시 기다리지 않습니다. 그 사이에 하위 프로세스가 파일을 바꿀 수 있습니다.
        deadline = time.monotonic() + (0 if process.lingering else ENDING_SECONDS)
        while job and job.active():
            if time.monotonic() >= deadline:
                process.lingering = True
                return True
            time.sleep(0.01)
        return False
    try:
        os.killpg(process.pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # 재사용된 PID가 다른 사용자의 프로세스를 가리킵니다. 우리가 만든 그룹이 아닙니다.
        return False
    return True


def terminate(process: subprocess.Popen):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            # 남의 프로세스 그룹은 종료하지 않습니다.
            pass
        reap(process)
        return
    if getattr(process, "job", None):
        process.job.terminate()
        deadline = time.monotonic() + 5
        while process.job.active() and time.monotonic() < deadline:
            time.sleep(0.01)
    else:
        process.kill()
    process.wait()


def reap(process: subprocess.Popen):
    """종료 상태를 직접 거둡니다.

    중단 신호가 표준 wait의 내부 잠금을 잡은 직후에 오면 잠금이 풀리지 않아 다음 wait가 끝나지 않습니다
    (https://bugs.python.org/issue25960, 2026-12-25 확인).
    """
    while process.returncode is None:
        try:
            pid, status = os.waitpid(process.pid, 0)
        except ChildProcessError:
            # 중단된 wait가 이미 거두고 상태를 남기지 못했습니다.
            process.returncode = -signal.SIGKILL
        else:
            if pid == process.pid:
                process.returncode = os.waitstatus_to_exitcode(status)


def pid_alive(pid: int) -> bool:
    """PID만으로는 신원을 확인하지 못합니다. 잠금 기록이 없는 예전 실행에만 씁니다."""
    if os.name == "nt":
        # Windows의 os.kill(pid, 0)은 확인이 아니라 Ctrl+C를 보냅니다.
        return process_exists(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # 다른 사용자의 프로세스입니다. 이 상태 파일을 만든 검사는 여기에 해당하지 않습니다.
        return False
    return True
