"""경로가 링크를 지나는지 확인합니다. Windows에서는 폴더 연결(junction)도 링크로 봅니다."""

from __future__ import annotations

import os
from pathlib import Path
import stat


def link_info(info: os.stat_result) -> bool:
    """lstat 결과가 링크인지 봅니다. 클라우드 동기화 폴더의 자리 표시 파일은 링크가 아닙니다."""
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def is_link(path: Path) -> bool:
    try:
        return link_info(os.lstat(path))
    except (OSError, ValueError):
        return False


def through_link(path: Path) -> bool:
    """경로 자신이나 상위 폴더 가운데 링크가 있으면 참입니다."""
    return any(is_link(item) for item in (path, *path.parents))
