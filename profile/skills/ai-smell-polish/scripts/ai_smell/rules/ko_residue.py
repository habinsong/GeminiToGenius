"""한국어: 챗봇 잔재와 아첨, 빈 자리표시자. 글의 내용보다 대화의 껍데기를 잡는다."""
from __future__ import annotations

import re

from .. import fixers as fx
from .build import R

T = r"[^.!?\n]*[.!?]"

# 글 맨 끝에 덧붙이는 면책 문장. 대상을 적지 않은 상투적인 꼴만 지웁니다.
_CHECK = r"(?:비교|확인|검증|시험|테스트|측정|실행|점검|검토)"
_NOT_DONE = r"(?:않았|못했|못\s?했)(?:습니다|어요|다)"
_ASIDE = (r"(?:(?:다만|단|참고로|또한|아울러|물론|그리고|하지만)[, ]\s*)?"
          r"(?:(?:이|위|해당|본)\s*(?:내용|부분|답변|글|정보|결과|사항)(?:은|는|을|를)?\s*)?"
          r"(?:(?:직접|따로|별도로|실제로|아직|제가)\s*){0,3}")
_DISCLAIMER = _ASIDE + r"(?:" + "|".join((
    _CHECK + r"(?:을|은|는)?\s?(?:(?:해\s?보|하)(?:지(?:는|도)?|진))\s?" + _NOT_DONE,
    r"(?:해|돌려|써)\s?보(?:지(?:는|도)?|진)\s?" + _NOT_DONE,
    r"확인된\s?(?:사실|내용|정보|것)(?:은|는|이)?\s?(?:아닙니다|아니다|아니에요|아님)",
    r"(?:정확하지\s?않을|사실과\s?다를|틀릴|달라질)\s?수(?:도|는)?\s?있(?:습니다|어요|다|으니[^.\n]{0,30}(?:바랍니다|주세요))",
    r"참고(?:용|로)(?:으로)?만?\s?(?:활용|사용|봐|보아|보|참고)[^.\n]{0,15}(?:바랍니다|주세요)",
    r"(?:정확성|정확도|결과)(?:을|를|은|는)?\s?보장(?:할\s?수(?:는)?\s?없|되지\s?않|하지\s?않)(?:습니다|다)",
    r"(?:추가(?:적인|로)?\s?)?(?:확인|검증)(?:이|을)?\s?(?:필요합니다|필요할\s?수\s?있습니다|(?:해\s?)?(?:보시기|주시기)\s?바랍니다|권장합니다)",
    r"단정(?:할|하기)(?:\s?수(?:는)?\s?없습니다|는?\s?어렵습니다)",
)) + r")"
_CLOSING = (r"(?:(?<=[.!?])[ \t\n]+|(?<=\n)[ \t]*|\A[ \t]*)"
            r"(?:" + _DISCLAIMER + r"[.!]?[ \t\n]*){1,4}\Z")


def _not_an_answer(m, ctx) -> bool:
    """물음에 답한 말과, 그 문장뿐인 글은 지우지 않습니다."""
    before = ctx.masked[max(0, m.start() - 8):m.start()].rstrip()
    return m.start() > 0 and not before.endswith(("아니요.", "아뇨.", "네.", "예."))


def _specific_caveat(m, ctx) -> bool:
    return not re.search(_CLOSING, m.group(0), re.M) and _not_an_answer(m, ctx)

