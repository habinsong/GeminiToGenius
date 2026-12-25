"""도구 결과를 보고 다음 모델 호출에서 짧게 짚어 줄 것을 정합니다.

짚는 것은 세 가지입니다. 시험을 약화시킨 수정, 막혔다는 증거의 반복, 고친 뒤 실행하지 않은 코드입니다.
검증 설계를 비교한 연구(https://arxiv.org/abs/2610.34577, 2026-12-23 확인)에서 수정 뒤의 시스템
역할 알림은 코딩 과제 정확도를 평균 3~5%p 올리고 출력 토큰은 늘리지 않았으며, 턴마다 네 번에서
멈췄습니다. 모델에 따라 차이가 있었고 Gemini 4와 Claude의 측정값은 아닙니다. 훅 문구는 필요할 때만
넣어야 하고, Claude는 도구 결과 뒤에 하네스 문구가 자주 붙으면 주입으로 의심할 수 있어 두세 번에서
멈추라고 안내하므로 턴마다 두 번까지만 넣습니다
(https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-5,
2026-12-23 확인).
"""

from __future__ import annotations

from pathlib import Path

from .digests import sha256
from .notices import folder, load, save

# 모델 호출마다 실행되므로 정규식이 많은 모듈은 실제로 쓰는 함수 안에서 불러옵니다.

LIMIT = 2
CODE = frozenset(".py .js .mjs .cjs .jsx .ts .tsx .go .rs .java .kt .swift .c .cc .cpp .h .hpp .cs "
                 ".rb .php .sh .sql .vue .svelte .html .css".split())
REMINDER = ("GTG 자동 확인(사용자 메시지 아님): 코드를 고친 뒤 아직 실행하지 않았습니다. 완료라고 하기 전에 "
            "바꾼 부분을 실제로 쓰는 경로(명령, 시험, 화면)로 실행해 출력과 종료 코드를 확인하고, "
            "실행할 수 없으면 확인하지 못했다고 쓰세요.")
TAMPERED = ("GTG 자동 확인(사용자 메시지 아님): 방금 {change}. 요청이 그 검사를 바꾸라는 것이 아니면 "
            "되돌리고 구현을 고치세요. 의도한 변경이면 완료 보고에 이유를 쓰세요.")
RECORD = "turn"


def turn(payload: dict) -> str:
    text = payload.get("lastUserInput")
    return sha256(text.encode("utf-8", "replace")).hexdigest() if isinstance(text, str) else ""


def state(record: dict, key: str) -> dict:
    """이번 턴의 기록입니다. 다른 턴의 기록과 깨진 기록은 버립니다."""
    saved = record.get(RECORD)
    if (isinstance(saved, dict) and saved.get("key") == key and type(saved.get("shown")) is int
            and isinstance(saved.get("stuck"), dict)):
        return saved
    return {"key": key, "shown": 0, "armed": False, "change": None, "seen": None, "stuck": {}}


def after_tool(conversation: str, payload: dict):
    """코드 수정은 알림을 걸고 실행은 풉니다. 시험을 약화시킨 수정과 막힘의 증거도 적어 둡니다."""
    call = payload.get("toolCall")
    arguments = call.get("args") if isinstance(call, dict) else None
    if not isinstance(arguments, dict):
        return
    name, target, command = call.get("name"), arguments.get("Path"), arguments.get("CommandLine")
    error, result = payload.get("error"), payload.get("result")
    try:
        path = folder() / conversation
        record = load(path)
        now = state(record, turn(payload))
        if name == "run_command" and isinstance(command, str):
            changed = after_command(now, command, f"{error or ''}\n{result if isinstance(result, str) else ''}", bool(error))
        elif name in ("write_file", "edit_file") and isinstance(target, str):
            changed = after_edit(now, name, target, arguments, error)
        else:
            return
        if changed:
            record[RECORD] = now
            save(path, record)
    except (OSError, RuntimeError):
        return


def after_command(now: dict, command: str, output: str, error: bool) -> bool:
    from .impasse import observe
    from .shell_commands import effect
    from .tool_output import EXIT

    code = EXIT.search(output[:400])
    failed = error or bool(code and code[1] != "0")
    done, changed = effect(command, CODE), False
    if failed or now["stuck"].get("counts"):
        changed = observe(now["stuck"], command, output, failed, done == "run")
    if done and not error and now["armed"] != (done == "edit"):
        now["armed"] = done == "edit"
        changed = True
    return changed


def after_edit(now: dict, name: str, target: str, arguments: dict, error: object) -> bool:
    changed = False
    if error or now["stuck"].get("counts"):
        from .impasse import observe

        changed = observe(now["stuck"], target, " ".join([*str(error or "").split(), target]), bool(error))
    if error:
        return changed
    if Path(target).suffix.lower() not in CODE:
        return changed
    from .tamper import weakened

    change = weakened(name, arguments)
    # 의도한 시험 정리에서 같은 파일을 여러 번 다시 써도 같은 말은 한 번만 합니다.
    change = None if change == now.get("seen") else change
    changed = changed or bool(change) or not now["armed"]
    now["armed"], now["change"] = True, change or now["change"]
    return changed


def due(conversation: str, payload: dict) -> str:
    """이번 호출에 넣을 알림이 있으면 하나만 돌려줍니다. 기록이 없는 대화에서는 읽지 않습니다."""
    try:
        path = folder() / conversation
        if not path.is_file():
            return ""
        record = load(path)
        now = state(record, turn(payload))
        if now["shown"] >= LIMIT:
            return ""
        # 시험 약화, 막힘, 미실행 순서로 하나만 넣고 나머지는 다음 호출까지 남겨 둡니다.
        if now["change"]:
            message = TAMPERED.format(change=now["change"])
            now["seen"], now["change"] = now["change"], None
        else:
            message = ""
            if now["stuck"].get("pending"):
                from .impasse import take

                message = take(now["stuck"])
            if not message and now["armed"]:
                message, now["armed"] = REMINDER, False
        if message:
            now["shown"] += 1
            record[RECORD] = now
            save(path, record)
        return message
    except (OSError, RuntimeError):
        return ""
