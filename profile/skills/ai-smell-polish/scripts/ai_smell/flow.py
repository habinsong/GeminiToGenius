"""문장이 뚝뚝 끊기는 곳을 잇고 말투를 맞춥니다. 낱말 규칙이 아니라 문장 끝과 다음 문장 첫머리를 함께 고치는 교정입니다.

잇기는 앞뒤 관계가 글에 이미 드러난 곳만 고칩니다.
- standard: 짧은 두 문장 가운데 뒤 문장이 '그리고', '하지만'(영어 And, But, So)으로 시작할 때
- strong: 접속어 없이 짧은 문장이 셋 이상 이어질 때 둘씩 '-고'로 묶습니다(영어는 It, They로 시작하는 문장). 읽고 확인해야 합니다.
어간을 확실히 알 수 있는 종결만 고칩니다. '만듭니다'처럼 ㄹ이 빠졌는지 알 수 없는 꼴은 그대로 둡니다.

말투는 평서문의 해요체를 합니다체로 바꿉니다. `--register formal`이면 모두, 기본(auto)은 합니다체 글에 섞인 것만 바꿉니다.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from typing import Iterator, List, Optional, Sequence, Tuple

from . import linkers
from .model import Edit
from .textutil import mask, paragraph_spans, protected_spans, sentence_spans

REGISTERS = ("auto", "formal", "keep")
JOIN_MAX_KO = 9                 # 뒤 문장의 접속어를 뺀 어절 수. 이보다 긴 문장은 이어 붙이면 숨이 막힙니다
JOIN_MAX_EN = 8
RUN_SHORT_KO = 6
RUN_SHORT_EN = 6
RUN_LEN = 3

_NOT_PROSE = re.compile(r"[ \t]*(?:#{1,6}[ \t]|\||>|<)")
_LIST_ITEM = re.compile(r"[ \t]*(?:[-*+•]|\d+[.)])[ \t]")
_QUOTE = re.compile(r"[\"“”「」『』|]")
_KO_LEAD = re.compile(r"(그리고|하지만|그러나|그렇지만),?[ \t]+")
_EN_LEAD = re.compile(r"(And|But|So),?[ \t]+")
_EN_SAFE = frozenset("the it this that these those they we a an there he she its their our your you then now some no "
                     "one each all most many when if".split())

# ---------------------------------------------------------------- 한국어 어미

_STEMS = {"빨라요": "빠르", "달라요": "다르", "몰라요": "모르", "보여요": "보이", "알려요": "알리", "걸려요": "걸리",
          "느려요": "느리", "바빠요": "바쁘", "예뻐요": "예쁘", "아파요": "아프", "커요": "크", "써요": "쓰",
          "나와요": "나오", "올라요": "오르", "내려요": "내리", "바꿔요": "바꾸", "만들어요": "만들", "알아요": "알",
          "살아요": "살", "열어요": "열", "줘요": "주", "드려요": "드리", "봐요": "보"}
# 끝 음절 뭉치 -> 연결어미 앞에 남길 어간
_JOIN_ENDINGS = (("아니에요", "아니"), ("이에요", "이"), ("예요", ""), ("해요", "하"), ("돼요", "되"),
                 ("아닙니다", "아니"), ("입니다", "이"), ("합니다", "하"), ("됩니다", "되"), ("집니다", "지"), ("습니다", ""))
_FORMAL = (("아니에요", "아닙니다"), ("아니예요", "아닙니다"), ("거예요", "것입니다"), ("거에요", "것입니다"),
           ("이에요", "입니다"), ("예요", "입니다"), ("해요", "합니다"), ("돼요", "됩니다"), ("되요", "됩니다"))


# 'ㅂ니다'로 끝나 ㄹ 탈락 여부를 글자만으로 알 수 없는 꼴 가운데 자주 쓰는 것. 적어 둔 것만 잇습니다.
_NIDA_STEMS = {word: stem for stem, word in (pair.split(":") for pair in (
    "빠르:빠릅니다 느리:느립니다 다르:다릅니다 모르:모릅니다 오르:오릅니다 크:큽니다 쓰:씁니다 보:봅니다 가:갑니다 오:옵니다 "
    "나오:나옵니다 바쁘:바쁩니다 예쁘:예쁩니다 아프:아픕니다 알리:알립니다 걸리:걸립니다 내리:내립니다 올리:올립니다 "
    "늘리:늘립니다 돌리:돌립니다 달리:달립니다 열리:열립니다 바꾸:바꿉니다 나누:나눕니다 지우:지웁니다 채우:채웁니다 "
    "세우:세웁니다 낮추:낮춥니다 맞추:맞춥니다 갖추:갖춥니다 남기:남깁니다 생기:생깁니다 넘기:넘깁니다 만들:만듭니다"
).split())}


def _jong(char: str) -> int:
    return (ord(char) - 0xAC00) % 28 if "가" <= char <= "힣" else -1


def _with_nida(stem: str) -> str:
    """받침 없는 어간이나 ㄹ 받침 어간에 'ㅂ니다'를 붙입니다."""
    last = ord(stem[-1]) - 0xAC00
    return stem[:-1] + chr(0xAC00 + last - last % 28 + 17) + "니다"


def _batchim_yo(core: str) -> bool:
    """'먹어요', '좋아요', '했어요'처럼 받침 어간에 '아요/어요'가 붙은 꼴. ㄹ 받침은 'ㄷ 불규칙'과 섞여 뺍니다."""
    return len(core) >= 3 and core[-2:] in ("아요", "어요") and _jong(core[-3]) not in (-1, 0, 8)


def join_stem(core: str) -> Optional[Tuple[int, str]]:
    """문장(마침표 제외)의 (잘라낼 위치, 덧붙일 어간). 뒤에 '고'나 '지만'을 붙이면 됩니다."""
    for word, stem in _STEMS.items():
        if core.endswith(word) and (len(core) == len(word) or core[-len(word) - 1] == " "):
            return len(core) - len(word), stem
    for word, stem in _NIDA_STEMS.items():
        if core.endswith(word):
            return len(core) - len(word), stem
    for ending, stem in _JOIN_ENDINGS:
        if core.endswith(ending):
            return len(core) - len(ending), stem
    if _batchim_yo(core):
        return len(core) - 2, ""
    if core.endswith("다") and len(core) >= 2:                       # 한다체
        if core.endswith(("한다", "된다")):
            return len(core) - 2, "하" if core.endswith("한다") else "되"
        prev = core[-2]
        if _jong(prev) == 20 or prev in ("이", "하") or core.endswith(("아니다", "없다", "않다", "같다", "좋다", "많다", "적다", "작다")):
            return len(core) - 1, ""
    return None


def formal_ending(core: str) -> Optional[Tuple[int, str]]:
    """해요체 평서문의 (잘라낼 위치, 합니다체 끝말)."""
    for word, stem in _STEMS.items():
        if core.endswith(word) and (len(core) == len(word) or core[-len(word) - 1] == " "):
            return len(core) - len(word), _with_nida(stem)
    for ending, formal in _FORMAL:
        if core.endswith(ending):
            return len(core) - len(ending), formal
    if _batchim_yo(core):
        return len(core) - 2, "습니다"
    return None


# ---------------------------------------------------------------- 문장 훑기

class _Doc:
    def __init__(self, text: str):
        self.text = text
        self.masked = mask(text, protected_spans(text))
        self.paragraphs = paragraph_spans(self.masked)
        self.sentences = sentence_spans(self.masked)
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def by_paragraph(self) -> Iterator[List[Tuple[int, int]]]:
        i = 0
        for start, end in self.paragraphs:
            while i < len(self.sentences) and self.sentences[i][0] < start:
                i += 1
            group = []
            while i < len(self.sentences) and self.sentences[i][1] <= end:
                group.append(self.sentences[i])
                i += 1
            yield group

    def line(self, pos: int) -> str:
        """그 위치가 든 줄의 앞머리. 표, 제목, 목록인지만 보므로 앞부분이면 됩니다."""
        start = self.line_starts[bisect_right(self.line_starts, pos) - 1]
        return self.text[start:start + 80]

    def prose(self, span: Tuple[int, int], lists: bool = False) -> bool:
        seg = self.text[span[0]:span[1]]
        line = self.line(span[0])
        if _NOT_PROSE.match(line) or (not lists and _LIST_ITEM.match(line)) or _QUOTE.search(seg):
            return False
        return seg.count("(") == seg.count(")")

    def statement(self, span: Tuple[int, int]) -> Optional[str]:
        """마침표로 끝나는 문장이면 마침표를 뺀 본문."""
        seg = self.masked[span[0]:span[1]]
        return seg[:-1] if seg.endswith(".") and not seg.endswith("..") else None

    def adjacent(self, a: Tuple[int, int], b: Tuple[int, int]) -> bool:
        gap = self.text[a[1]:b[0]]
        return not gap.strip() and gap.count("\n") <= 1


def _ko_join(doc: _Doc, a, b, core: str, suffix: str, skip: int, rule: str, tier: str) -> Optional[Edit]:
    found = join_stem(core)
    if not found or suffix + " " in core:                             # '-고 -고'가 겹치면 그대로 둡니다
        return None
    cut, stem = found
    start, end = a[0] + cut, b[0] + skip
    return Edit(start, end, stem + suffix + " ", rule, tier, before=doc.text[start:end])


def _en_join(doc: _Doc, a, b, lead: str, skip: int, rule: str, tier: str) -> Optional[Edit]:
    rest = doc.text[b[0] + skip:b[1]]
    word = re.match(r"[A-Za-z']+", rest)
    if not word:
        return None
    head = word.group(0)
    if head != "I" and not head.startswith("I'"):
        if head.lower() not in _EN_SAFE:
            return None                                               # 고유명사일 수 있어 소문자로 바꾸지 않습니다
        head = head.lower()
    start, end = a[1] - 1, b[0] + skip + len(word.group(0))
    return Edit(start, end, f", {lead} {head}", rule, tier, before=doc.text[start:end])


def joins(doc: _Doc) -> List[Edit]:
    out: List[Edit] = []
    for group in doc.by_paragraph():
        taken = set()
        for i in range(1, len(group)):                                # 접속어가 관계를 말해 주는 두 문장
            a, b = group[i - 1], group[i]
            core = doc.statement(a)
            if i - 1 in taken or core is None or not (doc.prose(a) and doc.prose(b) and doc.adjacent(a, b)):
                continue
            tail = doc.masked[b[0]:b[1]]
            edit = None
            ko, en = _KO_LEAD.match(tail), _EN_LEAD.match(tail)
            if ko and len(core.split()) <= JOIN_MAX_KO and len(tail[ko.end():].split()) <= JOIN_MAX_KO:
                edit = _ko_join(doc, a, b, core, "고" if ko.group(1) == "그리고" else "지만", ko.end(),
                                "ko.flow.join-connective", "standard")
            elif en and len(core.split()) <= JOIN_MAX_EN and len(tail[en.end():].split()) <= JOIN_MAX_EN \
                    and not re.search(r"\b(?:and|but|so)\b", core, re.I):
                edit = _en_join(doc, a, b, en.group(1).lower(), en.end(), "en.flow.join-connective", "standard")
            if edit:
                out.append(edit)
                taken.update((i - 1, i))
        out.extend(_run_joins(doc, group, taken))
    return out


def _run_joins(doc: _Doc, group: Sequence[Tuple[int, int]], taken: set) -> Iterator[Edit]:
    """접속어 없이 짧은 문장이 RUN_LEN개 이상 이어지면 둘씩 묶습니다."""
    def short(i: int) -> Optional[str]:
        core = doc.statement(group[i])
        if i in taken or core is None or not doc.prose(group[i]):
            return None
        korean = bool(re.search(r"[가-힣]", core))
        return core if len(core.split()) <= (RUN_SHORT_KO if korean else RUN_SHORT_EN) else None

    i = 0
    while i < len(group):
        j = i
        while j < len(group) and short(j) is not None and (j == i or (
                doc.adjacent(group[j - 1], group[j]) and not linkers.lead_link(doc.masked[group[j][0]:group[j][1]], "ko"))):
            j += 1
        if j - i >= RUN_LEN:
            for k in range(i, j - 1, 2):
                a, b, core = group[k], group[k + 1], short(k)
                if re.search(r"[가-힣]", core):
                    edit = _ko_join(doc, a, b, core, "고", 0, "ko.flow.join-run", "strong")
                elif re.match(r"(?:It|They)\b", doc.text[b[0]:b[1]]):
                    edit = _en_join(doc, a, b, "and", 0, "en.flow.join-run", "strong")
                else:
                    edit = None
                if edit:
                    yield edit
        i = max(j, i + 1)


def registers(doc: _Doc, register: str, genre: str) -> List[Edit]:
    if register == "keep" or (register == "auto" and genre in ("everyday", "literary")):
        return []
    formal = haeyo = 0
    found = []
    for span in doc.sentences:
        core = doc.statement(span)
        if core is None or not doc.prose(span, lists=True):
            continue
        if re.search(r"(?:니다|니까)$", core):
            formal += 1
        elif core.endswith("요"):
            haeyo += 1
            change = formal_ending(core)
            if change:
                found.append((span[0] + change[0], span[0] + len(core), change[1]))
    if register == "auto" and not (formal >= 2 and formal >= 2 * haeyo):
        return []
    return [Edit(s, e, repl, "ko.register.formal", "standard", before=doc.text[s:e]) for s, e, repl in found]


def edits(text: str, *, tier: str, genre: str, register: str) -> List[Edit]:
    """문장 잇기와 말투 맞춤 교정안. 문학 글의 병치는 문체이므로 잇지 않습니다."""
    if register not in REGISTERS:
        raise ValueError(f"register는 {', '.join(REGISTERS)} 중 하나여야 한다: {register}")
    doc = _Doc(text)
    out: List[Edit] = []
    if tier != "safe" and genre != "literary":
        out = [e for e in joins(doc) if tier == "strong" or e.tier == "standard"]
    if tier != "safe" or register == "formal":
        out += registers(doc, register, genre)
    return out
