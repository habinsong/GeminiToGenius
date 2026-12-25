"""호스트별 계약 차이를 한 곳에서 정의합니다. 다른 모듈은 이 값을 참조합니다."""

from __future__ import annotations

import re

# Antigravity Desktop·IDE와 Antigravity CLI는 같은 하네스를 사용하므로 훅 계약이 같습니다.
# 설치 위치만 다릅니다. Gemini CLI 확장은 별도 계약을 유지합니다.
ANTIGRAVITY = ("antigravity", "antigravity-cli")
PLATFORMS = (*ANTIGRAVITY, "gemini-cli")

EVENTS = {**{name: ("PreInvocation", "Stop", "PostToolUse") for name in ANTIGRAVITY},
          "gemini-cli": ("BeforeAgent", "AfterAgent")}

NAME = "geminitogenius"

# 기존 패키지의 문자 상한을 유지하며, Antigravity의 현재 바이트 한도도 함께 지킵니다.
MAX_RULE_CHARACTERS = 12000
MAX_RULE_BYTES = 24000

# 설치기가 관리하는 호스트·범위별 상위 폴더입니다. 이동 기록도 이 목록만 허용합니다.
INSTALL_ROOTS = {("antigravity", "workspace"): ".agents/plugins",
                 ("antigravity", "global"): ".gemini/config/plugins",
                 ("antigravity-cli", "global"): ".gemini/antigravity-cli/plugins",
                 ("gemini-cli", "global"): ".gemini/extensions"}

# 호스트가 스스로 만드는 설정 파일입니다. 자동 감지는 이 근거만 사용합니다.
# Gemini CLI는 이 설치기가 구분할 고유한 표식을 확인하지 못해 명시적으로만 설치합니다.
HOST_MARKERS = {"antigravity": ".gemini/config/config.json",
                "antigravity-cli": ".gemini/antigravity-cli/settings.json"}


def antigravity(platform: str) -> bool:
    """Antigravity 계열이면 참입니다. 지원하지 않는 이름은 거부합니다."""
    if platform not in PLATFORMS:
        raise ValueError("지원하지 않는 호스트입니다.")
    return platform in ANTIGRAVITY


SESSION_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


def session_id(value: object) -> str:
    """호스트가 준 세션 식별자를 확인합니다."""
    if not isinstance(value, str) or not SESSION_ID.fullmatch(value):
        raise ValueError("호스트 세션 식별자가 올바르지 않습니다.")
    return value


def session_key(platform: str, value: object) -> str:
    """저장소에는 원래 식별자 대신 호스트와 묶은 해시를 남깁니다."""
    antigravity(platform)
    # 상태가 없는 호출에는 필요 없으므로 늦게 불러옵니다.
    from .digests import sha256

    return sha256(f"{platform}:{session_id(value)}".encode()).hexdigest()
