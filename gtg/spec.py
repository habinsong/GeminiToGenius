"""작업 명세의 형식과 검증 경로의 허용 범위를 확인합니다."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path, PureWindowsPath
import re

from .code_contract import normalize as normalize_code_contract


ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\Z")
PRIVATE_DIRS = {".git", ".gtg", ".ssh", ".aws", ".kube", "__pycache__"}
# 자동 재개는 사용자 쿼터를 사용합니다. 긴 작업도 이 상한을 넘지 않습니다.
DEFAULT_RESUMES = 2
MAX_RESUMES = 8
# 이 명령들은 항상 성공하거나 입력을 그대로 출력하므로 어떤 요구도 검증하지 못합니다.
# 셸을 거친 우회까지 막지는 못하며, 실제 방어는 증명서의 독립 재실행입니다.
NO_EVIDENCE = {"true", ":", "echo", "printf", "yes", "test", "[", "sleep", "cat"}


# Windows가 긴 이름 대신 받는 8.3 이름입니다. `ENV~1`로 `.env`를 열 수 있습니다.
SHORT_NAME = re.compile(r"~\d+(?:\.[^.]{0,3})?\Z")


def plain(part: str) -> str:
    """Windows는 이름 끝의 공백과 마침표를 버리고 `:` 뒤를 같은 파일의 다른 스트림으로 봅니다."""
    return part.split(":")[0].rstrip(" .") or part if os.name == "nt" else part


def sensitive(path: Path) -> bool:
    parts = tuple(plain(part).casefold() for part in path.parts)
    return (bool(set(parts) & {".ssh", ".aws", ".kube"})
            or any(part == ".env" or part.startswith(".env.") or Path(part).suffix in {".key", ".pem"}
                   or part in {"id_rsa", "id_ed25519"} for part in parts)
            or any(a == ".config" and b == "gh" for a, b in zip(parts, parts[1:])))


def private(path: Path) -> bool:
    return (sensitive(path) or bool({plain(part).casefold() for part in path.parts} & PRIVATE_DIRS)
            or path.suffix.casefold() == ".pyc" or path.name.casefold() == ".ds_store")


def relative(value: str) -> Path:
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError("검증 경로가 비어 있거나 올바르지 않습니다.")
    path = Path(value)
    # Windows의 `/etc`와 `C:이름`은 절대 경로가 아닌데도 작업공간 밖을 가리키므로 anchor로 봅니다.
    if path.anchor or ".." in path.parts or private(path):
        raise ValueError("검증 경로는 작업공간 내부의 비민감 경로여야 합니다.")
    if os.name == "nt" and any(plain(part) != part or SHORT_NAME.search(part) for part in path.parts):
        raise ValueError("Windows에서 다른 파일을 가리킬 수 있는 이름입니다. 실제 파일 이름을 그대로 적으세요.")
    return path


def validate(spec: dict) -> dict:
    if not isinstance(spec, dict) or type(spec.get("schema_version")) is not int or spec["schema_version"] != 1:
        raise ValueError("schema_version 1 작업 명세가 필요합니다.")
    if not isinstance(spec.get("goal"), str) or not spec["goal"].strip():
        raise ValueError("구체적인 목표가 필요합니다.")
    resumes = spec.get("max_resumes", DEFAULT_RESUMES)
    if type(resumes) is not int or not 1 <= resumes <= MAX_RESUMES:
        raise ValueError(f"자동 재개 예산은 1 이상 {MAX_RESUMES} 이하의 정수여야 합니다.")
    spec = {**spec, "max_resumes": resumes}
    checks = spec.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("하나 이상의 완료 조건과 검증 명령이 필요합니다.")
    seen = set()
    for check in checks:
        if not isinstance(check, dict) or not isinstance(check.get("id"), str) or not ID.fullmatch(check["id"]):
            raise ValueError("검사 식별자가 올바르지 않습니다.")
        if check["id"] in seen:
            raise ValueError("검사 식별자가 중복됩니다.")
        seen.add(check["id"])
        if not isinstance(check.get("criterion"), str) or not check["criterion"].strip():
            raise ValueError("검사마다 사용자 요구와 연결된 완료 조건이 필요합니다.")
        command = check.get("argv")
        if not isinstance(command, list) or not command or any(
                not isinstance(arg, str) or "\0" in arg for arg in command) or not command[0]:
            raise ValueError("검증 명령은 비어 있지 않은 argv 배열이어야 합니다.")
        timeout = check.get("timeout_seconds", 120)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 3600:
            raise ValueError("명령 시간 제한은 0초 초과 3600초 이하여야 합니다.")
        watch = check.get("watch")
        if not isinstance(watch, list) or not watch:
            raise ValueError("검증 근거에 포함할 파일 또는 폴더가 필요합니다.")
        for name in watch:
            relative(name)
    return json.loads(json.dumps(normalize_code_contract(spec, relative), allow_nan=False))


def evidential(spec: dict) -> dict:
    """새 작업 등록에만 적용합니다. 저장된 기존 명세는 그대로 읽습니다."""
    for check in spec["checks"]:
        # PureWindowsPath는 /와 \\를 모두 구분자로 봅니다.
        if PureWindowsPath(check["argv"][0]).name.casefold().removesuffix(".exe") in NO_EVIDENCE:
            raise ValueError("결과를 만들지 않는 명령은 완료 증거가 될 수 없습니다. 실제 테스트·빌드·결과 검사를 등록하세요.")
    return spec
