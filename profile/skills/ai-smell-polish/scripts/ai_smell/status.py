"""'~하지 않았습니다'를 상태로, '~일 것입니다' 같은 추측형을 확정형으로 바꿉니다.

추측형을 확정형으로 바꾸면 글의 확신 정도가 달라집니다. 필자가 확정형을 원칙으로 정해 기본 단계에서 고칩니다.
'~할 수 있습니다'는 가능과 능력을 말하므로 건드리지 않습니다.
"""
from __future__ import annotations

import re
from typing import List, Optional

from .flow import _Doc, _jong
from .model import Edit


def _quoted(masked: str, pos: int) -> bool:
    head = masked[max(0, pos - 200):pos].rsplit("\n", 1)[-1]
    return bool(head.count("'") % 2 or head.count('"') % 2 or head.count("‘") > head.count("’")
                or head.count("“") > head.count("”"))


def _sentence_head(masked: str, pos: int) -> str:
    return re.split(r"[.!?\n]", masked[max(0, pos - 60):pos])[-1]


# ---------------------------------------------------------------- 안 한 일 -> 상태

_NOUN = r"(?:커밋|푸시|배포|릴리즈|갱신|업데이트|확인|검증|비교|시험|테스트|측정|실행|설치|반영|적용|점검|검토|등록|업로드)"
_TAIL = {"습니다": "입니다", "어요": "이에요", "고": "이고", "으며": "이며", "지만": "이지만", "는데": "인데"}
_END = r"(?P<end>습니다|어요|고(?![가-힣])|으며|지만|는데)"
_NOT_DONE = re.compile(rf"(?:(?<=[^\s])(?:을|를)(?= ))?(?P<lead> ?)(?<![가-힣])(?P<noun>{_NOUN})"
                       rf"(?:(?:은|는|을|를)|(?P<also>도))?\s?(?:(?:해\s?보|하)(?:지(?:는|도)?|진))\s?않았{_END}")
_NOT_TRIED = re.compile(r"(?<![가-힣])(?P<verb>해|써|돌려) ?보(?:지(?:는|도)?|진)\s?않았" + _END)
_KEPT = re.compile(r"(?<![가-힣])(?:고치|바꾸|건드리|손대|수정하|변경하)지(?:는|도)?\s?않았" + _END)
# 부정을 강조하거나 남의 일을 전하는 문장은 뜻이 달라지므로 둡니다.
_LEAVE = re.compile(r"전혀|하나도|아무|절대|결코|누구|(?:그|그녀|씨|측|회사|정부|관계자)(?:는|은)(?![가-힣])")


def _state(m: "re.Match[str]") -> str:
    if m.re is _KEPT:
        return "그대로 두었" + m["end"]
    if m.re is _NOT_TRIED:
        return f"{m['verb']} 보기 전{_TAIL[m['end']]}"
    return f"{m['lead']}{m['noun']}{'도' if m['also'] else ''} 전{_TAIL[m['end']]}"


def states(doc: _Doc) -> List[Edit]:
    out = []
    for pattern in (_NOT_DONE, _NOT_TRIED, _KEPT):
        for m in pattern.finditer(doc.masked):
            if (_quoted(doc.masked, m.start()) or _LEAVE.search(_sentence_head(doc.masked, m.start()))
                    or doc.masked[m.end():m.end() + 1] == "?"):
                continue
            out.append(Edit(m.start(), m.end(), _state(m), "ko.status.not-done", "standard",
                            before=doc.text[m.start():m.end()]))
    return out


# ---------------------------------------------------------------- 추측형 -> 확정형

_CLOSE = r"(?=[.!]|[ \t]*$)"
_SEEMS = r"(?:것 같(?:습니다|아요)|것으로 (?:보입니다|보여집니다|예상됩니다|추정됩니다|판단됩니다|생각됩니다)|듯(?: )?(?:합니다|해요|싶습니다))"
# '는', '인' 꼴을 먼저 봅니다. 뒤의 관형형 갈래가 '만드는'을 먼저 삼키지 않게 하려는 것입니다.
_FORMAL = re.compile(rf"(?<![가-힣])(?:(?P<now>[가-힣]+)는 {_SEEMS}|(?P<be>[가-힣]+)인 {_SEEMS}"
                     rf"|(?P<will>[가-힣]+) (?:것입니다|거예요|{_SEEMS})){_CLOSE}", re.M)
