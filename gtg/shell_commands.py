"""셸 명령 한 줄이 무엇을 하는지 구분합니다. 실행하지 않고 문자열만 봅니다.

모델은 `cd app && pytest 2>&1 | tail -80; echo $?`처럼 명령을 이어 씁니다. 한 명령에만 맞춘 필터는
측정에서 3,451번 가운데 3번만 작동했습니다(https://arxiv.org/abs/2612.05657, 2026-12-25 확인).
그래서 명령을 구간과 파이프 단계로 나누고 각 단계의 첫 단어로 판단합니다. 따옴표는 해석하지 않으며,
잘못 나뉘면 파일 내용을 보여 주는 명령으로 보아 출력을 그대로 두는 쪽이 됩니다. Windows에서는 에이전트가
PowerShell을 쓰므로 그 명령과 별칭도 같은 기준으로 봅니다.
"""

from __future__ import annotations

import re


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)(?:\n.*?)??(?:\n[ \t]*\2(?=\s|$)|\Z)", re.S)
HERE_STRING = re.compile(r"@(['\"])\n.*?(?:\n\1@|\Z)", re.S)
REDIRECT = re.compile(r"\d?>&\d|&>>?\s*\S+")
WRITE = re.compile(r"(?<![<>&=-])>>?\s*(['\"]?)([^\s'\"|;&<>()]+)\1|\btee\s+(?:-a\s+)?(['\"]?)([^\s'\"|;&<>()]+)\3")
PIPELINE = re.compile(r"&&|\|\||[;&\n`]|\$\(|[(){}](?=\s|$)|(?:^|(?<=\s))\(")
PREFIX = re.compile(r"(?:\$env:\w+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"']*)(?:\s+|$)|\$\w+\s*=\s*|(?:env|time|nice|command|timeout\s+\d+[smh]?)\s+|[A-Za-z_]\w*=(?:\"[^\"]*\"|'[^']*'|[^\s\"']*)(?:\s+|$))*")
NEUTRAL = re.compile(r"(?:(?:cd|pushd|popd|export|set|unset|source|\.|echo|printf|true|false|exit|sleep|test|\[|pwd|which"
                     r"|if|then|else|fi|for|do|done|while"
                     r"|(?i:set-location|push-location|pop-location|get-location|write-output|write-host|start-sleep)"
                     r"|-\w+)(?:\s|$)|\$\w+(?:\s*$|\s+-[a-z]+\s|\.\w))")
BUILD = re.compile(
    r"(?:[^\s\"']*/)?(?:"
    r"(?:pytest|tox|nox|jest|vitest|mocha|tsc|eslint|ruff|mypy|pyright|make|ninja|ctest|mvn|mvnw|gradle|gradlew"
    r"|xcodebuild|msbuild)(?=\s|$)"
    r"|cargo\s+(?:build|test|check|clippy)(?=\s|$)"
    r"|go\s+(?:build|test|vet)(?=\s|$)"
    r"|(?:npm|pnpm|yarn|bun)\s+(?:test|run|install|ci|build)(?=\s|$)"
    r"|(?:dotnet|swift|bazel|docker)\s+(?:build|test)(?=\s|$)"
    r"|cmake\s+--build(?=\s|$)"
    r"|(?:uv|poetry)\s+run\s+(?:pytest|tox|nox|ruff|mypy|pyright|python3?\s+-m\s+(?:pytest|unittest))(?=\s|$)"
    r"|pip3?\s+install(?=\s|$)"
    r"|(?:python3?(?:\.\d+)?|py(?:\s+-\d[\d.]*)?)\s+(?:-[BuOI]\s+|-X\s*\S+\s+)*-m\s+(?:pytest|unittest|tox|mypy|pip\s+install)(?=\s|$)"
    r"|npx\s+(?:jest|vitest|tsc|eslint)(?=\s|$))")
GIT = r"git(?:\s+-[cC]\s+\S+|\s+--?[\w-]+(?:=\S+)?)*\s+"
# 파일 본문이나 변경분을 보여 주는 명령입니다. 편집할 때 그대로 찾아야 하는 글이라 줄이면 수정이 실패합니다
# (https://arxiv.org/abs/2607.12161, 2026-12-25 확인: 패치 적용 27/40에서 15/40).
VIEW = re.compile(r"(?:cat|head|tail|less|more|bat|nl|sed|awk|gawk|perl|jq|yq|diff|patch|xxd|hexdump|strings"
                  r"|(?i:get-content|gc|type|format-hex)|" + GIT + r"(?:diff|show|blame|cat-file|grep|log\s(?:.*\s)?-\w*p))(?:\s|$)")
# 파이프 뒤에서 앞 명령의 출력을 거르기만 하는 명령입니다.
FILTER = re.compile(r"(?:head|tail|grep|egrep|rg|sort|uniq|wc|cut|tr|sed|awk|jq|tee|cat|less|more|column|fold"
                    r"|(?i:select-object|select|select-string|sls|findstr|find|sort-object|measure-object|measure|where-object"
                    r"|where|out-string|out-host|out-null|format-table|format-list|ft|fl|tee-object))(?:\s|$)")
# 코드를 실행하지 않는 명령입니다. 수정 뒤에 이것만 했다면 고친 것을 돌려 본 것이 아닙니다.
INERT = re.compile(r"(?:ls|grep|egrep|rg|find|fd|tree|wc|stat|file|du|sort|uniq|cut|tr|tee|column|mkdir|touch|rm|rmdir|cp|mv|ln"
                   r"|chmod|chown|git|gh|(?:npm|pnpm|yarn|bun)\s+(?:install|ci|i|add)|pip3?\s+install"
                   r"|(?:python3?|py(?:\s+-\d[\d.]*)?)\s+-m\s+pip"
                   r"|(?i:dir|get-childitem|gci|select-string|sls|findstr|where|get-command|gcm|copy|move|del|erase|md|rd|ren"
                   r"|new-item|ni|remove-item|ri|copy-item|cpi|move-item|mi|rename-item|rni|test-path|resolve-path|get-item|gi"
                   r"|get-date|get-process|icacls|attrib|set-content|add-content|out-file|out-null|out-string|select-object"
                   r"|sort-object|measure-object|where-object|format-table|format-list|tee-object))(?:\s|$)"
                   r"|\[[\w.]+\]::")
SHELL_EDIT = re.compile(r"(?i:set-content|add-content|out-file|tee-object)\s|\[(?:System\.)?IO\.File\]::(?:Write|Append)All"
                        r"|(?:sed\s+(?:-\S+\s+)*-i|sed\s+--in-place|perl\s+(?:-\S+\s+)*-\w*i)")


PROGRAM = re.compile(r"(?:\"([^\"\n]+)\"|'([^'\n]+)'|(\S+))(.*)", re.S)
EXTENSION = re.compile(r"\.(?:exe|cmd|bat|ps1)$", re.I)


def bare(stage: str) -> str:
    """따옴표로 묶은 실행 파일, 역슬래시 경로와 .exe 같은 확장자를 떼어 이름만 남깁니다."""
    match = PROGRAM.match(stage)
    if not match:
        return stage
    program = match[1] or match[2] or match[3]
    if match[3] and "\\" not in program and not EXTENSION.search(program):
        return stage
    name = EXTENSION.sub("", re.split(r"[\\/]", program)[-1]) + match[4]
    # 작업공간의 `.\test.cmd`를 셸의 test로 보지 않도록, 아는 도구일 때만 바꿉니다.
    return name if BUILD.match(name) or VIEW.match(name) or INERT.match(name) else stage


def script(command: str) -> str:
    """명령이 아닌 본문(heredoc과 PowerShell here-string)과 출력 합치기 표시를 뺍니다."""
    return REDIRECT.sub(" ", HEREDOC.sub(r"\3", HERE_STRING.sub("echo", command)))


def pipelines(command: str) -> list[list[str]]:
    """명령을 파이프라인으로, 파이프라인을 단계로 나눕니다. heredoc 본문은 명령이 아니므로 뺍니다."""
    found = []
    for pipeline in PIPELINE.split(script(command)):
        stages = [stage.strip() for stage in pipeline.split("|")]
        stages = [bare(stage[PREFIX.match(stage).end():]) for stage in stages]
        if any(stages):
            found.append([stage for stage in stages if stage])
    return found


def output_kind(command: str) -> str | None:
    """명령 출력의 성격입니다. view는 줄이지 않을 본문, build는 빌드·시험, other는 그 밖의 출력입니다."""
    kinds = set()
    for first, *rest in pipelines(command):
        rest = [stage for stage in rest if not FILTER.match(stage)]
        for stage in (first, *rest):
            shown = stage[6:].lstrip() if stage.startswith("xargs ") else stage
            if VIEW.match(shown) or (shown is not stage and VIEW.search(shown)):
                return "view"
            if not NEUTRAL.match(stage):
                kinds.add("build" if BUILD.match(stage) else "other")
    return "other" if "other" in kinds else "build" if kinds else None


def exit_is_trusted(command: str) -> bool:
    """마지막 종료 코드 0이 모든 구간의 성공을 뜻하는지 봅니다.

    `pytest | tail`과 `pytest; echo done`의 종료 코드는 뒤 명령의 것이라 실패한 시험도 0으로 끝납니다.
    """
    text = script(command).strip().rstrip(";")
    if "||" in text or ("|" in text and "pipefail" not in text):
        return False
    return not re.search(r";|\n|(?<!&)&(?!&)", re.sub(r"\bset\s+-\w+(?:\s+pipefail)?\s*[;\n]|\b(?:export\s+)?\w+=\S*\s*;", " ", text))


def effect(command: str, code_suffixes: frozenset[str]) -> str | None:
    """코드를 실행했으면 run, 셸로 코드 파일만 고쳤으면 edit, 둘 다 아니면 None입니다."""
    stages = [stage for pipeline in pipelines(command) for stage in pipeline]
    edited = any(SHELL_EDIT.match(stage) and names_code(stage, code_suffixes) for stage in stages)
    for match in WRITE.finditer(script(command)):
        edited = edited or names_code(match[2] or match[4] or "", code_suffixes)
    if any(not (NEUTRAL.match(stage) or VIEW.match(stage) or INERT.match(stage)) for stage in stages):
        return "run"
    return "edit" if edited else None


def names_code(text: str, code_suffixes: frozenset[str]) -> bool:
    return any("." + word.rsplit(".", 1)[1].lower() in code_suffixes
               for word in re.split(r"[\s'\"]+", text) if "." in word)
