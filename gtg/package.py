"""단일 소스에서 호스트별 패키지를 생성하고 실제 진입점을 검사합니다."""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import re

from .inspection import open_regular
from .links import is_link, through_link
from .platforms import EVENTS, MAX_RULE_BYTES, MAX_RULE_CHARACTERS, NAME, PLATFORMS, antigravity
from .spec import sensitive

MANIFEST = "gtg-manifest.json"
# 훅은 모델 호출마다 실행됩니다. 표준 라이브러리만 쓰므로 site 처리를 건너뛰고(-S), 환경 변수의
# 모듈 경로를 무시하며(-E), 로캘과 무관하게 UTF-8로 주고받습니다(-X utf8).
INTERPRETER = ("python3", "-S", "-E", "-X", "utf8")
# 큰 빌드·시험 출력 줄이기와 수정 뒤 실행 알림이 받는 도구입니다.
TOOL_MATCHER = "run_command|write_file|edit_file"
# 보이지 않는 문자로 지시를 숨기는 스킬 공격이 보고됐습니다. 배포하는 지시문에서 거부합니다.
INVISIBLE = re.compile(
    "[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u00ad\u061c\u180e"
    "\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\ufff9-\ufffb]")



def interpreter() -> str:
    """훅을 실행할 Python입니다. 가상 환경에서 설치해도 지워지지 않을 원래 실행 파일을 씁니다."""
    return str(Path(getattr(sys, "_base_executable", "") or sys.executable).absolute())


def hook_command(platform: str, runner: Path, event: str, python: str | None) -> str:
    """호스트가 훅을 실행하는 셸에 맞춘 명령입니다. python은 Windows에서 쓸 실행 파일이고 그 밖에는 None입니다.

    Antigravity는 macOS와 Linux에서 sh로, Windows에서 cmd.exe로 실행합니다(https://antigravity.google/docs/hooks,
    2026-12-25 확인). cmd /c는 따옴표로 시작하는 명령의 첫 따옴표와 마지막 따옴표를 지우므로 @를 앞에 둡니다.
    Gemini CLI는 Windows에서 PowerShell로 실행하며, 따옴표로 묶은 경로를 부르려면 &가 필요합니다
    (gemini-cli의 packages/core/src/utils/shell-utils.ts, 2026-12-25 확인).
    """
    tail = ["hook", platform, event]
    if python is None:
        return shlex.join([*INTERPRETER, str(runner), *tail])
    options = " ".join(INTERPRETER[1:])
    if antigravity(platform):
        return f'@"{python}" {options} "{runner}" {" ".join(tail)}'
    quoted = [text.replace("'", "''") for text in (python, str(runner))]
    return f"& '{quoted[0]}' {options} '{quoted[1]}' {' '.join(tail)}"


def validate_source(path: Path):
    if sensitive(path):
        raise ValueError("민감 경로는 패키지 원본에 포함할 수 없습니다.")
    if through_link(path):
        raise ValueError("패키지 원본에 심볼릭 링크가 있습니다.")


def read_source(root: Path, name: str) -> bytes:
    path = root / name
    validate_source(path)
    with open_regular(root, Path(name)) as stream:
        return stream.read()


def copy_file(root: Path, relative: Path, target: Path):
    validate_source(root / relative)
    with open_regular(root, relative) as source:
        with target.open("wb") as output:
            shutil.copyfileobj(source, output)


def copy_source(root: Path, name: str, target: Path):
    source = root / name
    validate_source(source)
    if not source.is_dir():
        raise ValueError("패키지 원본 폴더가 없습니다.")
    for path in sorted(source.rglob("*")):
        parts = {part.casefold() for part in path.relative_to(source).parts}
        if (parts & {"__pycache__", ".git", ".gtg"}
                or path.suffix.casefold() == ".pyc" or path.name.casefold() == ".ds_store"):
            continue
        validate_source(path)
        if path.is_file():
            dest = target / path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy_file(root, path.relative_to(root), dest)
        elif not path.is_dir():
            raise ValueError("패키지 원본에 일반 파일이 아닌 항목이 있습니다.")


def check_rule_size(rules: bytes):
    if len(rules) > MAX_RULE_BYTES:
        raise ValueError(f"규칙 파일이 패키지 상한 {MAX_RULE_BYTES}바이트를 넘습니다.")
    if len(rules.decode("utf-8")) > MAX_RULE_CHARACTERS:
        raise ValueError(f"규칙 파일이 패키지 상한 {MAX_RULE_CHARACTERS}자를 넘습니다.")


