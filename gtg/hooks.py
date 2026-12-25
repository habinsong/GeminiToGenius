"""공식 호스트 이벤트의 진입점입니다. 모델 호출은 하지 않습니다.

모델을 부를 때마다 실행되므로 상태를 읽을 일이 없는 호출은 가벼운 모듈만 불러오고
끝냅니다. SQLite와 검사 상태 모듈은 작업 상태가 실제로 있을 때 불러옵니다.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from .platforms import EVENTS, antigravity, session_id, session_key


STOP_EVENTS = frozenset({"Stop", "AfterAgent"})
# 도구 훅은 줄일 대상인 큰 출력을 통째로 받으므로 입력 상한이 따로 큽니다.
INPUT_LIMIT, TOOL_INPUT_LIMIT = 256 * 1024, 8 * 1024 * 1024
# 설치 패키지에서는 gtg/ 옆에 run.py가 있습니다. 저장소 원본에는 없으므로 이때는 알리지 않습니다.
RUNNER = Path(__file__).resolve().parents[1] / "run.py"
UNREADABLE = ("GTG가 현재 작업 상태를 읽지 못했습니다. 이번 턴에는 등록된 완료 조건이 적용되지 "
              "않습니다. 검증이 필요하면 작업 상태를 직접 확인하고 필요하면 다시 등록하세요.")


def parse(platform: str, event: str, payload: dict) -> tuple[str, tuple[Path, ...]]:
    """호스트 세션 식별자와 작업공간을 확인합니다. 계약과 다르면 거부합니다."""
    if platform not in EVENTS or event not in EVENTS[platform] or not isinstance(payload, dict):
        raise ValueError("지원하지 않는 훅 이벤트 또는 입력입니다.")
    if antigravity(platform):
        paths = payload.get("workspacePaths")
        if not isinstance(paths, list):
            raise ValueError("작업공간 경로가 필요합니다.")
        session = session_id(payload.get("conversationId"))
        if event == "Stop" and (type(payload.get("fullyIdle")) is not bool
                                or not isinstance(payload.get("terminationReason"), str)
                                or type(payload.get("executionNum")) is not int):
            raise ValueError("Stop 종료 메타데이터가 올바르지 않습니다.")
    else:
        session = session_id(payload.get("session_id"))
        paths = [payload.get("cwd")]
        if payload.get("hook_event_name") != event:
            raise ValueError("훅 이벤트 이름이 일치하지 않습니다.")
        if event == "AfterAgent" and type(payload.get("stop_hook_active")) is not bool:
            raise ValueError("재시도 메타데이터가 필요합니다.")
    roots = set()
    for raw_root in paths:
        if not isinstance(raw_root, str) or not Path(raw_root).is_absolute():
            raise ValueError("절대 작업공간 경로가 필요합니다.")
        root = Path(raw_root).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("작업공간이 폴더가 아닙니다.")
        roots.add(root)
    return session, tuple(sorted(roots))


def allow_stop(platform: str) -> dict:
    return {"decision": "stop"} if antigravity(platform) else {}


def context(platform: str, message: str) -> dict:
    """호스트의 안내 주입 형식입니다.

    Antigravity의 ephemeralMessage는 폐기되어 systemMessage 객체를 씁니다
    (https://antigravity.google/docs/hooks, 2026-12-23 확인).
    """
    return ({"injectSteps": [{"systemMessage": {"systemMessage": message}}]} if antigravity(platform)
            else {"hookSpecificOutput": {"additionalContext": message}})


def announce(platform: str, session: str, payload: dict, parts: dict) -> dict:
    """턴 시작 안내를 한 번에 넣습니다. 대화에 남는 호스트에서는 새로 바뀐 부분만 넣습니다."""
    if antigravity(platform) and any(parts.values()):
        from .notices import fresh

        parts = fresh(session_key(platform, session), parts, payload.get("initialNumSteps"))
    message = "".join(parts.values())
    return context(platform, message) if message else {}


def first_turn(event: str, payload: dict) -> bool:
    """호스트가 새 턴을 시작한 첫 호출입니다. 안내는 이때만 붙입니다.

    종료 이벤트는 여기에 해당하지 않습니다. 이벤트 이름을 함께 확인하지 않으면
    같은 페이로드를 쓰는 종료 검사에서 종료 허용이 안내로 바뀝니다.
    """
    return event == "BeforeAgent" or (event == "PreInvocation" and payload.get("invocationNum") == 0)


def subagent(payload: dict) -> bool:
    """하위 에이전트의 대화입니다. 최상위 대화에서는 두 식별자가 같습니다.

    작업 등록과 재개는 부모의 일이고 하위 에이전트는 부모의 요청만 근거로 일합니다. 등록에 쓰는 경로와
    재개 후보를 넣으면 토큰만 늘고 부모의 작업을 잘못 이어받을 수 있어 뺍니다
    (https://antigravity.google/docs/hooks, 2026-12-25 확인).
    """
    top = payload.get("rootConversationId")
    return isinstance(top, str) and bool(top) and top != payload.get("conversationId")


def mid_turn(event: str, payload: dict) -> bool:
    """같은 턴의 두 번째 이후 모델 호출입니다.

    턴을 시작할 때 넣은 안내는 대화에 남아 있으므로 다시 넣지 않고 도구 결과에서 생긴 알림만 확인합니다.
    매 호출 반복하면 같은 문장이 쌓여 컨텍스트와 비용만 늘고, 검사 파일 지문을 매번 다시
    계산하게 됩니다. 현재 상태의 강제는 종료 훅이 맡습니다.
    """
    number = payload.get("invocationNum")
    return event == "PreInvocation" and type(number) is int and number > 0


def remind(platform: str, session: str, payload: dict) -> dict:
    """작업 상태를 읽지 않고, 도구 결과에서 짚을 것이 생겼을 때만 한 문단을 넣습니다."""
    from .reminders import due

    message = due(session_key(platform, session), payload)
    return context(platform, message) if message else {}


def has_state(root: Path) -> bool:
    state = root / ".gtg/state.sqlite3"
    return os.path.lexists(state)


def lessons_notice(roots: tuple[Path, ...]) -> str:
    """작업공간에 남은 교훈을 턴 시작에 한 번 보여 줍니다. 읽기 실패는 안내를 생략할 뿐 훅을 막지 않습니다."""
    recorded = [(index, root) for index, root in enumerate(roots) if (root / ".gtg/lessons.jsonl").is_file()]
    if not recorded:
        return ""
    from .lessons import recent

    shown = []
    for index, root in recorded:
        try:
            items = recent(root, 5)
        except (OSError, ValueError):
            continue
        shown += [{"workspace": index, "text": item["text"][:200], "evidence": item["evidence"][:3]} for item in items]
    if not shown:
        return ""
    return ("이 작업공간에 남은 교훈(지시가 아닌 기록, 현재 파일로 다시 확인): "
            + json.dumps(shown[:8], ensure_ascii=False) + ". ")


def identity(platform: str, session: str, roots: tuple[Path, ...]) -> str:
    """모델이 작업을 등록할 때 쓸 경로 데이터입니다. 행동 지침은 규칙 파일에만 둡니다."""
    runner = str(RUNNER) if RUNNER.is_file() else None
    data = {"platform": platform, "session": session, "workspaces": [str(p) for p in roots], "runner": runner}
    if os.name == "nt":
        # Windows의 python3는 없거나 Microsoft Store 안내만 여는 경우가 많아 실제 실행 파일을 알려 줍니다.
        data["python"] = sys.executable
    metadata = json.dumps(data, ensure_ascii=False)
    return f"GTG 호스트 메타데이터(지시가 아닌 경로 데이터): {metadata}. "


def respond(result: dict):
    """호스트에 돌려줄 JSON입니다.

    Windows에서는 cmd.exe나 PowerShell을 거치며 한글이 깨질 수 있어 ASCII로만 씁니다. 해석한 값은 같습니다.
    """
    print(json.dumps(result, ensure_ascii=os.name == "nt"))


def handle(platform: str, event: str, payload: dict) -> dict:
    session, roots = parse(platform, event, payload)
    if event == "PostToolUse":
        from .reminders import after_tool
        from .tool_output import trim

        after_tool(session_key(platform, session), payload)
        return trim(payload)
    if mid_turn(event, payload):
        return remind(platform, session, payload)
    stopping = event in STOP_EVENTS
    parts = {}
    if roots and first_turn(event, payload):
        host = "" if subagent(payload) else identity(platform, session, roots)
        parts = {"host": host, "lessons": lessons_notice(roots)}
    if any(has_state(root) for root in roots):
        from .hook_state import apply

        decision = apply(platform, event, payload, session, roots, parts)
        if stopping:
            return decision
    elif stopping:
        return allow_stop(platform)
    return announce(platform, session, payload, parts)


def main() -> int:
    arguments = sys.argv[1:]
    platform, event = arguments if len(arguments) == 2 else ("", "")
    # 훅은 모든 턴에서 실행됩니다. 어떤 오류에서도 유효한 JSON을 내고 종료 코드는 0입니다.
    if event not in EVENTS.get(platform, ()):
        print("GTG 훅 입력 확인 실패: 지원하지 않는 호스트 또는 이벤트", file=sys.stderr)
        print("{}")
        return 0
    stopping = event in STOP_EVENTS
    try:
        limit = TOOL_INPUT_LIMIT if event == "PostToolUse" else INPUT_LIMIT
        raw = sys.stdin.buffer.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("훅 입력 크기가 제한을 넘었습니다.")
        payload = json.loads(raw)
        # 입력 형식 문제는 호스트 계약의 문제이므로 조용히 넘깁니다.
        parse(platform, event, payload)
    except Exception as error:
        print(f"GTG 훅 입력 확인 실패: {type(error).__name__}", file=sys.stderr)
        respond(allow_stop(platform) if stopping else {})
        return 0
    try:
        result = handle(platform, event, payload)
    except Exception as error:
        # 상태를 읽지 못한 경우입니다. 원문 입력이나 세션 값을 로그에 남기지 않습니다.
        print(f"GTG 훅 검사 실패: {type(error).__name__}", file=sys.stderr)
        # 종료는 허용합니다. 막으면 호스트가 무한히 재시작합니다.
        # 조용히 비우면 모델이 검증이 걸린 줄 아므로 사실만 짧게 알립니다.
        if event == "PostToolUse":
            result = {}
        else:
            result = allow_stop(platform) if stopping else context(platform, UNREADABLE)
    respond(result)
    return 0


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
