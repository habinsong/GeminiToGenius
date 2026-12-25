"""등록된 작업 상태가 있는 작업공간에서 턴 시작 안내의 상태 부분과 종료 판정을 만듭니다."""

from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import re

from .context_message import unfinished_context
from .discovery import saved_tasks
from .hooks import RUNNER, STOP_EVENTS, allow_stop, first_turn, has_state, subagent
from .platforms import antigravity, session_key
from .runner import status
from .sessions import Sessions
from .store import Store
from .watch import fingerprint


NATURAL_STOPS = {"model_stop", "NO_TOOL_CALL"}


def connect(resources: ExitStack, event: str, session: str, roots: tuple[Path, ...],
            payload: dict) -> tuple[list, list]:
    """작업공간마다 상태를 열어 연결된 작업과 재개 후보를 모읍니다.

    등록되지 않은 작업공간에는 상태 DB를 만들지 않습니다.
    """
    entries, candidates = [], []
    for root in roots:
        if not has_state(root):
            continue
        store = Store(root / ".gtg/state.sqlite3")
        resources.callback(store.close)
        sessions = Sessions(store)
        link = sessions.get(session)
        if not link:
            if first_turn(event, payload) and not subagent(payload):
                for task in saved_tasks(store.connection, root, limit=3)["tasks"]:
                    candidates.append({"workspace": str(root), "task_id": task["task_id"],
                                       "goal": task["goal"][:160]})
            continue
        task = store.task(link["task_id"])
        if Path(task["workspace"]) != root:
            raise ValueError("세션과 작업의 작업공간이 다릅니다.")
        entries.append((root, store, sessions, link))
    return entries, candidates


def stop_details(platform: str, payload: dict) -> dict:
    if not antigravity(platform):
        return {"event": "AfterAgent", "stop_hook_active": payload["stop_hook_active"]}
    reason = payload["terminationReason"]
    return {"event": "Stop", "execution_num": payload["executionNum"],
            "termination_reason": reason if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,63}", reason) else None,
            "fully_idle": payload["fullyIdle"], "has_error": bool(payload.get("error"))}


def exhausted(platform: str, message: str) -> dict:
    if antigravity(platform):
        return {"decision": "stop", "reason": message}
    return {"continue": False, "stopReason": message, "systemMessage": message}


def still_running(platform: str, reports: list, empty: dict) -> dict | None:
    """검사가 실행 중이면 재개하지 않습니다. 다만 미검증을 조용히 통과시키지도 않습니다.

    재개는 사용자 쿼터를 쓰고 실행 중인 검사를 중복시키므로 하지 않습니다.
    그렇다고 빈 허용을 돌려주면 실행 중인 검사가 완료 보고를 막지 못합니다.
    중단된 실행이 남긴 기록도 여기에 해당하므로 복구 경로를 함께 알립니다.
    """
    names = sorted({check["id"] for _, report in reports for check in report["checks"]
                    if check["status"] == "running"})
    if not names:
        return None
    notice = ("GTG: 등록된 검사가 아직 실행 중이라 완료가 검증되지 않았습니다"
              f"({', '.join(names)[:200]}). 자동 재개는 하지 않습니다. "
              "검사 결과를 확인하고, 중단된 실행이면 recover 뒤 다시 검증하세요.")
    if not antigravity(platform):
        # `systemMessage`는 decision·continue를 보지 않는 경로에서 발행되므로 종료를 막지 않습니다.
        # 대화형 터미널에만 표시되며 모델 컨텍스트에는 들어가지 않습니다.
        return {**empty, "systemMessage": notice}
    # Antigravity는 종료를 허용하는 응답에 메시지를 싣는 경로가 문서에 없습니다. `reason`은
    # `decision: "continue"`에 대해서만 규정되어 있어, 이 값은 전달되지 않을 수 있습니다.
    # 그래도 조용한 허용보다는 낫고, 무시되면 종전 동작과 같습니다. 다음 턴의 PreInvocation이
    # 같은 미검증 상태를 다시 알립니다.
    return {"decision": "stop", "reason": notice}


def progress_signature(entries: list, reports: list, known: dict) -> str:
    """턴 시작이나 지난 자동 재개 뒤에 작업이 달라졌는지 비교할 값입니다.

    검사 상태와 실행 번호, 감시 파일 내용이 모두 그대로면 모델이 작업을 건드리지 않은 것이므로
    되돌려도 달라질 근거가 없습니다(https://arxiv.org/abs/2609.27871, 2026-12-23 확인).
    """
    items = []
    for (root, store, _, link), (_, report) in zip(entries, reports):
        latest = store.latest(link["task_id"])
        watched = sorted({name for check in report["spec"]["checks"] for name in check["watch"]})
        try:
            files = fingerprint(root, watched, known)
        except (OSError, ValueError):
            files = None
        states = [[check["id"], check["status"], latest.get(check["id"], {}).get("run_id")]
                  for check in report["checks"]]
        items.append([link["task_id"], states, files])
    return hashlib.sha256(json.dumps(sorted(items)).encode()).hexdigest()


