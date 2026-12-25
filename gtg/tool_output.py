"""명령의 큰 출력을 대화에 들어가기 전에 한 번 줄입니다.

Antigravity의 PostToolUse는 overwriteResult로 도구 출력을 바꿀 수 있습니다(App 2.38.0, CLI 1.5.21
이상, https://antigravity.google/docs/hooks, 2026-12-23 확인). 원문을 대화의 artifact 폴더에
저장한 경우에만 바꾸며, 파일 본문과 변경분을 보여 주는 명령은 건드리지 않습니다.
"""

from __future__ import annotations

from pathlib import Path
import re


# 이보다 짧은 출력은 그대로 둡니다. 통과한 실행은 마지막 요약이면 충분하므로 더 일찍 줄입니다.
# 보관 출력에 8천 자 상한을 둔 측정(https://arxiv.org/abs/2612.11850, 2026-12-07)을 따른 값이며
# 이 저장소에서 모델 비용을 잰 값은 아닙니다.
PASSED_THRESHOLD = 4_000
FAILED_THRESHOLD = 10_000
# 검색·목록·로그처럼 빌드가 아닌 출력입니다. 도구 출력을 약 2천 토큰으로 묶은 비교에서 비용이 14~26%
# 줄고 성공률 차이는 검출되지 않았습니다(https://arxiv.org/abs/2612.05657, 2026-12-25 확인). 그 비교는
# 원문을 버렸고 여기서는 파일로 남깁니다. 내용이 더 다양하므로 기준은 넉넉히 둡니다.
OTHER_THRESHOLD = 16_000

EXIT = re.compile(r"exited with code (-?\d+)")


def judge(command: str, result: str, error: object) -> tuple[str | None, bool, str]:
    """줄일 출력이면 성격, 통과 여부, 종료 코드 줄을 돌려줍니다. 그대로 둘 출력의 성격은 None입니다."""
    from .shell_commands import exit_is_trusted, output_kind

    first = result.split("\n", 1)[0][:200]
    code = EXIT.search(first)
    kind = output_kind(command)
    passed = kind == "build" and bool(code) and code[1] == "0" and not error and exit_is_trusted(command)
    limit = PASSED_THRESHOLD if passed else FAILED_THRESHOLD if kind == "build" else OTHER_THRESHOLD
    return kind if kind in ("build", "other") and len(result) > limit else None, passed, first if code else ""


def save(payload: dict, text: str) -> Path | None:
    """원문을 대화의 artifact 폴더에 비공개로 남깁니다. 폴더를 모르면 남기지 않습니다."""
    folder, step = payload.get("artifactDirectoryPath"), payload.get("stepIdx")
    if not (type(step) is int and isinstance(folder, str) and Path(folder).is_absolute() and Path(folder).is_dir()):
        return None
    from .output import open_log
    import os

    descriptor, path = open_log(Path(folder) / "gtg-outputs", f"step-{step}")
    with os.fdopen(descriptor, "w", encoding="utf-8", errors="replace", newline="\n") as stream:
        stream.write(text)
    return path


def trim(payload: dict) -> dict:
    """바꿀 이유가 없거나 원문을 남길 수 없으면 빈 객체로 그대로 둡니다."""
    call, result = payload.get("toolCall"), payload.get("result")
    if not (isinstance(call, dict) and call.get("name") == "run_command" and isinstance(result, str)
            and len(result) > PASSED_THRESHOLD):
        return {}
    arguments = call.get("args")
    command = arguments.get("CommandLine") if isinstance(arguments, dict) else None
    if not isinstance(command, str):
        return {}
    kind, passed, first = judge(command, result, payload.get("error"))
    path = save(payload, result) if kind else None
    if path is None:
        return {}
    from .output import compact, ends

    notice = f"[GTG 요약: 원문 {len(result)}자 중 일부입니다. 전체 출력: {path} — 더 필요하면 명령을 다시 돌리지 말고 이 파일에서 검색하세요.]"
    body = compact(result, passed) if kind == "build" else ends(result)
    return {"overwriteResult": "\n".join([*filter(None, (notice, first)), body])}
