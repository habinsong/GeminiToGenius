"""시험을 약화시키는 수정(건너뛰기 표시 추가, 단언 삭제)을 알아봅니다.

에이전트가 통과를 만들려고 검사를 고치는 것은 보고된 실패 유형입니다
(https://arxiv.org/abs/2606.26300, 2026-12-23 확인). 정상적인 시험 정리일 수도 있으므로 막지 않고
알리기만 합니다. 이전 내용이 입력에 있는 edit_file만 비교합니다.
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


def weakened(name: object, arguments: dict) -> str | None:
    """이 편집이 시험을 약화시키면 무엇이 달라졌는지 한 줄로 돌려줍니다."""
    target, before, after = (arguments.get(key) for key in ("Path", "Target", "Replacement"))
    if name != "edit_file" or not all(isinstance(value, str) for value in (target, before, after)):
        return None
    if not TEST_PATH.search(target.replace("\\", "/")):
        return None
    label = Path(target).name
    if len(SKIP.findall(after)) > len(SKIP.findall(before)):
        return f"{label}에 시험을 건너뛰거나 하나만 고르는 표시를 더했습니다"
    removed, kept = len(ASSERT.findall(before)), len(ASSERT.findall(after))
    if kept < removed:
        return f"{label}의 단언이 {removed}개에서 {kept}개로 줄었습니다"
    return None