def continuation(platform: str, payload: dict) -> bool:
    """이번 종료가 종료 훅이 되돌린 뒤의 종료인지 봅니다. 새 사용자 턴의 첫 종료는 아닙니다."""
    if not antigravity(platform):
        return payload.get("stop_hook_active") is True
    return payload.get("continuationActive") is True or payload.get("executionNum", 0) > 0


def resume(platform: str, session: str, entries: list, reports: list,
           event_id: str, message: str, empty: dict, payload: dict, known: dict) -> dict:
    """남은 예산 안에서만 자연 종료를 되돌립니다. 상한에 닿으면 이유와 함께 중단합니다."""
    held = still_running(platform, reports, empty)
    if held is not None:
        return held
    if any(link["last_event"] == event_id for _, _, _, link in entries):
        return empty
    # 여러 작업이 연결됐다면 가장 작은 예산을 따릅니다.
    budget = min(report["spec"]["max_resumes"] for _, report in reports)
    if any(link["retries"] >= budget for _, _, _, link in entries):
        reason = (f"자동 재개 상한 {budget}회에 도달했습니다. "
                  "등록된 검사에 미검증 항목이 남아 있어 완료로 처리하지 않았습니다.")
        for _, _, sessions, _ in entries:
            sessions.pause(session, reason)
        return exhausted(platform, reason)
    # 재개는 필요할 때만 합니다. 검사 완료를 요구하는 것은 이번 턴이 작업을 실제로 건드렸을 때뿐이고,
    # 되돌린 뒤에도 그대로면 더 되돌리지 않습니다.
    signature = progress_signature(entries, reports, known)
    if all(link["signature"] == signature for _, _, _, link in entries):
        if not continuation(platform, payload):
            return empty
        reason = ("자동 재개 뒤에도 검사 상태와 감시 파일이 그대로라 멈췄습니다. "
                  "미검증 항목은 완료로 처리하지 않았습니다.")
        for _, _, sessions, _ in entries:
            sessions.pause(session, reason)
        return exhausted(platform, reason)
    # 정렬된 첫 DB가 같은 이벤트의 중복 재개를 직렬화합니다.
    if not entries[0][2].nudge(session, event_id, budget, signature):
        return empty
    for _, _, sessions, _ in entries[1:]:
        sessions.nudge(session, event_id, budget, signature)
    return {"decision": "continue" if antigravity(platform) else "deny", "reason": message}


def apply(platform: str, event: str, payload: dict, raw_session: str,
          roots: tuple[Path, ...], parts: dict) -> dict | None:
    """종료 이벤트면 판정을 돌려주고, 턴 시작이면 이어갈 상태를 parts에 담습니다."""
    session = session_key(platform, raw_session)
    stopping = event in STOP_EVENTS
    empty = allow_stop(platform) if stopping else None
    with ExitStack() as resources:
        entries, candidates = connect(resources, event, session, roots, payload)
        if candidates:
            parts["state"] = ("이전 작업 일부 후보(현재 파일 검증 아님): " + json.dumps(candidates[:8], ensure_ascii=False) +
                              ". 현재 요청이 이 작업의 재개일 때만 tasks·status로 원래 목표와 명세를 확인하고 attach로 연결하세요. "
                              "후보를 자동 선택하지 마세요.\n")
        if not entries:
            return empty
        if stopping:
            event_id = (str(payload["executionNum"]) if antigravity(platform) else
                        hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest())
            details = stop_details(platform, payload)
            for _, _, sessions, _ in entries:
                sessions.observe_stop(session, details, event_id)
        else:
            for _, _, sessions, _ in entries:
                sessions.observe_start(session)
        if stopping and antigravity(platform):
            if payload["terminationReason"] not in NATURAL_STOPS or payload.get("error"):
                for _, _, sessions, _ in entries:
                    sessions.pause(session, "호스트 중단 또는 오류")
                return empty
            if not payload["fullyIdle"]:
                return empty
        if any(link["paused"] for _, _, _, link in entries):
            if not stopping and first_turn(event, payload):
                paused = [f"{link['task_id']}: {link['reason']}" for _, _, _, link in entries if link["paused"]]
                parts["state"] = (parts.get("state", "") + "GTG에 일시 중단된 작업이 있습니다: " + "; ".join(paused)[:1000]
                                  + ". 현재 사용자 요청이 재개를 뜻할 때만 연결 상태를 확인하고 이어가세요. 중단을 완료로 해석하지 마세요.")
            return empty
        known: dict = {}
        reports = [(root, status(store, link["task_id"], known)) for root, store, _, link in entries]
        if not stopping and first_turn(event, payload):
            signature = progress_signature(entries, reports, known)
            for _, _, sessions, _ in entries:
                sessions.remember(session, signature)
        unfinished = [(root, report) for root, report in reports if not report["verified"]]
        if not unfinished:
            return empty
        runner = str(RUNNER) if RUNNER.is_file() else None
        state = unfinished_context(platform, raw_session, roots, unfinished, candidates, runner)
        if not stopping:
            # 상태 메시지가 같은 세션·작업공간·실행기 정보를 담으므로 안내를 겹쳐 넣지 않습니다.
            parts.pop("host", None)
            parts["state"] = state
            return empty
        return resume(platform, session, entries, reports, event_id, state, allow_stop(platform), payload, known)
