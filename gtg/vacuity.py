"""종료 코드는 0인데 시험을 하나도 실행하지 않은 검사를 가려냅니다.

검증 관문은 빈 산출물에서 실패해야 합니다(https://arxiv.org/abs/2609.27871, 2026-12-23 확인).
알려진 시험 실행기의 요약 줄만 보며, 그 밖의 명령은 종료 코드를 그대로 믿습니다.
"""

from __future__ import annotations

from pathlib import Path
import re


UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
UNITTEST_SKIPPED = re.compile(r"^OK \((?:.*?\b)?skipped=(\d+)", re.M)
PYTEST_NOTHING = re.compile(r"\bno tests ran\b|^(?:=+ )?(?:\d+ (?:skipped|deselected|xfailed|warnings?)(?:, )?)+ in [\d.]+s", re.M)
JS_NOTHING = re.compile(r"^\s*Tests:\s+0 total\b|\bNo tests? (?:files )?found\b|^\s*0 passing\b", re.M)
JS_SOMETHING = re.compile(r"\b[1-9]\d* (?:passing|passed)\b")
GO_OK = re.compile(r"^ok\s+\S+.*$", re.M)
GO_EMPTY = re.compile(r"\[no tests to run\]|\[no test files\]|^testing: warning: no tests to run", re.M)
CARGO_RESULT = re.compile(r"^test result: ok\. (\d+) passed", re.M)
JS_RUNNERS = frozenset({"jest", "vitest", "mocha", "npm", "pnpm", "yarn", "bun", "npx"})


def runner(argv: list[str]) -> str | None:
    words = [Path(word).name for word in argv[:8]]
    if not words:
        return None
    modules = {words[i + 1] for i, word in enumerate(words[:-1]) if word == "-m"}
    if words[0].startswith("pytest") or "pytest" in modules:
        return "pytest"
    if "unittest" in modules:
        return "unittest"
    if words[0] in JS_RUNNERS:
        return "js"
    if words[:2] in (["go", "test"], ["cargo", "test"]):
        return words[0]
    return None


def nothing_ran(argv: list[str], output: str) -> bool:
    """알려진 실행기의 출력이 실행한 시험이 0개라고 말할 때만 참입니다."""
    kind = runner(argv)
    if kind == "unittest":
        ran = sum(int(value) for value in UNITTEST_RAN.findall(output))
        skipped = sum(int(value) for value in UNITTEST_SKIPPED.findall(output))
        return bool(UNITTEST_RAN.search(output)) and ran <= skipped
    if kind == "pytest":
        return bool(PYTEST_NOTHING.search(output))
    if kind == "js":
        return bool(JS_NOTHING.search(output)) and not JS_SOMETHING.search(output)
    if kind == "go":
        executed = [line for line in GO_OK.findall(output) if not GO_EMPTY.search(line)]
        return bool(GO_EMPTY.search(output)) and not executed
    if kind == "cargo":
        results = CARGO_RESULT.findall(output)
        return bool(results) and not any(int(value) for value in results)
    return False
