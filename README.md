<div align="center">

<h1>GeminiToGenius</h1>

<p>Gemini를 조금 더 똑똑하게(덜 멍청하게) 만드는 하네스 플러그인입니다.</p>

<p>한국어 · <a href="docs/README.en.md">English</a></p>

<p><a href="https://github.com/habinsong/GeminiToGenius/releases">릴리즈</a> · <a href="docs/product/getting-started.md">설치 안내</a> · <a href="docs/verification/README.md">검증 기록과 한계</a> · <a href="CHANGELOG.md">변경 기록</a></p>

<p>GTG 3.3.5는 macOS, Linux, Windows에서 Antigravity 데스크톱과 IDE, Antigravity CLI, Gemini CLI를 지원합니다.</p>

</div>

## 기능

- 작업 시작 전에 완료 조건과 검증 명령을 작업 명세로 고정하여, 도중에 임의로 검사를 생략하거나 완화하지 못하게 막습니다.
- `verify`는 등록된 검증 명령을 실제로 실행하고 종료 코드, 실행 시간, 파일 지문을 기록합니다.
- `certify`는 완료 주장과 실행 근거를 단일 증명서 파일로 합치고, `replay`는 외부 데이터베이스 없이 작업 공간만으로 검증을 다시 실행합니다.
- `structure`는 빈 함수, 신규 TODO, 대형 파일 누적, 메서드가 20개를 넘는 클래스를 차단하고, 호출하는 곳이 없는 정의는 검토 항목으로 알립니다.
- 윤문은 `ai-smell-polish` 스킬(AI 냄새 측정기)이 맡습니다. 규칙 502개와 분석기 23가지로 한국어와 영문의 상투구, 번역투, 부정 대구, 3항 나열을 측정해 0~100점으로 환산하고, 뜻이 바뀌지 않는 항목만 고치며, 원문과 대조해 수치와 인용 누락을 확인합니다.
- `lesson`은 작업 도중 나타난 실패와 오류를 근거와 함께 저장소별 교훈으로 기록해, 다음 세션에서 같은 실수를 되풀이하지 않도록 전달합니다.
- 컨텍스트를 아끼도록 훅은 같은 안내를 대화에 한 번만 넣고 바뀐 부분만 다시 넣습니다. 모델이 직접 돌린 빌드·시험 출력이 크면(통과 4,000자, 실패 10,000자 초과) 대화에 들어가기 전에 요약하고 원문은 대화의 artifact 폴더에 남깁니다(Antigravity, 출력 요약은 App 2.38.0·CLI 1.5.22 이상).
- 코드를 고치고 실행하지 않은 채 다음 단계로 넘어가거나 시험에 `skip` 표시를 넣거나 단언을 지우면 짧게 알립니다(Antigravity, 턴마다 최대 두 번).
- 시험을 0개 실행하고 끝난 검사(전부 `skip`된 경우 포함)는 통과로 치지 않습니다. 미완료 작업의 자동 재개는 이번 턴에 작업을 건드렸을 때만 하고, 되돌린 뒤에도 달라진 것이 없으면 멈춥니다.
- Antigravity 플러그인에는 파일을 고치지 않는 검토 하위 에이전트 `gtg-reviewer`가 들어 있어, 여러 파일이나 되돌리기 어려운 곳을 바꾼 작업을 새 문맥에서 한 번 반박합니다.

## 설치

macOS, Linux 또는 Windows 환경, Python 3.10 이상, Git이 필요하며, 외부 Python 패키지는 없어도 됩니다.

```bash
git clone https://github.com/habinsong/GeminiToGenius.git
cd GeminiToGenius
bash scripts/install.sh
```

Windows에서는 PowerShell이나 명령 프롬프트에서 다음처럼 설치합니다.

```powershell
git clone https://github.com/habinsong/GeminiToGenius.git
cd GeminiToGenius
py -3 scripts\install.py
```

설치 상태 확인과 제거는 아래 명령으로 수행합니다. Windows에서는 `python3` 대신 `py -3`을 씁니다.

