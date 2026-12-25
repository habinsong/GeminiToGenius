# 설치와 첫 사용

macOS, Linux 또는 Windows에 Python 3.10 이상과 Git만 있으면 되며 외부 Python 패키지는 필요 없습니다.

```bash
git clone https://github.com/habinsong/GeminiToGenius.git
bash GeminiToGenius/scripts/install.sh
```

## Windows

PowerShell이나 명령 프롬프트에서 실행합니다. 이 문서의 다른 명령도 `bash scripts/install.sh`나 `python3 scripts/install.py` 자리에 `py -3 scripts\install.py`를 넣으면 됩니다.

```powershell
git clone https://github.com/habinsong/GeminiToGenius.git
py -3 GeminiToGenius\scripts\install.py
```

훅은 설치할 때 쓴 Python의 실행 파일을 직접 부릅니다. 그 Python을 지우거나 다른 버전으로 바꾸면 훅이 실행되지 않으므로, 새 Python으로 설치기를 한 번 더 실행해 주십시오. `doctor`가 이 상태를 찾아 알려 줍니다.

## 호스트 감지

설치기는 홈 디렉터리의 호스트 설정 파일로 호스트를 감지해 각각에 플러그인을 설치합니다. 감지된 호스트가 없으면 Antigravity 전역 경로가 기본 대상이며, 호스트별 설치 상태는 실행 결과의 `hosts` 항목에서 확인할 수 있습니다.

설치 후에는 해당 호스트를 재시작해 주십시오. 모델과 추론 수준은 호스트 설정을 그대로 따릅니다.

## 특정 프로젝트에만 설치할 때

```bash
bash scripts/install.sh --workspace /absolute/path/to/project
```

Antigravity App은 신뢰하지 않은 폴더를 제한 모드로 열며, 이때 저장소 안에 설치한 플러그인의 훅과 에이전트는 실행되지 않고 규칙과 스킬만 남습니다. 작업 공간에 설치했다면 App에서 폴더를 신뢰해 주셔야 GTG 검사가 동작합니다([공식 문서](https://antigravity.google/docs/workspace-trust)). 전역 설치는 이 제한을 받는지 이 저장소에서 확인하지 않았습니다. 공식 문서는 플러그인 관리자로 설치했거나 전역 `plugins.json`에 적힌 플러그인은 제한하지 않는다고 적고 있습니다.

## 대상 호스트를 직접 지정할 때

```bash
bash scripts/install.sh --platform antigravity-cli
```

지원 대상은 `antigravity`, `antigravity-cli`, `gemini-cli`입니다. 호스트별 세부 사항은 [지원 호스트](hosts.md) 문서를 참고해 주십시오.

## 설치기 동작 원리

패키지를 임시 디렉터리에서 검증한 뒤 대상 경로로 복사하고, 기존 GTG 설치본이 있으면 백업 경로로 이동해 보존합니다. 이전 v2 설치기가 만든 심볼릭 링크만 정리하고, 기존 전역 규칙과 타사 플러그인은 정리 대상이 아닙니다.

현재 체크아웃된 소스 코드를 그대로 설치하며, 임의로 `git pull`을 수행하지는 않습니다.

설치 도중 프로세스가 중단되더라도 다음 실행 시 잔여 임시 파일을 정리합니다. 설치 상태는 다음 명령으로 확인하실 수 있습니다.

```bash
python3 scripts/install.py doctor
```

## 첫 사용

설치 후에는 일반 자연어로 작업을 요청하시면 됩니다. 별도의 슬래시 명령어나 명세 파일 작성은 필요 없습니다. 버그 수정, 기능 구현, 문서 작성 등 작업 의도를 전달하시면 모델과 훅이 검증 흐름을 수행합니다.

세부 흐름은 [동작 방식](how-it-works.md) 문서에서 확인하실 수 있습니다.

## 제거

```bash
python3 scripts/install.py uninstall
```

백업 경로에 보존된 이전 설치본은 `restore` 명령으로 복원하실 수 있습니다.
