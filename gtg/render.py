"""명령 결과 JSON을 읽는 쪽에 맞춰 씁니다.

모델이 읽을 때는 들여쓰기 공백도 토큰이 되고 이후 모든 호출의 입력에 다시 실립니다. 그래서 터미널이
아니면 최상위 항목과 객체 목록의 원소만 한 줄씩 나누고 안쪽은 붙여 씁니다. 두 형식 모두 유효한 JSON이며
내용은 같습니다.
"""

from __future__ import annotations

import json
import sys


def utf8_output():
    """Windows의 파이프는 지역 코드 페이지와 CRLF를 써서 한글 결과가 깨지거나 쓰기가 실패합니다."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")


def compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def lean(document: dict) -> str:
    entries = []
    for name, value in document.items():
        if isinstance(value, list) and len(value) > 1 and all(isinstance(item, dict) for item in value):
            text = "[\n" + ",\n".join(map(compact, value)) + "]"
        else:
            text = compact(value)
        entries.append(f"{compact(name)}:{text}")
    return "{" + ",\n".join(entries) + "}"


def emit(document: dict):
    print(json.dumps(document, ensure_ascii=False, indent=2) if sys.stdout.isatty() else lean(document))
