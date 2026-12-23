"""모델이 직접 돌린 빌드·시험의 큰 출력을 대화에 들어가기 전에 줄입니다.

Antigravity의 PostToolUse는 overwriteResult로 도구 출력을 바꿀 수 있습니다(App 2.38.0, CLI 1.5.21
이상, https://antigravity.google/docs/hooks, 2026-12-23 확인). 원문을 대화의 artifact 폴더에
저장한 경우에만 바꾸며, 파일 내용을 보여 주는 명령이 섞이면 건드리지 않습니다.
"""

from __future__ import annotations

from pathlib import Path
import re


# 이보다 짧은 출력은 그대로 둡니다. 통과한 실행은 마지막 요약이면 충분하므로 더 일찍 줄입니다.
# 보관 출력에 8천 자 상한을 둔 측정(https://arxiv.org/abs/2612.11850, 2026-12-07)을 따른 값이며
# 이 저장소에서 모델 비용을 잰 값은 아닙니다.
PASSED_THRESHOLD = 4_000
FAILED_THRESHOLD = 10_000

REDIRECT = re.compile(r"\d?>&\d|&>\s*\S+")
SEPARATOR = re.compile(r"&&|\|\||[;|&\n]")
PREFIX = re.compile(r"(?:(?:env|time|nice|timeout\s+\d+[smh]?)\s+|[A-Za-z_]\w*=(?:\"[^\"]*\"|'[^']*'|[^\s\"']*)\s+)*")
NEUTRAL = re.compile(r"(?:cd|export|set|source|\.)(?:\s|$)")
BUILD = re.compile(
    r"(?:[^\s\"']*/)?(?:"
    r"(?:pytest|tox|nox|jest|vitest|mocha|tsc|eslint|ruff|mypy|pyright|make|ninja|ctest|mvn|mvnw|gradle|gradlew"
    r"|xcodebuild|msbuild)(?=\s|$)"
    r"|cargo\s+(?:build|test|check|clippy)(?=\s|$)"
    r"|go\s+(?:build|test|vet)(?=\s|$)"
    r"|(?:npm|pnpm|yarn|bun)\s+(?:test|run|install|ci|build)(?=\s|$)"
    r"|(?:dotnet|swift|bazel|docker)\s+(?:build|test)(?=\s|$)"
    r"|cmake\s+--build(?=\s|$)"
    r"|pip3?\s+install(?=\s|$)"
    r"|python3?(?:\.\d+)?\s+(?:-[BuOI]\s+)*-m\s+(?:pytest|unittest|tox|mypy|pip\s+install)(?=\s|$)"
    r"|npx\s+(?:jest|vitest|tsc|eslint)(?=\s|$))")
EXIT = re.compile(r"exited with code (-?\d+)")


def build_only(command: str) -> bool:
    """모든 구간이 빌드·시험이거나 폴더 이동·환경 설정일 때만 참입니다."""
    built = False
    for segment in SEPARATOR.split(REDIRECT.sub(" ", command)):
        segment = segment.strip()
        if not segment or NEUTRAL.match(segment):
            continue
        if not BUILD.match(segment, PREFIX.match(segment).end()):
            return False
        built = True
    return built


def trim(payload: dict) -> dict:
    """바꿀 이유가 없거나 원문을 남길 수 없으면 빈 객체로 그대로 둡니다."""
    call, result = payload.get("toolCall"), payload.get("result")
    if not (isinstance(call, dict) and call.get("name") == "run_command" and isinstance(result, str)):
        return {}
    first = result.split("\n", 1)[0][:200]
    code = EXIT.search(first)
    passed = bool(code) and code[1] == "0" and not payload.get("error")
    if len(result) <= (PASSED_THRESHOLD if passed else FAILED_THRESHOLD):
        return {}
    arguments = call.get("args")
    command = arguments.get("CommandLine") if isinstance(arguments, dict) else None
    folder, step = payload.get("artifactDirectoryPath"), payload.get("stepIdx")
    if not (isinstance(command, str) and build_only(command) and type(step) is int
            and isinstance(folder, str) and Path(folder).is_absolute() and Path(folder).is_dir()):
        return {}

    from .output import compact, open_log
    import os

    descriptor, path = open_log(Path(folder) / "gtg-outputs", f"step-{step}")
    with os.fdopen(descriptor, "w", encoding="utf-8", errors="replace") as stream:
        stream.write(result)
    notice = f"[GTG 요약: 원문 {len(result)}자 중 일부입니다. 전체 출력: {path} — 더 필요하면 명령을 다시 돌리지 말고 이 파일에서 검색하세요.]"
    head = [notice, first] if code else [notice]
    return {"overwriteResult": "\n".join([*head, compact(result, passed)])}
