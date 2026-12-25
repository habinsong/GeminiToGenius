#!/usr/bin/env python3
"""설치된 패키지에서 현재 작업공간을 유지하며 GTG를 실행합니다."""

import sys

# Windows의 지역 코드 페이지에서도 오류 문구가 깨지지 않게 합니다.
sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
if len(sys.argv) > 1 and sys.argv[1] == "hook":
    from gtg.hooks import main
    del sys.argv[1]
else:
    from gtg.__main__ import main
    from gtg.render import utf8_output
    utf8_output()

raise SystemExit(main())
