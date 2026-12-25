"""프로세스가 끝나면 운영체제가 풀어 주는 배타 파일 잠금입니다."""

from __future__ import annotations

import os
import time

try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

# Windows의 잠금은 잠근 구간을 다른 프로세스가 읽지도 못하게 막습니다. 내용이 없는 먼 위치 한 바이트만 잠급니다.
OFFSET = 1 << 30


def windows_lock(descriptor: int, mode: int):
    position = os.lseek(descriptor, 0, os.SEEK_CUR)
    os.lseek(descriptor, OFFSET, os.SEEK_SET)
    try:
        msvcrt.locking(descriptor, mode, 1)
    finally:
        os.lseek(descriptor, position, os.SEEK_SET)


def acquire(descriptor: int) -> bool:
    """기다리지 않고 잠급니다. 다른 곳에서 잠갔으면 False이고, 잠글 수 없는 파일이면 OSError입니다."""
    if fcntl is not None:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True
    try:
        windows_lock(descriptor, msvcrt.LK_NBLCK)
    except PermissionError:
        return False
    return True


def wait(descriptor: int, seconds: float = 10):
    """잠길 때까지 기다립니다."""
    deadline = time.monotonic() + seconds
    while not acquire(descriptor):
        if time.monotonic() > deadline:
            raise TimeoutError("다른 프로세스가 파일을 계속 잠그고 있습니다.")
        time.sleep(0.02)


def release(descriptor: int):
    if fcntl is not None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    else:
        windows_lock(descriptor, msvcrt.LK_UNLCK)
