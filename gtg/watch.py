"""검증 대상 파일의 지문과 크기를 셉니다.

상태 조회와 종료 훅이 매번 다시 읽는 곳이라 파일 수만큼 비용이 듭니다. 경로 객체를 만들지 않고 폴더를
훑으며, 한 조회 안에서 같은 파일을 여러 검사가 감시하면 내용은 한 번만 읽습니다.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat

from .links import is_link, link_info
from .spec import private, relative


# 훅은 5초 안에 상태를 만들어야 하고 상태 조회는 검증 대상을 다시 읽습니다.
# 검사 하나가 예산을 넘지 않도록 상한을 둡니다.
MAX_WATCH_FILES = 20000
MAX_WATCH_BYTES = 200 * 1024 * 1024
CHUNK = 1024 * 1024


class ScopeTooLarge(ValueError):
    """검증 대상이 훅 예산을 넘었습니다. 호출자가 실제 상한을 담은 안내로 바꿉니다."""


def limit_message() -> str:
    return (f"검증 대상이 너무 넓습니다. 작업 전체가 파일 {MAX_WATCH_FILES}개·"
            f"{MAX_WATCH_BYTES // (1024 * 1024)}MB 이하가 되도록 watch 범위를 좁히세요. "
            "생성물과 의존성 폴더는 제외합니다.")


def names_in(folder: str, prefix: str) -> list[tuple[str, str]]:
    """폴더 바로 아래의 (실제 경로, 작업공간 기준 이름)입니다. 제외 경로는 이름만 보고 뺍니다."""
    with os.scandir(folder) as entries:
        return [(entry.path, prefix + entry.name) for entry in entries if not private(Path(prefix + entry.name))]


def entry_point(root: Path, value: str) -> tuple[str, str, str]:
    """감시 경로의 실제 위치, 작업공간 기준 이름, 하위 항목에 붙일 앞부분입니다."""
    path = relative(value)
    name = path.as_posix()
    return str(root / path), name, "" if name == "." else name + "/"


def scope_size(root: Path, watched: list[str], *,
               max_files: int = MAX_WATCH_FILES, max_bytes: int = MAX_WATCH_BYTES) -> tuple[int, int]:
    """검증 대상의 파일 수와 크기입니다. 내용을 읽지 않으므로 해싱보다 훨씬 쌉니다.

    상한을 넘으면 즉시 멈추고 거부합니다. 등록 시점에 알려 주어야 모델이 범위를 좁힐 수 있습니다.
    """
    root = root.resolve(strict=True)
    files = size = 0
    seen = set()
    for value in watched:
        location, name, prefix = entry_point(root, value)
        pending = [(location, name, prefix)]
        while pending:
            location, name, prefix = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            try:
                info = os.lstat(location)
                if stat.S_ISDIR(info.st_mode) and not link_info(info):
                    pending += [(path, child, child + "/") for path, child in names_in(location, prefix)]
                    continue
            except OSError:
                continue
            files += 1
            size += info.st_size
            if files > max_files or size > max_bytes:
                raise ScopeTooLarge("검증 대상이 상한을 넘었습니다.")
    return files, size


def task_scope(root: Path, checks: list[dict]) -> tuple[int, int]:
    """작업 전체가 상태 조회 한 번에 읽는 양입니다.

    훅은 연결된 작업의 모든 검사를 한 번에 처리합니다. 같은 범위는 조회 안에서 한 번만
    해싱되므로 서로 다른 범위마다 한 번씩 셉니다. 예산은 작업 전체가 함께 씁니다.
    """
    files = size = 0
    for scope in sorted({tuple(sorted(set(check["watch"]))) for check in checks}):
        try:
            counted, measured = scope_size(root, list(scope),
                                           max_files=MAX_WATCH_FILES - files,
                                           max_bytes=MAX_WATCH_BYTES - size)
        except ScopeTooLarge as error:
            raise ValueError(limit_message()) from error
        files += counted
        size += measured
    return files, size


def content_digest(location: str, info: os.stat_result, known: dict) -> str:
    """파일 내용의 SHA-256입니다. known은 한 조회 안에서만 쓰며 크기나 시각이 다르면 다시 읽습니다."""
    key = (location, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    if key not in known:
        digest = hashlib.sha256()
        descriptor = os.open(location, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        try:
            while chunk := os.read(descriptor, min(CHUNK, info.st_size + 1)):
                digest.update(chunk)
        finally:
            os.close(descriptor)
        known[key] = digest.hexdigest()
    return known[key]


def fingerprint(root: Path, watched: list[str], known: dict | None = None) -> str:
    """파일 내용·모드·삭제를 비교합니다. 제외 경로의 내용은 읽지 않습니다."""
    root = root.resolve(strict=True)
    known = {} if known is None else known
    records = {}
    files = size = 0
    for value in watched:
        location, name, prefix = entry_point(root, value)
        parent = root
        for part in Path(name).parts[:-1]:
            parent = parent / part
            if is_link(parent):
                raise ValueError("검증 대상의 심볼릭 링크는 지원하지 않습니다.")
        pending = [(location, name, prefix)]
        while pending:
            location, name, prefix = pending.pop()
            if name in records:
                continue
            try:
                info = os.lstat(location)
            except FileNotFoundError:
                records[name] = "missing"
                continue
            if link_info(info):
                raise ValueError("검증 대상의 심볼릭 링크는 지원하지 않습니다.")
            if stat.S_ISDIR(info.st_mode):
                records[name] = "directory"
                pending += [(path, child, child + "/") for path, child in names_in(location, prefix)]
            elif stat.S_ISREG(info.st_mode):
                files += 1
                size += info.st_size
                if files > MAX_WATCH_FILES or size > MAX_WATCH_BYTES:
                    raise ValueError("검증 대상이 상한을 넘었습니다. watch 범위를 좁히세요.")
                records[name] = f"{stat.S_IMODE(info.st_mode):o}:{content_digest(location, info, known)}"
            else:
                raise ValueError("검증 대상에 일반 파일이 아닌 항목이 있습니다.")
    return hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
