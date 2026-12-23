"""한국어 규칙 전용 교정 함수(repl).

'더하다', '재다', '짝', '쌍', '신호', '전파', '자동', '지수', '밀도', '박다' 등
한국어 번역투 및 과다 수식 교정 로직을 전담한다.
"""
from __future__ import annotations

import re
from typing import Optional

from .model import Ctx

# 앞의 '~에'와 함께 써도 문장이 서는 동사만 씁니다. '높이다'·'살리다'로 바꾸면 "서사에 가치를 높인다"처럼 비문이 됩니다.
_BOTAE = {"더하다": "보태다", "더한다": "보탠다", "더하고": "보태고", "더하며": "보태며", "더했다": "보탰다",
          "더해": "보태", "더하여": "보태어"}
_BULEO = {"더하다": "불어넣다", "더한다": "불어넣는다", "더하고": "불어넣고", "더하며": "불어넣으며",
          "더했다": "불어넣었다", "더해": "불어넣어", "더하여": "불어넣어"}


def deohada(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'가치를 더한다' -> '가치를 보탠다'. '깊이'와 표에 없는 활용형은 문장을 다시 짜야 하므로 고치지 않습니다."""
    noun = m.group("noun")
    if noun == "깊이":
        return None
    verb = (_BULEO if noun in ("생기", "활력", "온기") else _BOTAE).get(m.group("v"))
    return None if verb is None else f"{noun}{m.group('part')} {verb}"


# '재다'의 활용형. 측정 말고 다른 뜻인 '재우다(고기를 재다)', '장전하다', '으스대다', 재(灰)·재고·재기는 건드리지 않습니다.
_JAE_HOMONYM = re.compile(r"(?<![가-힣])(?:양념|간장|소금|설탕|고기|갈비|불고기|김치|생선|꿀|술|총알|탄환|실탄|화약|"
                          r"너무|자꾸|그만|되게|엄청|이리저리|요리조리|잘난\s*척)[가-힣\s]{0,8}$")
_JAE_ADV = r"(?:(?:직접|먼저|다시|실제로|정확히|한\s?번)\s*)?"
_JAE_WHETHER = r"(?:(?:[는인은을할될른큰]지|[했됐였었았있없]는지)(?:를|도)?|여부를?)"
_JAE_LEAD = re.compile(rf"(?:[을를]|{_JAE_WHETHER}|(?<![가-힣])(?:시간|성능|길이|크기|지연|속도|정확도|오류율|비율|점수|격차|효과|"
                       rf"품질|용량|거리|온도|무게|수치|값)(?:은|는|이|가|도|만)?)\s*{_JAE_ADV}$")
_JAE_CONFIRM = re.compile(rf"{_JAE_WHETHER}\s*{_JAE_ADV}$")
_JAE_VERIFY = re.compile(r"(?:가설|정확성|타당성|신뢰성|유효성|정합성|무결성|동작)(?:을|를)\s[^,]{0,20}$")
_JAE_AMBIGUOUS = frozenset("재다 재고 재는 재는지 재기 재지 재요 재야 재도 재서 재면 재며 잰".split())


def _jae_before(m: "re.Match[str]", ctx: Ctx) -> str:
    """같은 문장에서 '재다' 앞에 온 40자. 무엇을 재는지 여기서 가립니다."""
    head = ctx.masked[max(0, m.start() - 40):m.start()]
    return re.split(r"[.!?\n]", head)[-1]


def not_mentioned(m: "re.Match[str]", ctx: Ctx) -> bool:
    """따옴표 안에 든 말은 낱말 자체를 말하는 자리라 고치지 않습니다."""
    # 따옴표로 든 말은 짧으므로 같은 줄의 앞 200자만 봅니다. 긴 한 줄에서도 시간이 늘지 않습니다.
    head = ctx.masked[max(0, m.start() - 200):m.start()].rsplit("\n", 1)[-1]
    return not (head.count("'") % 2 or head.count('"') % 2 or head.count("‘") > head.count("’")
                or head.count("“") > head.count("”"))


def jae_guard(m: "re.Match[str]", ctx: Ctx) -> bool:
    before, found = _jae_before(m, ctx), m.group(0)
    if not not_mentioned(m, ctx) or _JAE_HOMONYM.search(before):
        return False
    if found == "재지" and not re.match(r"\s*(?:않|못)", ctx.masked[m.end():m.end() + 4]):
        return False                                   # '너무 재지 마'는 으스대지 말라는 뜻입니다
    if found in _JAE_AMBIGUOUS or (found.startswith("재보") and " " not in found):
        return bool(_JAE_LEAD.search(before))          # '재보고', '재고 관리'처럼 다른 낱말일 수 있습니다
    return True


def jaeda(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'오류율을 쟀다' -> '오류율을 측정했다'. '…인지 잰다'는 '확인', 가설·정확성은 '검증'으로 씁니다."""
    before, v = _jae_before(m, ctx), m.group(0)
    verb = "확인" if _JAE_CONFIRM.search(before) else "검증" if _JAE_VERIFY.search(before) else "측정"
    head = {"쟀": "했", "잽": "합", "잰": "한", "잴": "할"}.get(v[0])
    if head:
        return verb + head + v[1:]
    if v.startswith("재어"):
        return verb + "해" + v[2:]
    rest = v[1:]
    plain = rest[:1] in ("", " ", "서", "야", "도", "요", "보", "본", "봅", "봤", "봐", "볼")
    return verb + ("해" if plain else "하") + rest


_JJAK_MAP = {
    "짝지어": "맞추어", "짝 지어": "맞추어", "짝지어서": "맞추어서", "짝 지어서": "맞추어서",
    "짝지은": "대응하는", "짝 지은": "대응하는", "짝짓는다": "대응시킨다", "짝 짓는다": "대응시킨다",
    "짝짓기": "대응하기", "짝 짓기": "대응하기", "짝을 이루어": "함께", "짝을 이뤄": "함께",
    "짝이 이루어": "함께", "짝이 이뤄": "함께", "짝 이루어": "함께", "짝 이뤄": "함께",
    "짝을 이루는": "대응하는", "짝을 이룬": "대응하는", "짝이 이루는": "대응하는", "짝이 이룬": "대응하는",
    "짝 이루는": "대응하는", "짝 이룬": "대응하는", "짝 모델": "연계 모델", "짝모델": "연계 모델",
    "짝 문서": "대응 문서", "짝문서": "대응 문서", "짝이 되는": "대응하는",
}


def jjak(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'짝지어' -> '맞추어', '짝을 이루어' -> '함께'."""
    raw = m.group(0)
    norm = re.sub(r"\s+", " ", raw.strip())
    return _JJAK_MAP.get(norm)


_SSANG_MAP = {
    "쌍을 이루어": "함께", "쌍을 이뤄": "함께", "쌍이 이루어": "함께", "쌍이 이뤄": "함께",
    "쌍 이루어": "함께", "쌍 이뤄": "함께", "쌍을 이루는": "대응하는", "쌍을 이룬": "대응하는",
    "쌍이 이루는": "대응하는", "쌍이 이룬": "대응하는", "쌍 이루는": "대응하는", "쌍 이룬": "대응하는",
    "쌍으로": "둘씩",
}


def ssang(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'쌍을 이루어' -> '함께', '쌍으로' -> '둘씩'."""
    raw = m.group(0)
    norm = re.sub(r"\s+", " ", raw.strip())
    return _SSANG_MAP.get(norm)


_SINHO_PRED_MAP = {
    "신호로 작용한다": "단서가 된다", "신호로 작용했다": "단서가 되었다", "신호로 작용하며": "단서가 되며",
    "신호로 작용하고": "단서가 되고", "신호로 작용해": "단서가 되어", "신호로 작용": "단서로 작용",
    "신호가 작용한다": "단서가 된다", "신호가 된다": "단서가 된다", "신호가 되며": "단서가 되며",
    "신호를 감지한다": "징후를 감지한다", "신호를 감지했다": "징후를 감지했다", "신호를 감지하고": "징후를 감지하고",
    "신호를 감지하며": "징후를 감지하며", "신호를 감지": "징후를 감지", "신호를 포착한다": "단서를 포착한다",
    "신호를 포착했다": "단서를 포착했다", "신호를 포착하고": "단서를 포착하고", "신호를 포착하며": "단서를 포착하며",
    "신호를 포착": "단서를 포착",
}

_SINHO_NOUN_MAP = {
    "신호 밀도": "출현 빈도", "신호밀도": "출현 빈도", "문체 신호": "문체 특징", "문체신호": "문체 특징",
    "AI 신호": "AI 특징", "인공지능 신호": "인공지능 특징", "위험 신호": "위험 징후",
    "경고 신호": "경고 표시", "이상 신호": "이상 징후", "품질 신호": "품질 지표",
}


def sinho(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'문체 신호' -> '문체 특징', '신호로 작용한다' -> '단서가 된다'."""
    gd = m.groupdict()
    if gd.get("target"):
        target = re.sub(r"\s+", " ", gd["target"].strip())
        rep = _SINHO_NOUN_MAP.get(target, target)
        part = gd.get("part")
        if not part:
            return rep
        has_batchim = (ord(rep[-1]) - 0xAC00) % 28 > 0
        if part in ("을", "를"):
            p = "을" if has_batchim else "를"
        elif part in ("이", "가"):
            p = "이" if has_batchim else "가"
        elif part in ("은", "는"):
            p = "은" if has_batchim else "는"
        else:
            p = part
        return rep + p
    raw = m.group("w")
    norm = re.sub(r"\s+", " ", raw.strip())
    return _SINHO_PRED_MAP.get(norm)


_JEONPA_END = {
    "한다": "전달한다", "했다": "전달했다", "하며": "전달하며", "하고": "전달하고", "하여": "전달하여",
    "되는": "퍼지는", "된다": "퍼진다", "되었다": "퍼졌다", "되었으며": "퍼졌으며", "되었고": "퍼졌고",
    "되면서": "퍼지면서", "할": "전달할", "자": "전달하자", "는": "전달하는",
}


def jeonpa(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'지식을 전파한다' -> '지식을 전달한다', '문화가 전파되었다' -> '문화가 퍼졌다'."""
    lead = m.group("lead") or ""
    end = m.group("end")
    rep = _JEONPA_END.get(end)
    return None if rep is None else lead + rep


def jadong(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'자동으로 생성된다' -> '알아서 생성된다'."""
    v = m.group("v")
    return "알아서 " + v


_JISU_MAP = {
    "행복": "행복도", "신뢰": "신뢰도", "성장": "성장 지표", "품질": "품질 지표", "만족도": "만족도",
    "안정성": "안정성 지표", "위험도": "위험도", "호감도": "호감도", "신뢰도": "신뢰도", "성공": "성공 지표",
    "몰입": "몰입도", "친밀도": "친밀도",
}


def jisu(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'행복 지수' -> '행복도', '신뢰 지수' -> '신뢰도'."""
    stem = m.group("stem")
    return _JISU_MAP.get(stem, stem + " 지표")


_MILDO_MAP = {
    "밀도 있는": "짜임새 있는", "밀도있는": "짜임새 있는", "밀도 높은": "짜임새 있는", "밀도높은": "짜임새 있는",
    "밀도 있게": "짜임새 있게", "밀도있게": "짜임새 있게", "밀도 높게": "짜임새 있게", "밀도높게": "짜임새 있게",
    "정보 밀도": "정보량", "정보밀도": "정보량", "문장 밀도": "문장의 짜임새", "문장밀도": "문장의 짜임새",
    "감정 밀도": "감정의 깊이", "감정밀도": "감정의 깊이", "내용 밀도": "내용의 충실도", "내용밀도": "내용의 충실도",
    "서사 밀도": "서사의 긴장감", "서사밀도": "서사의 긴장감",
}


def mildo(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'밀도 있는' -> '짜임새 있는', '정보 밀도' -> '정보량'."""
    gd = m.groupdict()
    if gd.get("adj"):
        adj = re.sub(r"\s+", " ", gd["adj"].strip())
        return _MILDO_MAP.get(adj, "짜임새 있는")
    if gd.get("noun"):
        n = gd["noun"]
        rep = _MILDO_MAP.get(f"{n} 밀도", f"{n} 완성도")
        part = gd.get("part")
        if not part:
            return rep
        has_batchim = (ord(rep[-1]) - 0xAC00) % 28 > 0
        if part in ("을", "를"):
            p = "을" if has_batchim else "를"
        elif part in ("이", "가"):
            p = "이" if has_batchim else "가"
        elif part in ("은", "는"):
            p = "은" if has_batchim else "는"
        else:
            p = part
        return rep + p
    return None


_BAKDA_MAP = {
    "박아 넣는다": "직접 넣는다", "박아넣는다": "직접 넣는다", "박아 넣고": "직접 넣고", "박아넣고": "직접 넣고",
    "박아 넣었다": "직접 넣었다", "박아넣었다": "직접 넣었다", "박아 넣은": "직접 넣은", "박아넣은": "직접 넣은",
    "박아 둔다": "적어 둔다", "박아둔다": "적어 둔다", "박아 두고": "적어 두고", "박아두고": "적어 두고",
    "박아 두었다": "적어 두었다", "박아두었다": "적어 두었다", "박아 놓는다": "적어 놓는다", "박아놓는다": "적어 놓는다",
    "박아 놓은": "적어 놓은", "박아놓은": "적어 놓은", "박아 놓았다": "적어 놓았다", "박아놓았다": "적어 놓았다",
    "박아 놨다": "적어 두었다", "박아놨다": "적어 두었다", "박는다": "직접 넣는다", "박았다": "직접 넣었다",
    "박고": "직접 넣고", "박아서": "직접 넣어서",
}


def bakda(m: "re.Match[str]", ctx: Ctx) -> Optional[str]:
    """'값을 박아 넣는다' -> '값을 직접 넣는다', '박아 둔다' -> '적어 둔다'."""
    raw = m.group("w")
    norm = re.sub(r"\s+", " ", raw.strip())
    return _BAKDA_MAP.get(norm)