def build(source: Path, target: Path, installed: Path, platform: str) -> dict:
    if platform not in PLATFORMS:
        raise ValueError("지원하지 않는 패키지 호스트입니다.")
    source = source.absolute()
    validate_source(source)
    if target.exists() and any(target.iterdir()):
        raise ValueError("패키지 생성 대상은 비어 있어야 합니다.")
    target.mkdir(parents=True, exist_ok=True)
    copy_source(source, "gtg", target / "gtg")
    copy_source(source, "profile/skills", target / "skills")
    copy_file(source, Path("scripts/gtg_runner.py"), target / "run.py")
    # 설치물은 사용자 저장소의 변경 목록에 나타나지 않습니다. 훅 명령에 설치 위치가 들어가므로 공유 대상도 아닙니다.
    (target / ".gitignore").write_text("*\n", encoding="utf-8", newline="\n")
    rules = read_source(source, "profile/rules/gtg.md")
    check_rule_size(rules)
    version = read_source(source, "VERSION").decode("utf-8").strip()
    python = interpreter() if os.name == "nt" else None
    command = {event: hook_command(platform, installed / "run.py", event, python) for event in EVENTS[platform]}
    if antigravity(platform):
        (target / "rules").mkdir()
        (target / "rules/AGENTS.md").write_bytes(rules)
        copy_source(source, "profile/subagents", target / "agents")
        (target / "plugin.json").write_text(json.dumps(
            {"$schema": "https://antigravity.google/schemas/v1/plugin.json", "name": NAME, "version": version,
             "description": "자연어 요청을 등록된 완료 조건과 실제 실행 증거로 잇는 로컬 하네스입니다."}) + "\n", encoding="utf-8", newline="\n")
        hooks = {"gtg-context": {"PreInvocation": [{"type": "command", "command": command["PreInvocation"], "timeout": 5}]},
                 "gtg-tools": {"PostToolUse": [{"matcher": TOOL_MATCHER, "hooks": [
                     {"type": "command", "command": command["PostToolUse"], "timeout": 5}]}]},
                 "gtg-completion": {"Stop": [{"type": "command", "command": command["Stop"], "timeout": 5}]}}
        hook_file = target / "hooks.json"
    else:
        (target / "GEMINI.md").write_bytes(rules)
        (target / "gemini-extension.json").write_text(json.dumps({"name": NAME, "version": version, "contextFileName": "GEMINI.md"}) + "\n", encoding="utf-8", newline="\n")
        hooks = {"hooks": {event: [{"hooks": [{"type": "command", "name": "gtg-" + event.lower(),
                                               "command": command[event], "timeout": 5000}]}]
                           for event in ("BeforeAgent", "AfterAgent")}}
        hook_file = target / "hooks/hooks.json"
        hook_file.parent.mkdir()
    hook_file.write_text(json.dumps(hooks, indent=2) + "\n", encoding="utf-8", newline="\n")
    files = {path.relative_to(target).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in sorted(target.rglob("*")) if path.is_file()}
    manifest = {"schema_version": 1, "name": NAME, "platform": platform,
                "version": version, "installed_path": str(installed), "files": files}
    if python:
        manifest["interpreter"] = python
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


def antigravity_entries(hooks: dict, events: set) -> list:
    """이름 붙은 훅 묶음에서 (이벤트, 핸들러)를 꺼냅니다."""
    entries = []
    for named in hooks.values():
        if not isinstance(named, dict) or named.get("enabled", True) is not True or set(named) - events - {"enabled"}:
            raise ValueError("필수 훅이 비활성화됐거나 형식이 올바르지 않습니다.")
        for event, handlers in named.items():
            if event == "enabled":
                continue
            if not isinstance(handlers, list):
                raise ValueError("훅 핸들러는 배열이어야 합니다.")
            if event == "PostToolUse":
                # 도구 이벤트만 matcher와 핸들러 묶음을 씁니다.
                if any(not isinstance(group, dict) or set(group) != {"matcher", "hooks"}
                       or group["matcher"] != TOOL_MATCHER or not isinstance(group["hooks"], list)
                       for group in handlers):
                    raise ValueError("도구 훅 묶음 형식이 올바르지 않습니다.")
                handlers = [handler for group in handlers for handler in group["hooks"]]
            entries.extend((event, handler) for handler in handlers)
    return entries


