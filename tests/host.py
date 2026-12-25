"""운영체제마다 다른 명령과 신호를 같은 시험에서 쓰도록 맞춥니다."""

import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
# Python을 거치지 않고 바로 성공하는 명령입니다.
SUCCEED = ["cmd", "/d", "/c", "exit 0"] if WINDOWS else ["/bin/sh", "-c", "exit 0"]
# 사용자가 실행하는 설치 명령입니다.
INSTALLER = [sys.executable, str(ROOT / "scripts/install.py")] if WINDOWS else ["bash", str(ROOT / "scripts/install.sh")]
# os.kill(os.getpid(), 9)로 정리할 틈 없이 끝난 프로세스의 종료 코드입니다. Windows에는 신호가 없어 9 그대로입니다.
CRASHED = 9 if WINDOWS else -9


def fake_program(folder: Path, name: str, source: str) -> Path:
    """PATH에서 name으로 부를 수 있는 가짜 프로그램입니다. source는 Python 코드입니다."""
    folder.mkdir(exist_ok=True)
    (folder / f"fake_{name}.py").write_text(source, encoding="utf-8")
    launcher = folder / (name + ".cmd" if WINDOWS else name)
    launcher.write_text(f'@"{sys.executable}" -X utf8 "%~dp0fake_{name}.py" %*\n' if WINDOWS else
                        f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake_{name}.py" "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)
    return launcher


def empty_files(folder: Path, count: int, suffix: str):
    """개수 상한을 넘기는 시험용 빈 파일입니다. 내용을 쓰지 않아 Windows에서도 빨리 만듭니다."""
    folder.mkdir(exist_ok=True)
    for index in range(count):
        os.close(os.open(folder / f"f{index:05d}{suffix}", os.O_CREAT | os.O_WRONLY))


def kill(pid: int):
    try:
        os.kill(pid, 9)
    except OSError:
        pass


def junction(link: Path, target: Path):
    """관리자 권한 없이 만들 수 있는 Windows의 폴더 링크입니다."""
    subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
