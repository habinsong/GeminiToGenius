"""훅이 매 호출 쓰는 SHA-256입니다. 값은 hashlib.sha256과 같습니다.

hashlib을 불러오면 OpenSSL 라이브러리가 함께 올라와 훅 한 번에 수 밀리초가 더 듭니다. 짧은 문자열의
지문에는 CPython에 내장된 구현이면 충분하므로 그것을 먼저 쓰고, 없으면 hashlib을 씁니다.
"""

try:
    from _sha2 import sha256
except ImportError:
    try:
        from _sha256 import sha256  # Python 3.11까지의 이름입니다.
    except ImportError:
        from hashlib import sha256

__all__ = ["sha256"]
