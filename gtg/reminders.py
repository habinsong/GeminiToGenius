"""코드를 고치고 실행하지 않은 채 다음 모델 호출로 넘어가면 짧게 짚어 줍니다.

검증 설계를 비교한 연구(https://arxiv.org/abs/2610.34577, 2026-12-23 확인)에서 수정 뒤의 시스템
역할 알림은 코딩 과제 정확도를 평균 3~5%p 올리고 출력 토큰은 늘리지 않았으며, 턴마다 네 번에서
멈췄습니다. 모델에 따라 차이가 있었고 Gemini 4와 Claude의 측정값은 아닙니다.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import re

from .notices import folder, load, save
from .tool_output import REDIRECT, SEPARATOR


LIMIT = 4
CODE = frozenset(".py .js .mjs .cjs .jsx .ts .tsx .go .rs .java .kt .swift .c .cc .cpp .h .hpp .cs "
                 ".rb .php .sh .sql .vue .svelte .html .css".split())
READ_ONLY = re.compile(r"(?:ls|cat|head|tail|grep|rg|find|wc|pwd|echo|cd|sed\s+-n|git\s+(?:status|diff|log|show))(?:\s|$)")
REMINDER = ("GTG 자동 확인(사용자 메시지 아님): 코드를 고친 뒤 아직 실행하지 않았습니다. 완료라고 하기 전에 "
            "바꾼 부분을 실제로 쓰는 경로(명령, 시험, 화면)로 실행해 출력과 종료 코드를 확인하고, "
            "실행할 수 없으면 확인하지 못했다고 쓰세요.")


def turn(payload: dict) -> str:
    text = payload.get("lastUserInput")
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest() if isinstance(text, str) else ""


def runs_something(command: str) -> bool:
    segments = (segment.strip() for segment in SEPARATOR.split(REDIRECT.sub(" ", command)))
    return any(segment and not READ_ONLY.match(segment) for segment in segments)


def after_tool(conversation: str, payload: dict):
    """코드 파일 수정은 알림을 걸고, 무언가를 실행한 명령은 풉니다."""
    call = payload.get("toolCall")
    arguments = call.get("args") if isinstance(call, dict) else None
    if not isinstance(arguments, dict) or payload.get("error"):
        return
    name, target, command = call.get("name"), arguments.get("Path"), arguments.get("CommandLine")
    if name in ("write_file", "edit_file") and isinstance(target, str) and Path(target).suffix.lower() in CODE:
        armed = True
    elif name == "run_command" and isinstance(command, str) and runs_something(command):
        armed = False
    else:
        return
    try:
        path = folder() / conversation
        record = load(path)
        count, was_armed = state(record, turn(payload))
        if was_armed != armed:
            record["edit"] = [turn(payload), count, armed]
            save(path, record)
    except (OSError, RuntimeError):
        return


def state(record: dict, key: str) -> tuple[int, bool]:
    """이번 턴에 알린 횟수와 알림 대기 여부입니다. 다른 턴의 기록은 버립니다."""
    saved = record.get("edit")
    if isinstance(saved, list) and len(saved) == 3 and saved[0] == key and type(saved[1]) is int:
        return saved[1], saved[2] is True
    return 0, False


def due(conversation: str, payload: dict) -> str:
    """이번 호출에 넣을 알림이 있으면 돌려줍니다. 기록이 없는 대화에서는 읽지 않습니다."""
    try:
        path = folder() / conversation
        if not path.is_file():
            return ""
        record = load(path)
        key = turn(payload)
        count, armed = state(record, key)
        if not armed or count >= LIMIT:
            return ""
        record["edit"] = [key, count + 1, False]
        save(path, record)
        return REMINDER
    except (OSError, RuntimeError):
        return ""