```bash
python3 scripts/install.py doctor
python3 scripts/install.py uninstall
```

## 쓰는 법

설치 후에는 평소처럼 자연어로 요청하시면 됩니다. 슬래시 명령이나 별도의 명세 파일을 작성하실 필요가 없습니다.

코드 동작이나 타입을 변경하는 작업은 파일 하나만 수정하더라도 실제 빌드와 필수 시험을 작업 명세에 연결하도록 안내합니다.

### 윤문 엔진 직접 실행

저장소 내 문서를 측정하거나 원문과 대조할 때 직접 실행하실 수 있습니다. 엔진은 `profile/skills/ai-smell-polish/scripts/ai-smell`이고 Python 표준 라이브러리만 사용합니다.

```bash
S=profile/skills/ai-smell-polish/scripts/ai-smell

# 점수와 검출 항목
python3 "$S" analyze docs/product/getting-started.md

# 학술 글 갈래 측정과 교정문 출력
python3 "$S" analyze --genre academic paper.md
python3 "$S" polish paper.md > paper.polished.md

# 윤문 전후 사실 대조 (수치, 인용 누락 검사)
python3 "$S" verify draft.md polished.md

# 표준 입력 측정
python3 "$S" analyze - <<'EOF'
검사할 본문을 여기에 입력합니다.
EOF
```

## 대상 모델과 주의사항

GTG는 모델 이름으로 분기하지 않고, 호스트에서 고른 모델과 사고 수준을 바꾸지 않습니다. Antigravity의 개인 유료 요금제(Pro·Ultra)에서는 Gemini Neon, Carbon, Helium, Hydrogen과 Claude Sonnet 5.5, Claude Opus 5.5를 고를 수 있고, Gemini Argon과 3.x 모델은 Enterprise에서만 제공됩니다. 사고 수준 기본값은 Neon과 Helium이 High이며, 두 모델과 Hydrogen에는 Extra(`xhigh`) 단계가 더 있습니다([공식 모델 문서](https://antigravity.google/docs/models), 2026-12-23 확인).

### Gemini 3.8 Flash · Gemini 4 Hydrogen 사용 금지 (비권장)
**Gemini 3.8 Flash와 Gemini 4 Hydrogen 모델은 추론 강도(low, medium, high)와 무관하게 실사용을 권장하지 않으며, 특히 윤문 작업에는 절대 사용하지 마십시오.**

실측 결과, 다음과 같은 치명적 결함이 반복 확인되었습니다:
1. 시스템 지시와 제약 조건이 명시되어 있어도 전역 규칙을 무시하고 학습된 페르소나 가중치에 따라 제멋대로 행동합니다.
2. '인간다운 글'을 흉내 낸답시고 원문에 전혀 없는 사물, 타사 도구 경험담, 개인적 고통과 사연을 지어내서 끼워 넣는 날조(Fabrication)를 합니다.
3. 객관적 사실 서술을 왜곡하여 저급한 구어체 불평이나 인위적인 감정 표현을 주입합니다.

따라서 신뢰할 수 있는 코드 작업이나 윤문이 필요할 때는 Gemini 3.8 Flash와 Gemini 4 Hydrogen을 쓰지 마시고, Gemini Neon, Carbon이나 Claude 5.5 모델(Enterprise는 Gemini Argon)을 사용하십시오. 2026-12-18에 나온 Gemini Helium은 이 저장소에서 측정 전입니다.

## 문서

- [설치와 첫 사용](docs/product/getting-started.md)
- [동작 방식](docs/product/how-it-works.md)
- [CLI 명령 목록](docs/reference/cli.md)
- [완료 증명서 규격](docs/reference/certificate.md)
- [검증 기록과 한계](docs/verification/README.md)
- [전체 문서 색인](docs/README.md)

## 라이선스

MIT 라이선스를 따릅니다. 자세한 내용은 [LICENSE](LICENSE)를 참고해 주십시오. Google, Antigravity, Gemini와 공식 제휴나 후원 관계가 아닙니다.
