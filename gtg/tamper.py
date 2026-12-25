"""시험을 약화시키는 수정(건너뛰기 표시 추가, 단언 삭제)을 알아봅니다.

에이전트가 통과를 만들려고 검사를 고치는 것은 보고된 실패 유형입니다
(https://arxiv.org/abs/2606.26300, 2026-12-23 확인). 정상적인 시험 정리일 수도 있으므로 막지 않고
알리기만 합니다. 막으면 시험을 우회하는 모양으로 고치는 일이 늘어난다는 보고도 있습니다
(https://arxiv.org/abs/2612.31933, 2026-12-25 확인). edit_file은 입력에 있는 이전 내용과, 파일을
통째로 다시 쓰는 write_file은 마지막 커밋과 비교합니다.
"""

from __future__ import annotations

from pathlib import Path
import re


TEST_PATH = re.compile(
    r"(?:^|/)(?:tests?|__tests__|spec)/|(?:^|/)(?:test_[^/]*\.py|[^/]*_test\.(?:py|go|rs|c|cc|cpp)"
    r"|[^/]*\.(?:test|spec)\.[cm]?[jt]sx?|[^/]*Tests?\.(?:java|kt|swift|cs))$")
SKIP = re.compile(
    r"@unittest\.skip\b(?!If|Unless)|@(?:pytest\.)?mark\.(?:skip\b(?!if)|xfail\b)"
    r"|\b(?:it|test|describe|context)\.(?:skip|only|todo)\s*\(|\b(?:xit|xdescribe|fit|fdescribe)\s*\("
    r"|#\[ignore|@(?:Disabled|Ignore)\b")
ASSERT = re.compile(
    r"\bassert\b(?!\s*=)|\bassert[A-Z]\w*\s*\(|\bassert_\w+!?\s*\(|\bexpect\s*\(|\b(?:ASSERT|EXPECT)_\w+\s*\("
    r"|#expect\s*\(|XCTAssert\w*\s*\(|\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)\b")


def is_test(path: str) -> bool:
    return bool(TEST_PATH.search(path.replace("\\", "/")))


def asserts(text: str) -> int:
    return len(ASSERT.findall(text))


def skips(text: str) -> int:
    return len(SKIP.findall(text))


def compare(label: str, before: str, after: str) -> str | None:
    """두 본문을 비교해 시험이 약해졌으면 무엇이 달라졌는지 한 줄로 돌려줍니다."""
    if skips(after) > skips(before):
        return f"{label}에 시험을 건너뛰거나 하나만 고르는 표시를 더했습니다"
    removed, kept = asserts(before), asserts(after)
    if kept < removed:
        return f"{label}의 단언이 {removed}개에서 {kept}개로 줄었습니다"
    return None


def committed(path: Path) -> str | None:
    """마지막 커밋의 본문입니다. 저장소가 아니거나 새 파일이면 None입니다."""
    from .changes import base_texts

    try:
        return base_texts(path.parent, "HEAD", [path.name]).get(path.name)
    except (OSError, ValueError):
        return None


def weakened(name: object, arguments: dict) -> str | None:
    """이 도구 호출이 시험을 약화시키면 한 줄로 돌려줍니다."""
    target = arguments.get("Path")
    if not isinstance(target, str) or not is_test(target):
        return None
    if name == "edit_file":
        before, after = arguments.get("Target"), arguments.get("Replacement")
    elif name == "write_file" and arguments.get("Append") is not True and Path(target).is_absolute():
        after = arguments.get("Content")
        before = committed(Path(target))
    else:
        return None
    if not (isinstance(before, str) and isinstance(after, str)):
        return None
    return compare(Path(target).name, before, after)