_PLAIN = re.compile(rf"(?<![가-힣])(?P<word>[가-힣]+) (?:것이다|것 같다|것으로 (?:보인다|예상된다|추정된다)){_CLOSE}", re.M)
_CAUSE = re.compile(rf"(?<![가-힣])(?P<what>[가-힣]+?)(?:으로|로) (?:보입니다|추정됩니다|판단됩니다|생각됩니다){_CLOSE}", re.M)
_MAYBE = re.compile(r"(?<![가-힣])아마(?:도)?,? ")
# 'ㅂ 불규칙'의 관형형. 여기 없는 '-울'은 '배울 -> 배웁니다'처럼 규칙대로 바꿉니다.
_B_IRREGULAR = {"어려울": "어렵", "쉬울": "쉽", "가벼울": "가볍", "무거울": "무겁", "더울": "덥", "추울": "춥", "매울": "맵",
                "가까울": "가깝", "고마울": "고맙", "반가울": "반갑", "뜨거울": "뜨겁", "차가울": "차갑", "즐거울": "즐겁",
                "아름다울": "아름답", "로울": "롭", "러울": "럽"}
# 'ㄹ' 받침 명사 뒤의 '것'은 소유를 말합니다("서울 것입니다").
_NOUNS = ("파일", "메일", "서울", "아들", "오늘", "내일", "마늘", "하늘", "바늘", "그늘", "겨울", "가을", "마을",
          "얼굴", "거울", "연필", "모델", "호텔", "채널", "패널", "레벨", "스타일", "테이블", "말")


def _with_jong(char: str, jong: int) -> str:
    return chr(ord(char) - _jong(char) + jong)


def definite(word: str) -> Optional[str]:
    """'할', '먹을', '빠를' 같은 관형형을 '합니다', '먹습니다', '빠릅니다'로 바꿉니다. 관형형이 아니면 None."""
    if word.endswith(_NOUNS):
        return None
    for tail, stem in _B_IRREGULAR.items():
        if word.endswith(tail):
            return word[:-len(tail)] + stem + "습니다"
    if word.endswith("을") and len(word) >= 2:
        before = word[-2]
        jong = _jong(before)
        if jong == 0:                                   # '나을' -> '낫습니다'
            return word[:-2] + _with_jong(before, 19) + "습니다"
        if jong == 8:                                   # '들을' -> '듣습니다'
            return word[:-2] + _with_jong(before, 7) + "습니다"
        return word[:-1] + "습니다"
    if _jong(word[-1]) == 8:                            # '할' -> '합니다', '만들' -> '만듭니다'
        return word[:-1] + _with_jong(word[-1], 17) + "니다"
    return None


def _present(stem: str) -> str:
    """'하는', '먹는'의 어간을 '합니다', '먹습니다'로."""
    return stem[:-1] + _with_jong(stem[-1], 17) + "니다" if _jong(stem[-1]) == 0 else stem + "습니다"


def _plain(word: str) -> Optional[str]:
    """한다체는 동사와 형용사의 끝이 달라 분명한 꼴만 바꿉니다."""
    for tail, done in (("아닐", "아니다"), ("일", "이다"), ("될", "된다"), ("있을", "있다"), ("없을", "없다"), ("좋을", "좋다"),
                       ("많을", "많다"), ("적을", "적다"), ("같을", "같다"), ("빠를", "빠르다"), ("느릴", "느리다"),
                       ("다를", "다르다")):
        if word.endswith(tail) and not word.endswith(_NOUNS):
            return word[:-len(tail)] + done
    if word.endswith("을") and len(word) >= 2 and _jong(word[-2]) == 20:
        return word[:-1] + "다"
    return None


def _definite_match(m: "re.Match[str]") -> Optional[str]:
    if m.re is _PLAIN:
        return _plain(m["word"])
    if m["will"]:
        return definite(m["will"])
    if m["now"]:
        return _present(m["now"])
    if m["be"].endswith(("보", "쌓", "놓", "쓰", "섞", "묶")):   # '보인'은 '보이다'의 과거
        return None
    return m["be"] + "입니다"


def certainties(doc: _Doc) -> List[Edit]:
    found = []
    for pattern in (_FORMAL, _PLAIN):
        for m in pattern.finditer(doc.masked):
            after = _definite_match(m)
            if after and not _quoted(doc.masked, m.start()):
                found.append((m.start(), m.end(), after))
    for m in _CAUSE.finditer(doc.masked):
        if re.search(r"원인|이유", _sentence_head(doc.masked, m.start())) and not _quoted(doc.masked, m.start()):
            what = m["what"]
            found.append((m.start(), m.end(), what + "입니다"))
    out = []
    for start, end, after in found:
        out.append(Edit(start, end, after, "ko.status.definite", "standard", before=doc.text[start:end]))
        head = _sentence_head(doc.masked, start)
        maybe = _MAYBE.search(head)
        if maybe:
            a = start - len(head) + maybe.start()
            out.append(Edit(a, a + len(maybe.group(0)), "", "ko.status.definite", "standard",
                            before=doc.text[a:a + len(maybe.group(0))]))
    return out


def edits(text: str, *, tier: str, genre: str) -> List[Edit]:
    """상태 표현과 확정 표현 교정안. 문학 글의 서술은 그대로 둡니다."""
    if tier == "safe" or genre == "literary":
        return []
    doc = _Doc(text)
    return states(doc) + certainties(doc)
