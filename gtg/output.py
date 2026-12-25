"""검사 출력은 파일에 남기고, 모델에게는 판단에 필요한 부분만 보여 줍니다.

도구 출력이 한 번 대화에 들어가면 이후 모든 호출의 입력에 다시 실립니다. 뒤에서 지우거나
바꾸면 캐시된 접두가 깨지므로, 들어가기 전에 한 번만 결정적으로 줄입니다.
"""

from __future__ import annotations

import os
from pathlib import Path
import re

from .links import is_link


# 모델에게 보여 주는 최대 문자 수입니다. 통과한 검사는 마지막 요약만 필요합니다.
FAILURE_BUDGET = 8000
SUCCESS_BUDGET = 1500
# 검색 결과와 목록은 앞뒤 어느 쪽이 중요한지 알 수 없어 반씩 남깁니다. 한 줄짜리 JSON도 앞부분은 보이게 합니다.
ENDS_BUDGET = 8000
WIDE_LINE = 2000
# 보관하는 로그 상한입니다. 넘으면 앞과 뒤를 남깁니다.
KEEP_BYTES = 4 * 1024 * 1024
KEEP_HEAD = 512 * 1024
LINE_LIMIT = 400
HEAD_LINES = 15
TAIL_LINES = 60
MATCH_LINES = 60

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
SIGNAL = re.compile(
    r"(?i)\b(error|errors|fail|failed|failure|failures|exception|traceback|assertionerror|panic|fatal"
    r"|undefined|unresolved|denied|refused|timeout|timed out)\b|^E\s|^\s*File \"|:\d+:\d+:\s"
    r"|[A-Za-z]+(?:Error|Exception)\b")


def open_log(folder: Path, name: str) -> tuple[int, Path]:
    """비공개 로그 파일을 새로 엽니다. 같은 검사의 이전 출력은 덮어씁니다."""
    if is_link(folder):
        raise ValueError("로그 폴더에 심볼릭 링크를 사용할 수 없습니다.")
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / f"{name}.log"
    if is_link(path):
        raise ValueError("로그 파일에 심볼릭 링크를 사용할 수 없습니다.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    return os.open(path, flags, 0o600), path


def decode(data: bytes) -> str:
    """UTF-8이 아닌 줄은 Windows의 지역 코드 페이지로 읽습니다. 한 로그에 두 인코딩이 섞이기도 합니다."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        if os.name != "nt":
            return data.decode("utf-8", errors="replace")
    lines = []
    for line in data.split(b"\n"):
        try:
            lines.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            lines.append(line.decode("mbcs", errors="replace"))
    return "\n".join(lines)


def bound(path: Path) -> str:
    """로그를 읽고, 상한을 넘는 파일은 앞과 뒤만 남겨 다시 씁니다."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        if size <= KEEP_BYTES:
            data = stream.read()
        else:
            head = stream.read(KEEP_HEAD)
            stream.seek(size - (KEEP_BYTES - KEEP_HEAD))
            data = head + f"\n... {size - KEEP_BYTES}바이트 생략 ...\n".encode() + stream.read()
    if size > KEEP_BYTES:
        path.write_bytes(data)
    return decode(data)


def clean_lines(text: str, limit: int = LINE_LIMIT) -> list[str]:
    """터미널 제어 문자를 지우고 연속해서 반복되는 줄을 하나로 접습니다."""
    lines: list[str] = []
    repeats = 0
    for raw in ANSI.sub("", text).split("\n"):
        # 진행 표시줄은 같은 줄을 덮어쓰므로 마지막 상태만 남깁니다.
        line = raw.rstrip("\r").rsplit("\r", 1)[-1].rstrip()
        if len(line) > limit:
            line = f"{line[:limit]} …(이 줄 {len(line) - limit}자 생략)"
        if lines and line == lines[-1]:
            repeats += 1
            continue
        if repeats:
            lines.append(f"  (위 줄이 {repeats}번 더 반복)")
            repeats = 0
        lines.append(line)
    if repeats:
        lines.append(f"  (위 줄이 {repeats}번 더 반복)")
    while lines and not lines[-1]:
        lines.pop()
    return lines


def tail(lines: list[str], budget: int) -> list[str]:
    """끝에서부터 예산만큼 남깁니다."""
    kept, used = [], 0
    for line in reversed(lines):
        used += len(line) + 1
        if used > budget and kept:
            break
        kept.append(line[:budget])
    return kept[::-1]


def compact(text: str, passed: bool) -> str:
    """예산 안이면 그대로, 넘으면 앞부분과 오류 신호가 있는 줄과 끝부분만 남깁니다."""
    lines = clean_lines(text)
    budget = SUCCESS_BUDGET if passed else FAILURE_BUDGET
    joined = "\n".join(lines)
    if len(joined) <= budget:
        return joined
    if passed:
        kept = tail(lines, budget)
        return "\n".join([f"(앞의 {len(lines) - len(kept)}줄 생략)", *kept])
    end = max(len(lines) - TAIL_LINES, HEAD_LINES)
    head = tail(lines[:HEAD_LINES], budget // 8)
    last = tail(lines[end:], budget // 2)
    matched, used = [], 0
    for number, line in enumerate(lines[HEAD_LINES:end], HEAD_LINES + 1):
        if SIGNAL.search(line):
            entry = f"{number}: {line}"
            used += len(entry) + 1
            if used > budget * 3 // 8 or len(matched) >= MATCH_LINES:
                break
            matched.append(entry)
    omitted = len(lines) - len(head) - len(last) - len(matched)
    parts = [*head, f"... {omitted}줄 생략 (전체 {len(lines)}줄) ..."]
    if matched:
        parts += ["[중간의 오류 신호 줄: 줄 번호는 전체 로그 기준]", *matched, "..."]
    return "\n".join(parts + last)


def ends(text: str) -> str:
    """예산 안이면 그대로, 넘으면 앞과 뒤를 반씩 남깁니다."""
    lines = clean_lines(text, WIDE_LINE)
    if sum(map(len, lines)) + len(lines) <= ENDS_BUDGET:
        return "\n".join(lines)
    head = tail(lines[::-1], ENDS_BUDGET // 2)[::-1]
    last = tail(lines[len(head):], ENDS_BUDGET // 2)
    omitted = len(lines) - len(head) - len(last)
    return "\n".join([*head, f"... {omitted}줄 생략 (전체 {len(lines)}줄) ...", *last] if omitted else [*head, *last])