def extension_entries(hooks: dict) -> list:
    """Gemini CLI 확장 형식에서 (이벤트, 핸들러)를 꺼냅니다."""
    if set(hooks) != {"hooks"} or not isinstance(hooks["hooks"], dict):
        raise ValueError("확장 훅 형식이 올바르지 않습니다.")
    entries = []
    for event, groups in hooks["hooks"].items():
        if not isinstance(groups, list):
            raise ValueError("훅 그룹은 배열이어야 합니다.")
        for group in groups:
            if not isinstance(group, dict) or set(group) != {"hooks"} or not isinstance(group["hooks"], list):
                raise ValueError("필수 훅 그룹 형식이 올바르지 않습니다.")
            entries.extend((event, handler) for handler in group["hooks"])
    return entries


def recorded_interpreter(manifest: dict) -> str | None:
    """Windows 패키지가 훅에 쓰는 Python입니다. 지워졌으면 훅이 말없이 멈추므로 여기서 알립니다."""
    python = manifest.get("interpreter")
    if os.name != "nt" and python is None:
        return None
    if not isinstance(python, str) or not Path(python).is_absolute() or '"' in python or not Path(python).is_file():
        raise ValueError("훅이 쓰는 Python을 찾지 못했습니다. 지금 쓰는 Python으로 다시 설치하세요.")
    return python


def validated_hooks(hooks: dict, platform: str, installed: Path, python: str | None = None) -> list:
    """GTG가 생성하는 필수 훅의 구조와 실행 인자를 검사합니다."""
    required = {name: set(events) for name, events in EVENTS.items()}
    if platform not in required or not isinstance(hooks, dict):
        raise ValueError("패키지 훅 형식이 올바르지 않습니다.")
    entries = antigravity_entries(hooks, required[platform]) if antigravity(platform) else extension_entries(hooks)
    if len(entries) != len(required[platform]) or {event for event, _ in entries} != required[platform]:
        raise ValueError("필수 훅이 누락되거나 중복됐습니다.")
    result = []
    for event, handler in entries:
        if (not isinstance(handler, dict) or handler.get("type") != "command"
                or set(handler) - {"type", "name", "command", "timeout"}
                or not isinstance(handler.get("command"), str)):
            raise ValueError("필수 훅 명령 형식이 올바르지 않습니다.")
        tail = [str(installed / "run.py"), "hook", platform, event]
        if python:
            argv = [python, *INTERPRETER[1:], *tail]
            valid = handler["command"] == hook_command(platform, installed / "run.py", event, python)
        else:
            argv = shlex.split(handler["command"])
            # 이전 버전이 설치한 패키지는 옵션 없는 python3를 씁니다. 갱신과 복구 검사에서 그대로 받습니다.
            valid = argv in ([*INTERPRETER, *tail], ["python3", *tail])
        if not valid:
            raise ValueError("훅 실행 경로·호스트·이벤트가 패키지 계약과 다릅니다.")
        timeout = handler.get("timeout")
        if type(timeout) not in {int, float} or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("훅 시간 제한은 양의 유한 수여야 합니다.")
        if antigravity(platform) and type(timeout) is not int:
            raise ValueError("Antigravity 훅 시간 제한은 정수 초여야 합니다.")
        seconds = timeout / 1000 if platform == "gemini-cli" else timeout
        result.append((event, argv, min(seconds, 5)))
    return result


def check_instructions(name: str, path: Path):
    """배포하는 지시문의 무결성입니다. 숨은 지시와 잘못된 스킬 메타데이터를 거부합니다."""
    if path.suffix == ".md" and INVISIBLE.search(path.read_text(encoding="utf-8")):
        raise ValueError(f"보이지 않는 문자가 지시문에 있습니다: {name}")
    if path.name != "SKILL.md":
        return
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\nname: ([a-z0-9]+(?:-[a-z0-9]+)*)\ndescription: ([^\n]+)\n---\n", text)
    if not match or match[1] != path.parent.name or len(match[1]) > 64 or len(match[2]) > 1024:
        raise ValueError(f"스킬 메타데이터가 올바르지 않습니다: {name}")
    # 메타데이터의 꺾쇠는 시스템 프롬프트에 의도하지 않은 지시를 넣을 수 있습니다.
    if {"<", ">"} & set(match[2]):
        raise ValueError(f"스킬 메타데이터에 꺾쇠를 사용할 수 없습니다: {name}")


