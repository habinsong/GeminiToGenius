"""이 대화에 이미 넣은 안내를 다시 넣지 않도록 지문을 남깁니다.

Antigravity가 주입한 systemMessage는 대화 기록에 남아 이후 모든 모델 호출의 입력에 다시
실립니다. 공식 훅 문서는 내용이 바뀔 때만 넣으라고 안내합니다
(https://antigravity.google/docs/hooks, 2026-12-23 확인). 원문은 저장하지 않고 대화별 파일에
해시만 두며, 읽거나 쓰지 못하면 안내를 다시 넣는 쪽을 택합니다.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import time

from .digests import sha256


# 대화를 압축하면 지난 안내가 요약에서 빠질 수 있는데 훅은 압축 시점을 알 수 없습니다. 그래서
# 궤적이 이만큼 늘었거나 도로 줄었으면 같은 내용도 다시 넣습니다. 측정값이 아닌 설계값입니다.
REFRESH_STEPS = 150
KEEP_SECONDS = 30 * 24 * 3600


def folder() -> Path:
    configured = os.environ.get("XDG_CACHE_HOME", "")
    base = Path(configured) if Path(configured).is_absolute() else Path.home() / ".cache"
    return base / "geminitogenius" / "notices"


def fresh(conversation: str, parts: dict, steps: object) -> dict:
    """대화에 아직 없는 부분만 원래 순서로 돌려줍니다. conversation은 해시한 세션 키입니다."""
    parts = {name: text for name, text in parts.items() if text}
    if not parts:
        return parts
    steps = steps if type(steps) is int and steps >= 0 else None
    try:
        path = folder() / conversation
        record = load(path)
        result = {}
        for name, text in parts.items():
            digest = sha256(text.encode()).hexdigest()
            if not already_sent(record.get(name), digest, steps):
                result[name] = text
                record[name] = [digest, steps]
        if result:
            save(path, record)
        return result
    except (OSError, RuntimeError):
        return parts


def already_sent(entry: object, digest: str, steps: int | None) -> bool:
    if not isinstance(entry, list) or len(entry) != 2 or entry[0] != digest:
        return False
    before = entry[1]
    if steps is None or type(before) is not int:
        return True
    return before <= steps < before + REFRESH_STEPS


def load(path: Path) -> dict:
    """깨진 기록은 빈 기록으로 보고 새로 씁니다."""
    try:
        record = json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def save(path: Path, record: dict):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        prune(path.parent)
    temporary = path.with_name(f"{path.name}.{os.getpid()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(record, stream)
    try:
        os.replace(temporary, path)
    except OSError:
        # Windows는 다른 훅이 읽는 중인 파일을 바꾸지 못합니다. 이번 기록은 버리고 다음에 다시 안내합니다.
        temporary.unlink(missing_ok=True)
        raise


def prune(directory: Path):
    """새 대화를 기록할 때 한 달 넘게 바뀌지 않은 기록을 지웁니다."""
    limit = time.time() - KEEP_SECONDS
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < limit:
                os.unlink(entry.path)
