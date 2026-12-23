"""훅의 대화별 안내 기록이 실제 사용자 캐시에 남지 않게 시험마다 빈 폴더를 씁니다."""

import os
import tempfile
import unittest
from unittest import mock


def isolate_cache(case: unittest.TestCase):
    """이 시험과 그 하위 프로세스의 XDG_CACHE_HOME을 임시 폴더로 바꿉니다."""
    temporary = tempfile.TemporaryDirectory()
    case.addCleanup(temporary.cleanup)
    patcher = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": temporary.name})
    patcher.start()
    case.addCleanup(patcher.stop)
