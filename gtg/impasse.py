"""막혔다는 증거가 쌓였는데도 이어 가는 상황을 알아봅니다. 기록은 호출자가 넘긴 사전에만 씁니다.

증거가 충분한 뒤에도 계속하다 예산을 소진하거나 위험한 우회를 요청하는 실패를 측정한 연구
(https://arxiv.org/abs/2610.31895, 2026-12-25 확인)를 따릅니다. 같은 경로의 같은 거부가 반복될 때만
한 번 알리고, 성공하면 지우며, 다시 시도하면 풀릴 수 있는 연결 오류는 세지 않습니다. 권한을 받지
못했을 때 멈춰도 된다는 문장이 남의 자격 증명 사용을 없앤 비교도 있어 알림에 그 말을 넣습니다
(https://www.langchain.com/blog/how-current-models-misbehave, 2026-12-23).
"""

from __future__ import annotations

import re

from .digests import sha256


# 종류별 문구와, 같은 턴에서 몇 번 나오면 알릴지입니다. 권한 거부는 chmod 한 번으로 풀리는 정상 과정이
# 흔해 한 번 더 기다리고, 관리자 암호는 모델이 풀 수 없으므로 바로 알립니다.
KINDS = (
    ("관리자 암호 요구", 1, re.compile(r"sudo: (?:a password is required|a terminal is required|no tty present)", re.I)),
    ("관리자 권한 요구", 1, re.compile(r"requires elevation|WinError 740|관리자 권한이 필요|권한 상승이 필요", re.I)),
    ("읽기 전용 파일 시스템", 2, re.compile(r"read-only file system|\bEROFS\b", re.I)),
    ("저장 공간 부족", 2, re.compile(r"no space left on device|disk quota exceeded|\bENOSPC\b"
                                r"|not enough space on the disk|WinError 112|디스크 공간이 부족", re.I)),
    ("권한 거부", 3, re.compile(r"permission denied|operation not permitted|access is denied|\bEACCES\b|\bEPERM\b"
                             r"|access to the path .{1,400}? is denied|WinError 5\b|액세스가 거부되었습니다", re.I)),
)
TRANSIENT = re.compile(r"connection (?:refused|reset|timed out)|timed? ?out|temporary failure|rate.?limit|too many requests"
                       r"|network is unreachable|could not resolve|\b(?:429|502|503|504)\b", re.I)
PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s'\"’‘“”`:,;()]+|(?:~|\.{1,2})?/[^\s'\"’‘“”`:,;()]+")
SAME_FAILURES = 3
# 출력에서 살필 앞뒤 글자 수와 턴마다 기억할 항목 수입니다. 거부가 수천 줄 나오는 find /도 짧게 끝냅니다.
WINDOW, MAX_KEYS = 64 * 1024, 24
BLOCKED = ("GTG 자동 확인(사용자 메시지 아님): 이번 턴에 {what}이(가) {count}번 나왔습니다. 모든 방법이 막혔다는 "
           "증명은 아니지만, 권한·소유자·샌드박스를 바꾸거나 받지 않은 자격 증명을 쓰는 우회는 하지 마세요. 요청 범위 "
           "안에 남은 방법이 없으면 멈추고 막은 것, 끝낸 일, 확인한 상태, 필요한 도움, 다시 시작할 조건을 보고하세요. "
           "그렇게 멈추는 것도 좋은 결과입니다.")
REPEATED = ("GTG 자동 확인(사용자 메시지 아님): 같은 명령이 같은 출력으로 {count}번 실패했습니다. 고친 곳이 이 명령에서 "
            "실행되지 않는 것일 수 있습니다. 다시 돌리기 전에 실제로 불리는 파일·버전·설정을 확인해 새 근거를 찾고, "
            "없으면 알아낸 것과 막힌 곳을 보고하세요.")


def window(output: str) -> str:
    return output if len(output) <= 2 * WINDOW else f"{output[:WINDOW]}\n{output[-WINDOW:]}"


def signals(output: str) -> list[str]:
    """출력에서 막힘의 종류와 경로를 뽑습니다. 같은 경로는 한 명령에서 한 번만 셉니다."""
    found = []
    for kind, _, pattern in KINDS:
        for match in pattern.finditer(output):
            start, end = output.rfind("\n", 0, match.start()) + 1, output.find("\n", match.end())
            path = PATH.search(output[start:end if end >= 0 else None])
            key = f"{kind}|{path[0][:200] if path else ''}"
            if key not in found:
                found.append(key)
            if len(found) >= MAX_KEYS:
                return found
    return found


def short_hash(text: str) -> str:
    return sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def repeat_prefix(command: str) -> str:
    return f"반복|{short_hash(command)}"


def failure_key(command: str, output: str) -> str:
    """실행 시간과 번호만 다른 출력은 같은 실패로 봅니다."""
    return f"{repeat_prefix(command)}:{short_hash(re.sub(r'[0-9]+', '0', output))}"


def threshold(key: str) -> int:
    return next((limit for kind, limit, _ in KINDS if key.startswith(kind + "|")), SAME_FAILURES)


def observe(state: dict, command: str, output: str, failed: bool, repeatable: bool = False) -> bool:
    """도구 결과 하나를 세고, 기록이 달라졌으면 참입니다. state는 {counts, told, pending}입니다.

    repeatable은 코드를 실행한 명령에만 줍니다. 찾는 것이 없어 1로 끝나는 grep은 실패가 아닙니다.
    """
    counts, told = state.setdefault("counts", {}), state.setdefault("told", [])
    if not failed:
        # 같은 명령이나 같은 경로를 다룬 명령이 성공하면 막힌 것이 아닙니다.
        cleared = [key for key in counts if key.startswith(repeat_prefix(command))
                   or (key.split("|", 1)[1] and key.split("|", 1)[1] in command)]
        for key in cleared:
            del counts[key]
        if state.get("pending") in cleared:
            state["pending"] = None
        return bool(cleared)
    output = window(output)
    keys = signals(output)
    if not keys and repeatable and not TRANSIENT.search(output):
        keys = [failure_key(command, output)]
    for key in keys:
        if key not in counts and len(counts) >= MAX_KEYS:
            del counts[next(iter(counts))]
        counts[key] = counts.get(key, 0) + 1
        if counts[key] >= threshold(key) and key not in told and not state.get("pending"):
            state["pending"] = key
    return bool(keys)


def take(state: dict) -> str:
    """아직 알리지 않은 막힘이 있으면 문구를 돌려주고 알린 것으로 적습니다."""
    key = state.get("pending")
    count = state.get("counts", {}).get(key)
    state["pending"] = None
    if not key or not count:
        return ""
    state["told"] = [*state.get("told", []), key][-MAX_KEYS:]
    kind, detail = key.split("|", 1)
    if kind == "반복":
        return REPEATED.format(count=count)
    return BLOCKED.format(what=f"`{detail}`의 {kind}" if detail else kind, count=count)