def check_contents(target: Path, manifest: dict) -> dict:
    """manifest에 적힌 파일만, 적힌 해시 그대로 있는지 확인합니다."""
    expected = manifest["files"]
    if antigravity(manifest["platform"]) and "rules/AGENTS.md" not in expected:
        raise ValueError("호스트가 읽는 기본 규칙 진입점이 없습니다.")
    actual = {path.relative_to(target).as_posix(): path for path in target.rglob("*")
              if path.is_file() and path.name != MANIFEST and "__pycache__" not in path.parts and path.suffix != ".pyc"}
    if set(actual) != set(expected):
        raise ValueError("패키지 파일 목록이 manifest와 다릅니다.")
    for name, path in actual.items():
        if is_link(path) or hashlib.sha256(path.read_bytes()).hexdigest() != expected[name]:
            raise ValueError(f"패키지 원문이 변경되었습니다: {name}")
        if path.suffix == ".py":
            ast.parse(path.read_text(encoding="utf-8"))
        check_instructions(name, path)
    return actual


def hook_payload(platform: str, event: str, target: Path) -> dict:
    if event == "PostToolUse":
        # 작은 출력은 그대로 두어야 합니다.
        return {"conversationId": "package-check", "workspacePaths": [str(target)], "stepIdx": 0,
                "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest"}}, "result": "ok"}
    if antigravity(platform):
        return {"conversationId": "package-check", "workspacePaths": [str(target)], "invocationNum": 0,
                "executionNum": 0, "fullyIdle": True, "terminationReason": "model_stop"}
    return {"session_id": "package-check", "cwd": str(target), "hook_event_name": event, "stop_hook_active": False}


def run_hook(target: Path, platform: str, event: str, argv: list, timeout: float):
    """실제 진입점을 실행해 이벤트별 필수 응답을 확인합니다."""
    # 설치 전에는 동일한 진입점을 staging 경로에서 실행합니다.
    argv[-4] = str(target / "run.py")
    try:
        # 같은 안내는 대화에 한 번만 넣으므로, 확인할 때마다 빈 기록에서 시작합니다.
        with tempfile.TemporaryDirectory() as cache:
            process = subprocess.run(argv, input=json.dumps(hook_payload(platform, event, target)), text=True,
                                     encoding="utf-8", capture_output=True, timeout=timeout,
                                     env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "XDG_CACHE_HOME": cache})
    except subprocess.TimeoutExpired as error:
        raise ValueError("패키지 훅이 시간 제한 안에 끝나지 않았습니다.") from error
    if process.returncode or process.stderr.strip():
        raise ValueError("패키지 훅 실행이 실패했습니다.")
    output = json.loads(process.stdout)
    if not isinstance(output, dict):
        raise ValueError("훅 출력이 JSON 객체가 아닙니다.")
    if event == "Stop" and output.get("decision") != "stop":
        raise ValueError("작업 없는 종료 훅이 종료를 허용하지 않습니다.")
    if event == "PreInvocation" and not any(isinstance(step, dict) and step.get("systemMessage", {}).get("systemMessage")
                                            for step in output.get("injectSteps") or []):
        raise ValueError("첫 호출의 세션 정보가 없습니다.")
    if event == "PostToolUse" and output:
        raise ValueError("도구 훅이 작은 출력을 바꿨습니다.")
    if event == "BeforeAgent" and not output.get("hookSpecificOutput", {}).get("additionalContext"):
        raise ValueError("첫 요청의 세션 정보가 없습니다.")


def verify(target: Path, execute_hooks: bool = True, *, installed: Path | None = None) -> dict:
    manifest = json.loads((target / MANIFEST).read_text(encoding="utf-8"))
    declared = Path(manifest["installed_path"])
    if not declared.is_absolute() or declared != (installed or target).absolute():
        raise ValueError("설치 위치가 바뀌었습니다. 현재 경로에 다시 설치하세요.")
    actual = check_contents(target, manifest)
    platform = manifest["platform"]
    check_rule_size((target / ("rules/AGENTS.md" if antigravity(platform) else "GEMINI.md")).read_bytes())
    hooks = json.loads((target / ("hooks.json" if antigravity(platform) else "hooks/hooks.json")).read_text(encoding="utf-8"))
    entries = validated_hooks(hooks, platform, declared, recorded_interpreter(manifest))
    if not execute_hooks:
        return {"ok": True, "files": len(actual), "hooks_executed": 0}
    for event, argv, timeout in entries:
        run_hook(target, platform, event, argv, timeout)
    return {"ok": True, "files": len(actual), "hooks_executed": len(entries), "platform": platform}