RULES = [
    R("ko.residue.closing-disclaimer", "ko", "residue", "A", _CLOSING,
      "끝에 덧붙인 면책 문장('비교해 보지는 않았습니다', '확인된 사실은 아닙니다').", tier="standard", repl="",
      guard=_not_an_answer, sugg="지운다. 앞 문장은 확정형 그대로 둔다."),
    R("ko.signpost.closing-caveat", "ko", "signpost", "B",
      r"(?<![가-힣])(?:[^.!?\n]{0,60}?)" + _CHECK + r"[^.!?\n]{0,30}(?:않았|못했)(?:습니다|어요|다)\.?[ \t\n]*\Z",
      "글이 '확인하지 않았다'는 말로 끝난다.", w=0.4, guard=_specific_caveat,
      sugg="'시험 전입니다'처럼 상태로 쓰고, 글은 결과나 다음 행동으로 끝낸다."),
    R("ko.residue.opener", "ko", "residue", "A",
      r"^[ \t]*(?:물론(?:입니다|이죠|이지요|이에요)[!.]|(?:알겠습니다|그럼요|당연하죠|좋습니다)!)[ \t]+(?=\S)",
      "챗봇식 수락 서두.", tier="standard", repl="", sugg="서두를 지우고 내용으로 시작한다."),
    R("ko.residue.hope-helps", "ko", "residue", "A",
      r"도움이\s*(?:되|됐)(?:셨|었)?(?:기를|길|으면|면)\s*(?:바랍니다|바라요|바랄게요|좋겠습니다|좋겠어요)" + T,
      "챗봇식 맺음 인사.", tier="standard", repl="", scope="sentence", guard=fx.in_tail,
      sugg="맺음 인사를 지운다."),
    R("ko.residue.ask-more", "ko", "residue", "A",
      r"(?:(?:추가(?:로)?|더|다른)\s*)?(?:궁금하신|궁금한|필요하신|필요한|수정이\s*필요한|알고\s*싶은)\s*"
      r"(?:점|부분|사항|내용|것)(?:이|은)?\s*(?:있으시면|있으면|있다면|있으신\s*경우|있으실\s*경우)" + T,
      "더 도울 일을 묻는 맺음.", tier="standard", repl="", scope="sentence", guard=fx.in_tail),
    R("ko.residue.anytime", "ko", "residue", "A",
      r"언제든(?:지)?\s*(?:편하게\s*)?(?:말씀해|물어봐|문의해|연락해|질문해|알려|연락|문의|말씀)\s*(?:주세요|주십시오|주시기\s*바랍니다|줘요)"
      + T, "'언제든 말씀하세요' 맺음.", tier="standard", repl="", scope="sentence", guard=fx.in_tail),
    R("ko.residue.lead-in", "ko", "residue", "B",
      r"(?:아래|다음)(?:와|과)\s*같이\s*(?:정리|작성|수정|요약|안내|설명|개선)(?:해\s*)?"
      r"(?:드리겠습니다|드립니다|드릴게요|했습니다|하였습니다|해\s*보겠습니다)[^.!?\n:]*[:.]",
      "결과물 앞의 안내 문장.", tier="standard", repl="", scope="sentence"),
    R("ko.residue.revised-label", "ko", "residue", "A",
      r"^[ \t]*(?:수정|윤문|교정|개선|정리)(?:된|한)\s*(?:버전|문장|글|내용|본)[^\n]{0,30}[:：][ \t]*\n+",
      "결과물 앞의 이름표 줄.", tier="standard", repl=""),
    R("ko.residue.as-ai", "ko", "residue", "A",
      r"(?:AI로서|인공지능으로서|AI\s*언어\s*모델로서|언어\s*모델로서|저는\s*(?:AI|인공지능)(?:이기\s*때문에|라서|입니다)|"
      r"인공지능\s*언어\s*모델)" + T, "모델 자기소개.", sugg="지우고, 그 문장이 막고 있던 주장이 아직 유효한지 본다."),
    R("ko.residue.confusion", "ko", "residue", "A",
      r"(?:혼란|불편)을\s*드려\s*(?:죄송합니다|죄송해요|사과드립니다)" + T,
      "판에 박힌 사과.", tier="standard", repl="", scope="sentence"),
    R("ko.sycophancy.praise", "ko", "sycophancy", "A",
      r"(?:정말\s*|아주\s*)?(?:좋은|훌륭한|흥미로운|멋진|날카로운|중요한)\s*(?:질문|지적|생각|관점|접근)"
      r"(?:이에요|입니다|이네요|이군요|이십니다|이시네요)[!.]?",
      "질문을 칭찬하며 시작한다.", tier="standard", repl="", scope="sentence", sugg="지우고 바로 답한다."),
    R("ko.sycophancy.right", "ko", "sycophancy", "B",
      r"(?:정확(?:합니다|해요)|맞는\s*말씀(?:입니다|이에요)|정확히\s*맞습니다)!",
      "확인하기 전에 먼저 동의한다."),
    R("ko.sycophancy.apology-thanks", "ko", "sycophancy", "B",
      r"(?:(?:정말|진심으로|너무)\s*)?(?:죄송합니다|죄송해요|미안합니다|미안해요|감사합니다|감사해요|고맙습니다|고마워요)",
      "사과와 감사가 한 글에 여러 번 겹친다.", w=0.3, min_count=3, sugg="사과와 감사는 한 번, 짧게."),
    R("ko.placeholder.bracket", "ko", "placeholder", "A",
      r"\[(?:이름|회사명|담당자|날짜|제목|링크|URL|연락처|주소|전화번호|이메일|내용|여기에)[^\]\n]{0,20}\]",
      "채우지 않은 자리표시자.", sugg="채우거나 줄을 지운다."),
]
