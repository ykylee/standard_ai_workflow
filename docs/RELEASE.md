# Release Procedure (v0.5.7+)

- 문서 목적: Standard AI Workflow 릴리스 절차 (버전 박기 → 빌드 → 스모크 → GitHub Release attach) 를 한 자리에 정리한다.
- 범위: 채널 정책, 사전 점검, 빌드, 로컬 smoke, GitHub Release 생성, 트러블슈팅, 회귀 표
- 대상 독자: 저장소 maintainer (`ykylee`), 릴리스 매니저
- 상태: beta (v3.16.4 기준 pre-release 발행 준비 · HomeLab pilot 운영 중; 절차 자체는 v0.5.7+ 부터 정식 도입된 정책 유지)
- 현재 package version: 3.16.4 (`workflow-source/pyproject.toml`)
- 최종 수정일: 2026-12-21
- 관련 문서: [README.md](https://github.com/ykylee/standard_ai_workflow/blob/main/README.md), [./PROJECT_PROFILE.md](./PROJECT_PROFILE.md), [./INSTALLATION_AND_USAGE.md](./INSTALLATION_AND_USAGE.md), [Workflow Kit Roadmap](https://github.com/ykylee/standard_ai_workflow/blob/main/workflow-source/core/workflow_kit_roadmap.md), [workflow-source/releases/](https://github.com/ykylee/standard_ai_workflow/tree/main/workflow-source/releases/)

> **최종 갱신**: 2026-07-18 (회귀 표를 v0.15.15 까지 확장하고 `release_pipeline.py` 자동화 경로 반영)
> **변경 이력**: PyPI/TestPyPI 업로드 정책 폐기 → **GitHub Releases 만** 사용 (v0.5.7 부터).
> 2026-08-14 소유자 최종 결정으로 **PyPI 발행 안 함이 확정**됐다 (§1 각주 0 — 재검토 트리거 포함).
> **이유**: 토큰 회전 부담, 외부 공개 단계 미도달, downstream 은 `pip install <wheel>` 로 로컬 검증.

---

## 1. 채널 정책

> **이 절이 릴리스 채널 정책의 정본이다** (v1.2.1, TASK-2026-08-13-main-007).
> 이전에는 `release_pipeline.py` 주석이 정책 근거로 *agent memory* 를 인용했는데,
> 그건 저장소 밖 파일이라 소비자도 새 기여자도 열어볼 수 없었다. 정책을 바꾸든
> 유지하든 **바꿀 자리는 이 표 하나**이고, 코드 주석은 여기를 가리킨다.

| 채널 | 상태 | 비고 |
|---|---|---|
| GitHub Releases (wheel + sdist, 1.x 줄은 + native plugin ZIP, 3.x 줄은 + Go 허브 바이너리) | ✅ **유일한 공식 채널** | 1.x 는 Codex·Claude Code 플러그인, 3.x 는 Go 6종 바이너리와 `SHA256SUMS` 를 함께 attach (§1.1) |
| TestPyPI | ❌ 사용 안 함 | 2026-08-14 각주 1 **만료** — 리허설의 목적이던 PyPI 판단이 끝났다 |
| PyPI | ❌ 사용 안 함 — **결정 완료, 재론하지 않는다** | 2026-08-14 소유자 최종 결정. 아래 **각주 0** 이 근거와 재검토 트리거를 고정한다 |
| Docker / brew / system pkg | ❌ 해당 없음 | 별도 이미지·시스템 패키지 채널은 제공하지 않는다 |

### 1.1 릴리스 줄 — 3.x · 2.x(`main`) 와 1.x(`release/1.x`) (2026-11-23)

| 줄 | 브랜치 | asset | GitHub 'latest' | 판 번호 |
|---|---|---|---|---|
| **3.x Go 런타임** | `main` | wheel + sdist + Linux/macOS/Windows × amd64/arm64 `workflow-hub-<version>-<os>-<arch>[.exe]` + `SHA256SUMS`; kit 플러그인 ZIP 없음 | 정식 판만 latest 후보; pilot pre-release 는 `latest=false` | 정식 판 `X.Y.Z`; pilot 는 정수 `X.Y.Z` 에 GitHub prerelease 표기를 적용; Python wheel 은 S4 까지 병행 (M-050) |
| **2.x 허브** | `main` | wheel + sdist **만** — kit 플러그인 ZIP 을 만들지도 요구하지도 않는다 (`plugin_payload.KIT_PLUGIN_CHANNEL` 거짓, 요구 R16.6) | 원격 태그 가운데 가장 높으면 latest (소유자 2026-11-21) | 정수 판 `X.Y.Z` — 베타 여부는 판 번호가 아니라 Release 제목 · 노트 · README 의 표기로 (소유자 2026-11-21: 키트 곳곳 · 플러그인 manifest(SemVer)가 정수 판을 가정해 `2.0.0` 은 16곳을 깼다). 정렬 함수는 PEP 440 사전 판도 바르게 다룬다 |
| **1.x 유지보수** | `release/1.x` | wheel + sdist + 아래 플러그인 ZIP | 2.x 이상 태그가 원격에 있으면 `--latest=false` (요구 R16.7) — 발행 도구가 `release_latest_decision` 으로 정한다 | patch 만 (`1.N.x`, R16.2). minor 는 안내 판 1.30.0 하나 |

- 판정 정본은 코드다: 정렬 `release_pipeline.release_version_key` (PEP 440 — 사전 판 < 정식 판, 옛 `-beta` 태그는 `b0`),
  latest `release_pipeline.release_latest_decision` (원격 최고일 때만). `gh release create` 는 `--target <현재 브랜치>`.
- 3.x pilot 은 정수 판(예: `3.0.2`)과 GitHub prerelease 속성을 함께 쓴다. 발행 시 `--prerelease --latest=false` 로
  현재 안정판 `latest` 를 유지한다. 안정판은 별도 승인된 tag 로 발행한다.
- 2026-11-24 발행한 Go pilot prerelease와 Python wheel은 **3.2.0**이다. GitHub Release는 prerelease이며 `latest=false`; 현재 latest 안정판은 **2.1.0**이다. 홈랩에서는 기존 DB를 V15로 올려 Go 3.2.0 서비스를 운영한다. 두 실행판의 런타임 버전은 각 빌드에서
  보고하고 kit 호환 계약 버전 **2.1.0**과 분리한다. 3.x pilot 은 parity·플랫폼 실측 진행 중인 평가판이다.
- **3.2.1**은 관리자 화면 진입 UX와 관리자 승인형 선언 셋업 프로필을 추가하는 pilot patch다. 발행 후에도 pre-release 표기와 stable latest **2.1.0**을 유지한다.
- **3.2.2**는 사람 계정·에이전트 확인 요청, Go `hub_setup_confirm`·Wiki 읽기 3종 포팅을 담은 pilot patch다. 에이전트 요청·로그인 승인 이관을 포함하며 DB 판이 17로 오른다. pre-release 표기와 stable latest **2.1.0**을 유지한다.
- **3.2.3**은 리버스 프록시 뒤 계정 등록·로그인(출처 검사·쿠키 범위)과 비밀번호 하한(8자)을 고친 pilot patch다. DB 판은 17 그대로다.
- **3.2.4**는 자기 Origin의 scheme을 바꾸는 프록시 뒤에서도 계정 등록·로그인이 되게 한 hotfix다. DB 판은 17 그대로다.
- **3.3.0**은 승인 요청을 A2A(Agent2Agent) 1.0 Task로 제공하는 pilot minor다. DB 판이 18로 오른다. pre-release 표기와 stable latest **2.1.0**을 유지한다.
- **3.3.1**은 Go 미구현 도구 10종 포팅과 셋업 완료 판정·프로젝트 이전 경계 결함을 고친 pilot patch다. DB 판은 18 그대로다.
- **3.3.2**는 프로젝트 문서 쓰기를 로그인 승인받은 에이전트에게 여는 pilot patch다. DB 판은 18 그대로다.
- **3.3.3**은 로드맵 화면 고장과 오케스트레이션 화면을 고치고 전 화면 렌더 검사를 더한 pilot patch다. DB 판은 18 그대로다.
- **3.3.4**는 승인 화면을 강화하고 미확인 메시지 정리와 계정 비밀번호 재설정을 더한 pilot patch다. DB 판은 18 그대로다.
- **3.3.5**는 남은 승인 화면과 받은편지함 · 비밀번호 경계를 고치고 Go 지침 제안의 빈 차이를 고친 pilot patch다. DB 판은 18 그대로다.
- **3.4.0**은 아이디어 박스(사람이 적고 에이전트가 회신)를 더한 pilot minor다. DB 판은 19다 — 3.3.x로 되돌리려면 배포 전 백업이 필요하다.
- **3.5.0**은 A2A 스트림과 콜사인 간 메시지를 더한 pilot minor다. DB 판은 20이다 — 3.4.x로 되돌리려면 배포 전 백업이 필요하다.
- **3.5.1**은 Claude Code 가 허브 MCP 에 셸 환경 변수 없이 `.workflow-hub/env` 의 콜사인 토큰으로 붙게 한 pilot patch다(`headersHelper` · `hub_client.py mcp-headers`). DB 판은 20 그대로다.
- **3.6.0**은 허브 계정에 관리자 권한(admin 토큰과 같은 관리 화면)을 주고 거두게 한 pilot minor다. DB 판이 21로 오른다 — 3.5.x로 되돌리려면 배포 전 백업이 필요하다.
- **3.6.1**은 아이디어의 'task 로 등록' 이 WBS 면제 사유 없이 거절되던 결함을 고친 pilot patch다(초안의 `wbs_exempt_reason` · 화면 사전 확인 · 화면용 문구). DB 판은 21 그대로다.
- **3.7.0**은 DCR 승인이 곧 확정이 되게 한 pilot minor다 — 승인하면 ADR 을 허브 위키 `decisions/` 에 쓰고 DCR 은 accepted. Git 커밋 · sync 는 더는 확정 조건이 아니다. DB 판은 21 그대로다.
- **3.8.0**은 아이디어 박스 I2 · I3(회신 알림 · 비슷한 아이디어 · 검토 전용 세션 · 이미 있는 task 연결)와 온보딩 에이전트의 지식 원본 등록(소유자 화면 승인)을 더한 pilot minor다. **DB 판이 22로 오른다** — 3.7.x로 되돌리려면 배포 전 백업이 필요하다.
- **3.9.0**은 허브 화면 재정비 pilot minor다 — 개요를 진척 띠와 "사람이 결정할 일" 한 줄로 바꾸고, 상태 · 동작 · 오류를 한국어로 풀고, DCR 을 웹에서 승인 · 거절한다. 결정 라디오를 미리 고르지 않는다. DB 판은 22 그대로다.
- **3.9.1**은 허브 화면 pilot patch다 — 개요의 "사람이 결정할 일" 을 승인할 것 · 살펴볼 것 두 묶음으로 나누고, 확인 요청 · 중계 승인 · DCR 의 결정 메모를 같은 폼으로 맞추고, 마일스톤이 많을 때 진척 띠가 휴대폰 화면 밖으로 넘치던 결함을 고쳤다. DB 판은 22 그대로다.
- **3.9.2**는 화면 pilot patch다 — PC 중계 화면을 정적 파일 한 벌로 모으고(Go 내장 사본) VS Code webview 에서 막히던 `confirm()` 대신 두 번 누름으로 종료하고, 워크벤치를 동결해 미리 고른 결정을 없애고 '정본은 허브' 안내를 달고, 허브 승인 카드를 "누가 어느 PC 에서 무엇을" 로 시작하게 했다. DB 판은 22 그대로다.
- **3.10.0**은 세션 정리 pilot minor다 — 신호가 24시간 끊긴 세션을 허브가 `ended` 로 만료하고(이벤트 `expire`, 열린 배정은 `session_expired` 로 되돌림, 이후 호출 410), 오케스트레이션 화면에서 끝난 세션을 접힌 묶음으로 따로 보인다. 배포하면 24시간 넘게 신호 없는 세션이 첫 조회 때 한꺼번에 만료된다. DB 판은 22 그대로다.
- **3.11.0**은 화면 정리 pilot minor다 — 허브 탭을 다섯으로 줄이고 사람이 승인할 것(확인 요청 · 세션 승인 · DCR · 지침 제안)을 '결정' 한 큐 · 한 카드로 모으고, 휴대폰에서는 탭을 아래 막대로 · 승인 단추를 오른쪽 아래로 옮겼다. 워크벤치는 허브로 옮긴 저장소에서 읽기 전용이 되고, 표준 블록(2.5)이 도구 카탈로그를 접두사로 줄여 프로젝트 지침 자리가 약 2.8KB 생겼다(진입 영역이 다시 렌더된다). DB 판은 22 그대로다.
- **3.12.0**은 진입 렌더 영역 예산 pilot minor다 — 영역 하나의 상한을 8KB 에서 **12KiB · 120줄**(둘 다 본다)로 바꿨다. 8KB 는 1.x 생성 진입 파일 전체 상한을 옮겨 쓴 값이었고, 새 값은 Claude Code 200줄 권고 · Codex AGENTS.md 합계 32KiB 잘림에 맞춘다. 프로젝트 지침 자리가 약 6.8KB 가 된다. DB 판은 22 그대로다.
- **3.12.1**은 화면 pilot patch다 — 화면 재채점(3.10.0)에 남은 P2 · P3 를 닫았다. 허브: 진척 띠와 로드맵의 마일스톤 순서를 한 정렬로, DCR 이름을 `결정 변경(DCR)` 하나로, 기본 필터 '지금' 이 비면 다음 필터로 떨어지고 알림, 단추 44px, 용어집을 결정 · 오케스트레이션 · 로드맵에도. PC 중계: 종료 안내 · 결과를 세션 표 바로 아래로, 실패 문구에 다음 행동, '대기' 칩 중립색, 세션 상한을 말로. 서버 API · DB 판(22) 변경 없음.
- **3.12.2**는 화면 pilot patch다 — 넓은 화면(1280 이상)에서 진척 띠가 긴 마일스톤 이름만큼 늘어 화면 밖으로 넘치던 것(운영 1280 에서 578px)을 고치고, 개요 · 다른 탭 사이에 제목 · 탭 막대 자리가 움직이던 것(개요 44px · 스크롤바 7px)을 맞췄다. 사람이 보는 화면 문구와 화면에 뜨는 서버 오류 메시지(Python · Go 652곳)를 해요체로 바꿨다 — `error_code` 는 그대로, `message` 문장만 바뀐다. DB 판(22) 변경 없음.
- **3.13.0**은 유지보수성·탐색 효율 pilot minor다 — 거대 모듈(`renderers.py`, `deploy_doctor.py`, `hub.js` ES 모듈) 분할, `bootstrap_lib.*` `mypy strict` 격상, `meta-watch` 낡은 glob 11건 제거, `smart_context_reader` `outline` 모드·Go/JS/Markdown 지원, `code_map`·`tests_for`·`glossary_lookup` MCP/CLI 도입 및 허브 위키 용어집(`topics/glossary.md`) 연동, `session-end` 용어집 정리 통합을 포함한다. DB 판(22) 변경 없음.
- **3.13.1**은 용어집 `doc-sync`(`suggest_impacted_docs_payload`) 경로 반환의 Windows 이식성(`as_posix()`)을 고친 pilot patch다. DB 판(22) 변경 없음.
- **3.13.2**는 `hub.js` ES 모듈 분할 시 `hub_decide.js`에서 `focusedHash` 미선언(`ReferenceError`)이 발생하던 회귀 버그를 `appState.focusedHash`로 통합해 고치고, `hub.js`에서 관리자 계정(`principal.kind === "admin"`) 세션 복원 시 `appState.signedInAccount`가 `false`로 떨어지던 버그를 함께 고친 pilot patch다. DB 판(22) 변경 없음.
- **3.13.3**은 허브 작업 상태·배정·리스·인박스를 세션 ID(`S-...`)에서 콜사인 중심으로 전환한 pilot patch다 — `hub_session_start` 시 동일 콜사인의 기존 세션을 자동 승계(고아 방지)하고, MCP/HTTP 도구의 `session` 인자를 선택화하며, 세션 만료/종료 시에도 콜사인의 열린 배정을 유지한다. DB 판(22) 변경 없음.
- **3.14.0**은 시스템 전체 관리자가 모든 프로젝트의 사람 콜사인을 승인하고 활성·승인 human에게 소유권을 이전하는 pilot minor다. 이전 소유자는 editor가 되며 역할·프로젝트 owner 변경은 version 조건과 감사 이벤트를 포함해 원자적으로 처리한다. DB 판(22) 변경 없음.
- **3.14.1**은 승인된 대체 human 콜사인이 한 명만 있어도 시스템 관리자가 소유권을 이전할 수 있도록 버튼 조건을 고친 pilot patch다. 대체 소유자가 없을 때는 비활성화 이유를 보여 준다. DB 판(22) 변경 없음.
- **3.15.0**은 Hub MCP 인증을 OS 사용자 환경 단위 자격 증명으로 통합한다. 환경 토큰 하나를 여러 프로젝트에서 사용하고, 프로젝트 소유자의 단회 pairing 승인으로 grant를 관리한다. DB 판은 23으로 오른다.
- **3.16.0**은 새 개발 환경 등록에 시스템 관리자 승인을 요구한다. 승인 전 환경 credential의 pairing 및 MCP 인증을 차단하고 관리자 화면에서 승인 이력과 연결 현황을 확인한다. 기존 환경은 승인 상태로 유지하며 DB 판은 24로 오른다.
- **3.16.1**은 등록 환경의 메타데이터 수정·삭제와 프로젝트 owner 웹 화면의 일회성 pairing 코드 발급을 더한다. 삭제한 환경의 credential 및 프로젝트 grant는 즉시 폐기되며 감사 이력을 보존한다. Python·Go Hub parity를 맞추고 DB 판은 24 그대로다.
- **3.16.2**는 콜사인 페어링 코드 발급을 프로젝트 개요뿐 아니라 오케스트레이션 화면에서도 사용할 수 있게 한다. 두 화면의 콜사인 목록은 같은 권한 검사를 거치며 DB 판은 24 그대로다.
- **3.16.3**은 선택형 E5 임베딩 기반 하이브리드 지식 검색을 더한 pilot patch다. `WORKFLOW_HUB_EMBEDDING_URL` 이 설정된 허브에서 `hub_knowledge_search` 가 키워드와 벡터 검색을 함께 쓰며, DB 판은 24 그대로다.
- **3.16.4**는 지식 검색의 relations·필터와 DCR 수명주기(request_id 멱등 · update · withdraw), Hub Wiki ADR 대체를 완성한 pilot patch다. 이전 Wiki ADR은 새 revision으로 superseded 표시되며, DB 판은 24 그대로다.
- **같은 날 두 줄을 낼 때 (2.0.0 + 1.30.0)**: 1.x 를 먼저 낸다 — 그때는 원격에 2.x 가 없어 1.30.0 이 잠시 latest 가
  된다. 이어 2.0.0 이 latest 를 가져간다. 순서를 바꾸면 1.30.0 은 처음부터 `--latest=false` 다. 어느 쪽이든 끝 상태는
  같다 — 끝난 뒤 `gh release list` 로 latest 가 2.x 인지 본다.
- 1.x 줄 발행은 1.x 워크트리(`../standard_ai_workflow-1x`)에서 main `.venv` + `PYTHONPATH=<worktree>/workflow-source` 로 한다.
- §2.8 채널 재적용은 1.x 줄에만 해당한다 — 2.x 는 소비 채널이 허브 MCP 라 재적용할 플러그인이 없다 (허브 서버 판 올리기는
  [`HUB_OPERATIONS.md`](./HUB_OPERATIONS.md) §8).

모든 **1.x** release 는 GitHub Releases 페이지에 wheel + sdist 및 아래 native plugin ZIP이 attach 된 형태다.

- `standard-ai-workflow-codex-plugin-<X>.<Y>.<Z>.zip`
- `standard-ai-workflow-claude-code-plugin-<X>.<Y>.<Z>.zip`

새 플러그인 지원 하네스는 `workflow_kit.plugin_distribution.PLUGIN_HARNESS_SPECS`에 등록하면 동일한 dist/release 경로에 자동 포함된다.
ZIP 이 이 둘뿐인 이유: 나머지 플러그인 하네스(Antigravity · Grok Build · pi.dev)는 저장소/`plugin/` 에서 직접 설치한다 — 채널 전체 그림은 `workflow-source/core/workflow_harness_distribution.md` §2.1.
release 본문은 `workflow-source/releases/Beta-v<X>.<Y>.<Z>.md` 가 그대로 들어감.

### 각주 0 — PyPI 발행 안 함 (2026-08-14 소유자 최종 결정)

**결정**: PyPI 에 발행하지 않는다. 배포는 이 저장소의 **GitHub Releases 하나**로 간다.

**이 절이 있는 이유는 결정이 반복해서 다시 올라오는 것을 막기 위해서다.** 기술 준비가
끝나 있으면(v1.2.0 이후가 그렇다) "이제 올릴 수 있다" 는 제안이 계속 생긴다. 아래
트리거가 성립하지 않는 한, 에이전트도 사람도 **이 결정을 다시 안건으로 올리지 않는다.**

**근거** (검토 문서의 판정을 그대로 씀 — [PyPI 발행 정책 검토](./planning/pypi-publication-policy-review-2026-08.md)):

- **비용이 상시로 든다**: 발행에는 계정·API 토큰(또는 Trusted Publishing OIDC 구성)이
  필요하고 토큰은 회전 대상이다. 소유자가 그 부담을 지지 않기로 했다.
- **얻는 것이 지금 없다**: 소비자는 GitHub Releases 의 wheel 로 이미 `pip install` 이
  된다. 대상 사용자가 저장소를 아는 사람들이라 이름 해석(`pip install <이름>`) 이점이
  실질적이지 않다.
- **되돌릴 수 없는 약속이 붙는다**: 공개는 `stable_guarantee.md` 의 2년 backward compat
  을 **낯선 소비자**에게 지운다. PyPI 는 같은 (이름, 버전) 재업로드가 불가하다.

**재검토 트리거 — 아래 중 하나가 실제로 생겼을 때만 다시 연다** (추측·선제 준비 금지):

1. 저장소를 모르는 외부 사용자가 `pip install standard-ai-workflow` 경로를 **요청**한 경우
2. 배포가 이 저장소 밖으로 나가야 하는 사유가 생긴 경우 (예: 조직 내부 표준 채택)
3. 소유자가 명시적으로 재검토를 지시한 경우

**같이 닫힌 것**: TestPyPI 리허설(TASK-2026-08-13-main-008)은 *PyPI 발행 여부를 판단*
하려는 사전 검증이었다. 판단이 끝났으므로 목적이 사라졌고 **취소**한다. 아래 각주 1 은
효력을 잃었다 — 이력으로만 남긴다.

### 각주 1 — TestPyPI 1회 한정 허용 (2026-08-13 소유자 승인) — ⛔ **만료됨 (2026-08-14, 각주 0)**

**공식 배포 채널은 여전히 GitHub Releases 하나다.** 이 허용은 채널 추가가 아니라
*발행 전 검증 1회* 를 여는 것이다. 범위를 좁게 적어 둔다 — 넓게 읽히면 정책이
사실상 바뀐 것이 되고, 그건 소유자가 결정하지 않은 일이다.

- **목적**: PyPI 발행 여부를 판단하기 전, 업로드 경로와 프로젝트 페이지 렌더링을
  실측한다 ([검토 §6.1](./planning/pypi-publication-policy-review-2026-08.md)).
- **범위**: `standard-ai-workflow` **1.2.0** 아티팩트(whl + sdist) **1회 업로드**.
- **범위 밖 (별도 승인 필요)**: 다른 버전의 추가 업로드 / TestPyPI 를 상시
  릴리스 단계로 편입 / **실사용 PyPI 업로드** — PyPI 행은 위 표대로 ❌ 그대로다.
- **소비자 안내 금지**: TestPyPI 링크를 설치 경로로 문서에 싣지 않는다.
  거기 올라간 것은 검증용이고 유지·보수 대상이 아니다.
- **비가역성 인지**: TestPyPI 도 같은 (이름, 버전, 파일명) 재업로드가 불가하다.
  1.2.0 은 TestPyPI 에서 소각되며, 재리허설이 필요하면 다음 번호를 쓴다.
  (실사용 PyPI 의 이름 예약과는 무관 — 별개 인덱스다.)
- **만료**: 위 1회가 끝나면 이 각주의 효력도 끝난다. 그 다음 판단은 검토 문서
  §6 의 4번(발행 여부 소유자 결정)이다. → **그 판단은 2026-08-14 에 나왔다: 발행 안 함 (각주 0).**

## 1.5 버전 등급 판단 — `!` 는 무엇에 대한 breaking 인가

> **이 절이 등급 판단의 정본이다** (v1.3.0, TASK-2026-08-20-main-007).
> `wk release-status` 는 미발행 커밋에서 등급을 **파생**하고 breaking 이 있으면
> `requires_decision` 을 세워 사람에게 넘긴다. 도구는 근거를 모으고 **판단은
> 여기 적힌 기준으로** 한다 — 기준이 없으면 같은 모양의 커밋에서 매번 다시 헤맨다.

conventional commit 의 `!` 는 "무언가 깨진다" 는 표시일 뿐, **무엇이** 깨지는지는
말하지 않는다. 우리가 SemVer 로 보장하는 것은 **이 패키지의 공개 API** 다
(v0.8.0 stable freeze, v2.0.0 까지 2년 보장 — §4 회귀표). 그래서 등급은 다음을
본다:

| 질문 | major | minor/patch |
|---|---|---|
| 공개 Python API 시그니처가 바뀌었나 | 예 | 아니오 |
| 진입점(console script / `wk` 명령)이 **사라졌나** | 예 | 남아 있고 rc=0 이면 아니오 |
| 우리 산출물을 읽던 소비자가 **못 읽게 되나** | 예 | legacy 형태가 남아 읽히면 아니오 |
| 외부 spec 의 버전이 올랐나 | — | **그것만으로는 major 가 아니다** |

**적용 사례 — v1.3.0 의 `feat(okf)!` (ADR-026, OKF v0.1 → v0.2).**
`!` 를 달았지만 major 로 올리지 않았다. 근거 넷:

1. 공개 Python API 시그니처 변경 **0**.
2. 은퇴한 진입점 2종(`emit_wiki_l2_body`, `refresh_wiki_memory --refresh-raw`)은
   **남아 있고 rc=0** 이다 — 옛 인자도 계속 받고, 왜 아무것도 안 했는지 말한다.
   호출자가 죽지 않는다.
3. 우리 번들이 legacy 형태(`timestamp`, 본문 `# Citations`)를 **유지**하므로
   v0.1 소비자도 그대로 읽는다. 소비자가 잃는 것이 없다.
4. OKF SPEC §13 자신이 v0.2 를 *"a minor version bump"* 로 규정한다.

즉 그 `!` 가 가리킨 것은 **외부 spec 버전**이지 우리 API 가 아니었다. 반대로
진입점을 **정말 지우거나** 산출물을 v0.1 소비자가 못 읽게 바꾸는 날에는 major 다.

## 2. 절차 (한 사람이 직접 실행)

### 2.1 사전 점검

```bash
# cwd 는 저장소 루트로 가정 (절대 경로는 각자 환경에 맞게 조정)
git status                 # clean 트리 확인
git log --oneline -3       # 머지된 release squash 커밋 확인
gh auth status             # gh CLI 로그인 확인 (keyring)
```

- 이번 발행이 **진입점 템플릿**(`bootstrap_lib/harnesses/renderers.py` · `entry_sections.py` · 정본 생성 규칙 블록)을 바꿨으면,
  그 커밋 해시를 `workflow-source/scripts/harvest_entry_sections.py` 의 `DEFAULT_REFS` 에 더하고
  `--tmp-dir <실디스크> --apply` 로 다시 채취해 커밋한다 — 안 하면 `check_entry_diet` case 6 · 7 이 red 이고,
  이 발행으로 bootstrap 한 진입점은 다음 다이어트에서 '알려진 생성물' 로 인식되지 않는다 (TASK-2026-10-19-main-001).

### 2.2 버전 박기 (pyproject.toml)

`workflow-source/pyproject.toml`:

```toml
name = "standard-ai-workflow"
version = "<X>.<Y>.<Z>"   # ← 매 release 마다 수동 또는 release_pipeline 으로 갱신
```

runtime `workflow_kit.__version__` 은 이 값을 **그대로**(`<X>.<Y>.<Z>`) 노출한다 — v1.2.1 부터 PEP 440 정규화 결과와 같고, 빌드 파일명과도 같다 (TASK-2026-08-13-main-007: stable 정리로 `v` 접두사·`-beta` 접미사 제거). **git tag 와 GitHub Release 제목만** 관례대로 `v` 를 붙인다 — `v<X>.<Y>.<Z>`.

### 2.3 자동화 경로 (권장)

```bash
# 저장소 루트
wk release-pipeline validate --json
wk release-pipeline dist --dry-run --json
wk release-pipeline release \
  --version <X>.<Y>.<Z> \
  --dry-run \
  --json
```

> 자동화 경로도 **§2.8 (이 호스트의 소비 채널 재적용)** 은 대신하지 않는다. `release --apply`
> 가 끝나면 §2.8 로 간다.

> **발행 게이트 (v1.9.0+, 근거는 TASK-2026-09-23-main-022 부터 로컬 게이트 통과 기록)**:
> `release --apply` 는 **HEAD sha 의 게이트 통과 기록**이 없으면 태그 생성 전에 멈춘다.
> 기록은 `run_all_checks.py --branch-context=all` 을 **커밋 후 깨끗한 트리에서** 필터 없이
> 돌려 exit 0 일 때만 `<git common dir>/gate_evidence/<sha>.json` 에 남는다
> (정본: `workflow_kit.common.gate_evidence`). 컨텍스트가 하나라도 빠졌거나 기록이
> 없으면 차단이다 — 모름은 통과가 아니다. 그러므로 **발행하는 호스트에서 게이트를
> 돌린 뒤** 발행한다.
>
> 이 게이트가 생긴 이유: 이전에는 `mypy-strict` 하나만 advisory 로 봤고, 그래서
> `smoke` 가 10 커밋 연속 red 인 채 **v1.8.0 이 발행됐다**. v1.9.0 은 CI 를 조회했고,
> GitHub Actions 테스트 workflow 가 폐지(2026-09-23)된 뒤로는 로컬 기록을 본다.
> 넘겨야 하면 `--skip-gate-verify` 를 **명시**한다 — 결과에 남는다.

> **릴리스 노트의 `누적 smoke N/N PASS` 는 그 시점의 주장이다 (v1.9.2,
> TASK-2026-09-03-main-003)**: `check_smoke_trend_cross` case 2 는 **발행된**
> 노트의 수치를 *그 태그 시점의* `check_*.py` 갯수와 대조한다. 그러므로 사이클
> 중에 검사가 늘어도 **과거 노트를 고치지 않는다** — 예전 규칙(`>= 현재 파일 수`)
> 아래에서는 red 를 끄려고 발행된 노트를 올렸다가 다음 발행 준비에서 되돌리는
> 왕복이 71~74차 **네 사이클 연속** 반복됐다. 현재 갯수와 맞춰야 하는 것은 아직
> 태그가 없는 **이번 노트 하나**뿐이고, 그 판정은 발행 게이트의
> `verify_release_note_smoke_count` 와 같은 규칙이다.
>
> **규칙의 정본은 `release_pipeline.expected_smoke_count_for_note` 하나다
> (v1.9.3, TASK-2026-09-07-main-004)**: v1.9.2 는 case 2 만 고쳤고 발행
> 게이트에는 옛 규칙(항상 현재 갯수)이 **사본으로 남아 있었다**. 그래서 검사
> 파일이 하나 늘자 case 2 는 PASS 인데 게이트만 red 가 났고, green 으로 만드는
> 유일한 길이 다시 **발행된 노트를 고치는 것**이었다 — 없앤 줄 알았던 왕복이
> 다른 문으로 돌아온 셈이다. 이제 게이트와 두 검사가 같은 함수를 읽는다.
>
> 그 줄은 여전히 **사람의 주장**이다 — 도구가 대신 채우지 않는다. 전량을 돌린
> 뒤 적고, CI 게이트가 그 주장을 워크플로 결과와 대조한다.

> **문서 스탬프는 *내용이 바뀐 문서만* 올라간다 (v1.10.0+, TASK-2026-09-22-main-002)**:
> `doc-headers-update` 는 이전에 `- 최종 수정일:` 헤더가 있는 문서를 **전부** 오늘로
> 올렸다. 2026-09-22 v1.10.0 발행 준비 실측에서 변경 파일이 39 → 139 가 됐고, 늘어난
> **100개는 내용이 한 줄도 안 바뀐 문서**였다. 되돌린 상태에서 `check_doc_stamp_rule`
> 6/6 을 비롯한 관련 검사가 전부 green 이었으므로 **어떤 검사도 요구하지 않는 bump**
> 였고, 문서 메타데이터만 신뢰할 수 없게 만들었다. 더 고약한 것은 되돌려도
> `release --apply` 의 post-step 이 똑같이 다시 넣었다는 점이다 — 커밋 전 되돌림으로는
> 못 막았다.
>
> 이제 판정은 **검사와 같은 정본**(`workflow_kit/common/doc_stamp.py`)을 쓴다:
> `스탬프 >= 그 문서의 마지막 내용 변경일 − 유예`. 뒤처진 문서만 올라가고, 건너뛴
> 수는 결과의 `skipped_current` 에 남는다 — 조용히 안 하면 '안 돌았다' 와 구분이 안 된다.
> **읽는 쪽만 알고 쓰는 쪽이 모르던 규약**이 이 결함의 원인이었다.
>
> **wiki 페이지(`ai-workflow/wiki/`)의 스탬프는 frontmatter `updated:` 하나다**
> (TASK-2026-09-29-main-012). 어느 필드를 읽고 쓰는지는 `doc_stamp.read_stamp` /
> `write_stamp` 가 정하고, 게이트(`check_doc_stamp_rule` case 10)와 이 단계가 같은
> 함수를 쓴다. wiki 페이지에 `- 최종 수정일:` 이 또 있으면 두 번째 스탬프라 형식 위반이다.

`--dry-run` 결과와 릴리스 노트·태그·산출물을 검토한 뒤에만 `--apply`로 외부 배포한다. `release`는 tag push와 GitHub Release 생성을 포함하므로 maintainer 승인이 필요하다.

`wk release-pipeline dist --apply`는 Python wheel/sdist를 생성한다. 1.x 에서는 Codex·Claude Code native plugin ZIP을, 3.x 에서는 Go 6종 바이너리와 `SHA256SUMS`를 추가 생성한다. `release`는 해당 줄의 필수 산출물이 없으면 중단하며, 존재하면 GitHub Release asset으로 함께 첨부한다. Go 산출물은 `hub_go_spec.md` §7 의 6개 대상과 동일하게 `CGO_ENABLED=0` 으로 빌드한다.

v1.1.4+ 기본값: `--apply` 를 명시하지 않으면 `release` 는 **dry-run** 이다 (이전에는 무인자 실행이 APPLY 로 진입했다). v1.1.5+ 에서 `dist` 도 같은 기본값으로 반전됐다 — 무인자 `dist` 는 빌드 plan 만 낸다. `--dry-run --apply` 동시 지정 시 dry-run 이 이긴다. pre_check 게이트는 `--skip-packaging` / `--skip-doctor` / `--skip-state` / `--skip-git` / `--skip-mypy` 로 개별 skip 할 수 있다 — `--skip-validate` 는 5 게이트 전부를 끄므로 개별 flag 를 우선한다.

### 2.4 수동 빌드

```bash
cd workflow-source
# 빌드 잔재부터 지운다 — `wk release-dist --apply` 는 이걸 자동으로 한다 (v1.8.1).
# 남아 있으면 낡은 SOURCES.txt 때문에 지금 pyproject 가 선언하지 않은 파일까지 실린다.
rm -rf build standard_ai_workflow.egg-info
# 빌드 venv (없으면 생성)
python3 -m venv .venv-build
.venv-build/bin/pip install --upgrade pip build twine

# wheel + sdist 산출
.venv-build/bin/python -m build
.venv-build/bin/twine check dist/*
#   → Checking dist/standard_ai_workflow-<X>.<Y>.<Z>-...whl: PASSED
#   → Checking dist/standard_ai_workflow-<X>.<Y>.<Z>.tar.gz: PASSED

# GitHub Release에 같이 첨부할 Codex·Claude Code native plugin ZIP
.venv-build/bin/python -m workflow_kit.plugin_distribution \
  --output-dir dist \
  --version <X>.<Y>.<Z>
#   → dist/plugins/{codex,claude-code}/<X>.<Y>.<Z>/*.zip

# 3.x 는 여기에 더해 Go 런타임 바이너리 6종과 SHA256SUMS 를 만든다.
# 정본 자동 경로: `wk release-pipeline dist --apply` (hub_go_spec.md §7 의
# CGO_ENABLED=0, linux/darwin/windows × amd64/arm64 설정을 사용한다).
# `release` 는 3.x 에서 6개 바이너리와 체크섬이 모두 있고 일치해야 진행한다.
```

### 2.5 로컬 smoke (fresh venv)

```bash
python3 -m venv /tmp/sawsmoke
/tmp/sawsmoke/bin/pip install dist/standard_ai_workflow-<X>.<Y>.<Z>-py3-none-any.whl
/tmp/sawsmoke/bin/python -c "
from workflow_kit.contract_v1 import choose_role, choose_roles, validate_fanin_output, recommend_model_tier
# ... spec-strict smoke (sub_task 5필드 + artifact_kind enum)
"
```

spec 의 strict validation 이 red 로 빨개지면 그대로 멈추고 fix → 재빌드.

### 2.6 GitHub Release 생성 + asset attach

```bash
# cwd 는 저장소 루트
REPO="<github-owner>/<github-repo>"     # 예: ykylee/standard_ai_workflow
TAG="v<X>.<Y>.<Z>"

gh release create "$TAG" \
  --repo "$REPO" \
  --title "v<X>.<Y>.<Z> — <한 줄 요약>" \
  --notes-file workflow-source/releases/Beta-v<X>.<Y>.<Z>.md \
  --target main \
  --verify-tag \
  workflow-source/dist/standard_ai_workflow-<X>.<Y>.<Z>-py3-none-any.whl \
  workflow-source/dist/standard_ai_workflow-<X>.<Y>.<Z>.tar.gz \
  workflow-source/dist/plugins/codex/<X>.<Y>.<Z>/standard-ai-workflow-codex-plugin-<X>.<Y>.<Z>.zip \
  workflow-source/dist/plugins/claude-code/<X>.<Y>.<Z>/standard-ai-workflow-claude-code-plugin-<X>.<Y>.<Z>.zip
```

확인:

```bash
gh release view "v<X>.<Y>.<Z>" --repo "$REPO"
#   asset: standard_ai_workflow-<X>.<Y>.<Z>-py3-none-any.whl
#   asset: standard_ai_workflow-<X>.<Y>.<Z>.tar.gz
```

### 2.7 downstream 안내 (선택)

릴리스 직후 본인 사용 프로젝트 (downstream 예: `Devhub_example`, `my_harness`) 의 dep 박스를
`standard-ai-workflow @ https://github.com/<owner>/<repo>/releases/download/v<X>.<Y>.<Z>/standard_ai_workflow-<X>.<Y>.<Z>-py3-none-any.whl`
형태로 pin 하거나, `requirements.txt` 에 `git+` 형태 사용.

### 2.8 이 호스트의 소비 채널 재적용 (필수)

**발행은 이 호스트의 설치본을 올려 주지 않는다.** 87차(2026-09-23) 실측에서 Claude Code
설치 기록은 1.9.1 로 두 릴리스(1.10.0·1.11.0) 뒤처져 있었다. 93차(2026-09-28) Linux
호스트에서도 codex·grok-build·antigravity 가 1.10.0(정본 1.11.0)이었다. 이 절차에
재적용 단계가 없어서, 아무도 모르는 채로 옛 스킬과 MCP 가 로드되고 있었다
(TASK-2026-09-23-main-014).

채널별 명령은 아래와 같다. 채널이 왜 이렇게 다른지는
[`INSTALLATION_AND_USAGE.md` §7.0.2](INSTALLATION_AND_USAGE.md) 표와 읽는 법 4~8 에 있다.
**이 호스트에 깔린 채널만** 돌린다. 어느 채널이 깔려 있는지는 아래 `wk doctor` 가 말한다.

```bash
V="<X>.<Y>.<Z>"

# claude-code — marketplace 가 directory 소스(이 저장소)면 하네스가 소스를 직접 읽는다.
#   재설치는 필요 없고 **호스트 재시작**이 곧 반영이다. 설치 기록(installed_plugins.json)의
#   버전만 옛값으로 남는다 — 맞추려면 update 를 돌린다. 원격 소스면 update 가 곧 갱신이다.
claude plugin update standard-ai-workflow@standard-ai-workflow   # <plugin>@<marketplace> — 맨 이름은 rc 1

# codex — marketplace 가 버전 경로에 고정된다. 소스를 갈아야 새 버전이 보인다 (읽는 법 5·7).
DEST="$HOME/.local/share/standard-ai-workflow"
unzip -q -o "workflow-source/dist/plugins/codex/$V/standard-ai-workflow-codex-plugin-$V.zip" -d "$DEST"
codex plugin remove standard-ai-workflow@standard-ai-workflow
codex plugin marketplace remove standard-ai-workflow
codex plugin marketplace add "$DEST/standard-ai-workflow-codex-plugin-$V"
codex plugin add standard-ai-workflow@standard-ai-workflow     # 출력의 'Installed plugin root' 버전을 눈으로 확인

# grok-build — update 는 'already live' 라고 말하지만 갱신하지 않는다 (읽는 법 3·6).
grok plugin uninstall standard-ai-workflow                      # plugin-<hash> id 가 아니라 이름
grok plugin install ./plugin --trust

# antigravity — 재설치가 곧 갱신 (병합 복사).
agy plugin install ./plugin

# minimax-code — `local` 마켓플레이스가 ~/.minimax/plugins/ 를 스캔한다. 갱신 명령이 없어
#   디렉터리를 직접 쓰는 sync 가 곧 재적용이다 (INSTALLATION_AND_USAGE.md §7.0).
#   복사 원본은 이 저장소 plugin/, 버전은 실행한 해석기의 kit — 새 kit 이 깔린 .venv 로 돌린다.
.venv/bin/python3 -m workflow_kit.minimax_plugin            # dry-run — 무엇이 바뀌는지
.venv/bin/python3 -m workflow_kit.minimax_plugin --apply    # 반영 (바뀌는 파일이 있으면 기존 설치본 자동 백업)

# pi-dev — 경로 참조라 할 일 없다.
```

**확인 — 명령의 rc 는 근거가 아니다.** codex 는 옛 marketplace 로 옛 버전을 다시 깔고도
성공하고, claude 의 맨 `marketplace …` 는 프롬프트로 먹혀 rc 0 을 낸다 (읽는 법 7).
그래서 결과는 doctor 로 잰다:

```bash
wk doctor --json | python3 -c "import json,sys; print(json.load(sys.stdin)['content_drift']['behind'])"
#   → []   (읽히는 사본 중 정본보다 낮은 버전이 없다)
```

`content_drift.behind` 가 비어 있지 않으면 doctor 가 `<채널> 설치본이 정본보다 **낮은 버전**이다`
를 발견으로 낸다. 호스트 프로세스가 재적용보다 먼저 떴으면 `runtime_load` 가 재시작을
요구한다 — 재시작 전까지는 옛 코드가 돈다.

**갱신 뒤 플러그인이 꺼져 있을 수 있다** (95차 2026-09-28 실측, TASK-2026-09-28-main-017):
`claude plugin update` 직후 `~/.claude/settings.json` 의 `enabledPlugins` 키가 사라져
`claude plugin list` 가 `✘ disabled` 를 냈고, 스킬이 조용히 없어졌다. `behind=[]` 와
`runtime_load` 는 이 상태를 못 본다 — 같은 doctor 의 `plugin_enabled` 절이 잰다:

```bash
wk doctor --json | python3 -c "import json,sys; print(json.load(sys.stdin)['plugin_enabled']['disabled'])"
#   → []   (항목은 `<채널>:<키>` — 5채널을 잰다, TASK-2026-09-28-main-018 · TASK-2026-09-30-main-001)
#   claude-code:…  → claude plugin enable standard-ai-workflow@standard-ai-workflow
#   codex:…        → ~/.codex/config.toml 의 [plugins."standard-ai-workflow@standard-ai-workflow"] 에 enabled = true (enable 명령이 없다)
#   grok-build:…   → grok plugin enable standard-ai-workflow
#   antigravity:…  → IDE 플러그인 패널 또는 ~/.gemini/config/config.json 의 plugins.standard-ai-workflow.enabled (agy plugin enable 은 이 파일을 쓰지 않는다)
#   minimax-code:… → mcode plugin enable standard-ai-workflow@local
claude plugin list        # Status: ✔ enabled 를 눈으로 확인
codex plugin list | grep standard-ai-workflow   # STATUS: installed, enabled
```

**minimax-code 도 위 두 절이 잰다** (TASK-2026-09-30-main-001, 2026-10-19). `content_drift` 는
`~/.minimax/plugins/standard-ai-workflow/` 를 사본으로 세어 behind 를 판정하고, `plugin_enabled` 는
MiniMax 로컬 런타임의 **SQLite**(`~/.minimax/v2/sqlite/runtime-state.sqlite` →
`local_runtime_plugin_local_disabled`) 표로 켜짐·꺼짐을 판정한다 — MiniMax 는
`mcode plugin enable|disable` 가 상태를 직접 기록하는 채널이라, claude-code 처럼 "선언이 지워져서
꺼진" 형태가 아니다. 표에 행이 없으면 켜짐이다(부재가 꺼짐을 대신하지 않는다).

```bash
wk doctor --json | python3 -c "import json,sys; d=json.load(sys.stdin); print([b['harness'] for b in d['content_drift']['behind']])"
#   → ['codex', 'grok-build', 'antigravity', 'claude-code']
#     (minimax-code 는 **없어야** 정상이다 — §2.8 재적용 뒤 kit 과 같은 버전이라 behind 가 아니다.
#      뒤처져 있으면 이 목록에 'minimax-code' 가 오른다.)
wk doctor --json | python3 -c "import json,sys; print(json.load(sys.stdin)['plugin_enabled']['disabled'])"
#   → []   (minimax-code 도 같이 잰다)
```

sync 자신의 판정으로도 확인한다 — doctor 가 재적용 **사전** 상태를 보여주는 것은 맞지만,
doctor 한 번이 두 축(사본·활성)을 함께 재므로 재적용 후에는 doctor 만으로 충분하다:

```bash
.venv/bin/python3 -m workflow_kit.minimax_plugin --json | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['in_sync'], d['kit_version'], d['installed_version'])"
#   → True <X>.<Y>.<Z> <X>.<Y>.<Z>
```

데스크톱 앱이 떠 있으면 `mcode plugin list` 로 인정까지 확인한다 (mcode CLI 는 선택 —
PATH 에 없을 수 있다). 앱이 sync 전에 떴으면 재시작해야 새 스킬을 읽는지는 아직 실측하지
않았다 — 재시작을 기본으로 한다.

> **범위**: `behind` 는 **이 호스트의 kit 정본**(정본 페이로드 매니페스트의 버전)과
> 비교한다. 발행 직후 저장소에서는 정본이 곧 최신 발행본이다. GitHub Releases 의
> 최신 태그를 네트워크로 조회하지는 않는다 — 저장소 밖 소비자 호스트에서는
> "그 호스트에 깔린 kit 보다 낮은가" 까지만 잰다. 하네스가 읽지 않는 사본(예:
> directory 소스일 때의 claude-code 캐시)은 뒤처져도 발견이 아니고
> `content_drift.unserved` 에 버전과 함께 남는다.

## 3. 트러블슈팅

### 3.1 `workflow_kit/contract_v1` 또는 `workflow_kit.common.{state,contracts,schemas}` 가 wheel 에 포함 안 됨

원인: `pyproject.toml` 의 `tool.setuptools.packages` 누락 (v0.5.6 / v0.5.7.1 에서 이미 fix 됨).
확인:

```bash
unzip -l dist/standard_ai_workflow-*.whl | grep -E "contract_v1|common/(state|contracts|schemas)/__init__"
#   → "workflow_kit/contract_v1/__init__.py"                       ← 반드시 있어야 함
#   → "workflow_kit/common/state/__init__.py"                      ← v0.5.7.1+ 필수
#   → "workflow_kit/common/contracts/__init__.py"                  ← v0.5.7.1+ 필수
#   → "workflow_kit/common/schemas/__init__.py"                    ← v0.5.7.1+ 필수
```

수정 후 재빌드. 회귀: `wk check-packaging`.

> **v1.8.1 (TASK-2026-09-01-main-001)**: 이 결함족은 **세 번** 났다 —
> `common.{state,contracts,schemas}` (v0.5.7.1) · `tools` (v1.1.7) · `cli` (v1.8.0,
> 실제로 실려 나갔다). 이제 사람이 위 명령을 기억하지 않아도 게이트가 먼저 잡는다:
>
> - `tests/check_deployed_layout.py` **case 5** — 디스크의 하위 패키지와
>   `[tool.setuptools] packages` 를 매 게이트마다 양방향 대조 (wheel 불필요).
> - `wk check-packaging` — `REQUIRED_IMPORTS` 가 손 목록이 아니라 **디스크 파생**이고,
>   자식 프로세스는 `PYTHONPATH` 를 떨군 격리 환경에서 돈다. 이전에는
>   `PYTHONPATH=workflow-source` 로 부르면 격리 venv 가 소스 트리를 보고, pip 이
>   `.egg-info` 때문에 wheel 설치를 아예 건너뛴 채 **PASS** 를 줬다.
> - `wk release-dist --apply` 는 빌드 전에 `build/` 와 `standard_ai_workflow.egg-info/`
>   를 지운다. 잔재가 있으면 `include_package_data`(pyproject 설정에서 기본 **True**)가
>   낡은 `SOURCES.txt` 를 읽어, 선언되지 않은 파일까지 wheel 에 싣는다 — 로컬 산출물과
>   CI 산출물이 갈리는 자리다.

### 3.2 `twine check` 가 README 파싱 실패

원인: `readme = "README.md"` 인데 빌드 시점에 README 가 표준 CommonMark 가 아님 (v0.5.7 기준 OK).
해결: README.md 의 표/코드블록 CommonMark 호환 점검.

### 3.3 Release page 가 draft 로 생성됐을 때

```bash
gh release edit "v<X>.<Y>.<Z>" --repo "$REPO" --draft=false
```

## 4. 회귀 (Reference)

| release | wheel / sdist | release page | 비고 |
|---|---|---|---|
| v0.5.0-beta | local only | ✅ |  |
| v0.5.1 / 5.2 / 5.3 / 5.4 | (wheel build 까지만, 미배포) | (release page 없음) |  |
| v0.5.5-beta | tag only | ❌ (소급 정정 가능) | Phase 11 pilot |
| v0.5.6-beta | tag only | ❌ (소급 정정 가능) | P0 enforcement (validator + delegator) |
| v0.5.7-beta | **GitHub Release + wheel/sdist** | ✅ (2026-06-08) | v0.5.7 wheel packaging 도입 |
| v0.5.7.1-beta | (wheel packaging fix) | (v0.5.7 에 통합) | state/contracts/schemas wheel 누락 fix |
| v0.5.8-beta | GitHub Release | (v0.5.7.1 직후) | interactive harness picker + packaging smoke automation |
| v0.5.9-beta | GitHub Release | ✅ | wire 가이드 §7/§8/§9 보강 |
| v0.5.9.1-beta | GitHub Release | ✅ | wire 가이드 §3 sub_payloads fix + 회귀 test |
| v0.5.10-beta | GitHub Release | ✅ (2026-06-08) | choose_roles sub.delegation_id parent-prefix spec 정합 |
| v0.5.11-beta | GitHub Release | ✅ (2026-06-09) | Mavis engine hook (§6.5) + ADR 정식 기록 + 비대화형 가이드 보강 |
| v0.6.0-beta | GitHub Release | (planned) | LLM wiki layer git-tracked (ai-workflow/wiki/) |
| v0.6.0.1-beta | GitHub Release | ✅ (2026-06-12) | memory/active/ rename + bootstrap --enable-wiki + 6 harness wiki/ stub (P1.5) |
| v0.7.0~v0.7.62 | 누적 follow-up batch — AIDLC Extension 시스템 + 9-Artifact + UOW + audit log + wiki 운영 cross-link + release pipeline 정식화 + mkdocs strict + consumer feedback metrics | ✅ | 95+ 신규 smoke test 누적. 회귀 표 v0.5.7~v0.6.0.1 사이는 follow-up batch 로 통합 표기 |
| v0.8.0-beta | GitHub Release | ✅ (2026-06-15 기준 추정, SemVer stable API frozen 시작) | Stable API frozen (2-year SemVer guarantee: v0.8.0 → v2.0.0). `deprecation 1st/2nd cycle` 정책 도입 |
| v0.8.1~v0.8.15 | mypy strict 단계적 격상 cumulative (19 file clean) | ✅ | spec §5.3 정공법 1 release = 1-2 file 격상. workflow_kit_cli 49 error 는 mypy 1.x 기준, 후속 |
| v0.8.10~v0.8.11 | read-only MCP manifest + transport | ✅ | phishing_keywords pre-existing fix 2 종 |
| v0.8.15 | release-dist 1-command + housekeeping (spec §9 9/12) | ✅ |  |
| v0.9.0-beta | **Phase 11 closed** + Phase 12 kickoff | ✅ (2026-06-18) | spec drift patch + release note + mypy config 정합 ([tool.workflow-doctor] section 분리) + deprecation 1st cycle 적용 (`phishing_federation_v4.fetch_federated_phishing_urls_v4` DeprecationWarning) |
| v0.9.1-beta | mypy workflow_kit_cli strict + release --full-auto + deprecation contract | ✅ (2026-06-18+) |  |
| v0.9.2-beta | purpose.md concept 흡수 (외부 reference 차용 정공법 1차 적용) | ✅ |  |
| v0.9.3-beta | deprecation 2nd cycle 적용 (`phishing_federation_v4.build_default_sources_v4`) | ✅ |  |
| v0.9.4-beta | R-A follow-up part 1 (state.json.purpose_digest 1-line 자동 생성) | ✅ |  |
| v0.9.5-beta | R-A follow-up part 2 (skill context load integration) | ✅ |  |
| v0.9.6-beta | R-A follow-up part 3 (wiki-event-sync R-A trigger) | ✅ |  |
| v0.10.0-beta | deprecation 1st + 2nd cycle 동시 종료 (SemVer major) | ✅ |  |
| v0.10.1-beta | skill-only entry mode + claude-code adapter (SemVer minor) | ✅ |  |
| v0.10.2-beta | delivery layer 확장 (claude-code 진입점 정정 + aider/goose/custom + self-bootstrap) | ✅ |  |
| v0.10.3-beta | wiki file deletion cascade cleanup (R-A follow-up cycle 2) | ✅ | 2026-06-24 release note 기준 본문 drift 발생 (CHANGELOG.md 본문) |
| v0.10.4-beta | **CodeWhale 10번째 하네스** (commit `cf0060d`, 2026-07-03) | ✅ (release note 정정, 2026-07-18) | 단일 SKILL.md overlay (Constitution handles verification/parallelism/context) |
| v0.11.0-beta | two-step CoT ingest (R-A follow-up cycle 3) — `workflow_kit.common.purpose_ingest` helper (5 함수 + 5 dataclass) + 3 skill context load + dispatcher `ingest-purpose` + 6 acceptance test | ✅ |  |
| v0.11.1-beta | graph insights (R-A follow-up cycle 4) — `workflow_kit.common.purpose_graph` helper (6 함수 + 7 dataclass) + dispatcher `graph-insights` + 8 acceptance test | ✅ |  |
| v0.11.2~v0.11.10 | 누적 mypy strict 격상 21→35 file (cycle 3~26단계) + Layer 1/Layer 2 mypy defense + release pipeline 자동화 + consumer metrics | ✅ |  |
| v0.11.11-beta | mypy strict CI 통합 (`.github/workflows/mypy-strict.yml` + dev extra `mypy==2.1.0`) | ✅ |  |
| v0.11.12-beta | mypy strict release-time gate (`cmd_validate` 5번째 source `mypy`) | ✅ |  |
| v0.11.13-beta | mypy CI cross-verify (Layer 1 ↔ Layer 2 정합 advisory, `_cross_verify_ci_mypy`) | ✅ |  |
| v0.11.14-beta | release-status dispatcher (신규 `workflow_kit/release_status.py` + subcommand 36) | ✅ |  |
| v0.11.15-beta | release summary 1-line (jq-friendly verdict) | ✅ |  |
| v0.11.16-beta | release-status --auto-bump 확장 | ✅ |  |
| v0.11.17-beta | (cumulative) | ✅ |  |
| v0.11.18-beta | **FULL mypy strict 도달** 공식 release — 누적 35→54 file clean, 48→0 errors (-48) | ✅ (2026-06-30) | commit `4253eed` 12 file 일괄 격상. CI mypy-strict workflow passing |
| v0.11.19-beta | 1st batch 4 skill stable (session-start / doc-sync / validation-plan / code-index-update) | ✅ | 누적 stable=4 |
| v0.11.20-beta | 2nd batch 4 skill stable (backlog-update / merge-doc-reconcile / workflow-linter / project-status-assessment) + 2 latent bug fix | ✅ | 누적 stable=8 |
| v0.11.21-beta | 3rd batch 1 skill stable (robust-patcher) — `workflow_kit/common/schemas/patcher.py` + `scripts/run_robust_patcher.py` + 5 smoke test | ✅ (2026-07-02) | 누적 stable=9. release URL: <https://github.com/ykylee/standard_ai_workflow/releases/tag/v0.11.21-beta> |
| v0.11.22-beta | **ADR-005 Memory Index Phase 1~3d** 8 release + ADR-006 retrospective 자리 박기 | ✅ | Phase 12 운영 지능화 기반 |
| v0.13.0~v0.13.3-beta | Quality Dashboard, telemetry, self-recovery, wiki↔memory bidirectional link | ✅ | Operational Intelligence 1차 close-out |
| v0.14.0~v0.15.0-beta | append-only memory layout + 2-cycle deprecation 안정화 | ✅ (2026-07-17) | v0.15.0은 `.bak` drop breaking release |
| v0.15.1~v0.15.15-beta | dashboard·harness·sample·README·설치·quickstart cross-check와 stale 정정 | ✅ (2026-07-18) | 누적 20종 smoke PASS; v1.0.0 진입 평가 준비. tag `v0.15.15-beta` push + gh release create 완료 |
| v1.0.0~v1.2.1 | v1.0.0 정식 진입 + 플러그인 채널 전환 + stable 표기 정리 | ✅ | tag 에서 `-beta` 접미사 제거 (§2.2). `v1.2.0-beta` 가 옛 표기의 마지막 |
| v1.3.0 | 배포 일관성·멱등성 gap 4개 + wiki L2 축 + OKF v0.2 이행 | ✅ (2026-08-20) | `feat(okf)!` 를 **minor** 로 판단한 첫 사례 — 근거는 §1.5 |
| v1.4.0 | 소유권 4번째 분류 '포크됨' + 혼합 표기 축 완결(생성기·코퍼스) + CI red 2건 해소 | ✅ (2026-08-24) | `!` 3건에 §1.5 4문항 적용 → **minor**. 공개 시그니처 변경 0 · 진입점 제거 0 · 별칭 17/17 유지 |
| v1.5.0 | ADR-027 로드맵·마일스톤·WBS 층 + SDLC 온보딩 기본 + overlay 위임 선언 | ✅ (2026-08-25) | `feat(roadmap)!` 에 §1.5 4문항 적용 → **minor**. 동결 표면 밖 · 옛 인자 rc=0 수용 · 출력 key 유지 · roadmap 부재 additive |
| v1.6.0 | Windows 플랫폼 결함 축 — emit 해석기 플랫폼 분기(`python_launcher`) + emit PYTHONPATH target 레이아웃 판정 + doctor `kit_resolution` + `safe_relpath` POSIX | ✅ (2026-08-25) | 커밋 타입은 전부 fix 지만 §1.5 판정 **minor** — 새 공개 모듈 + doctor 신기능 + payload 키 추가. 시그니처 파괴 0 · 진입점 제거 0 · 산출물 소비 불가 0. 체크인 payload 는 posix 고정 (Windows 플러그인 채널은 `python3` 별칭 필요) |
| v1.8.0 | 지원 하네스 개편(gemini-cli 종료 · antigravity 신설) + 탐침의 침묵 4곳 제거(사본 0 채널 · grok 설치본 선언 읽기 · codex 경유지 휘발 · **자기 사본 대조**) + backlog-update 데이터 손실 수정 + 문서 버전 고착 수리 | ✅ (2026-08-31) | §1.5 판정 **minor** — 시그니처 파괴 0 · 명령 제거 0 · 기존 산출물 소비 가능. 다만 `--harness gemini-cli` 가 rc=0→rc=2 로 바뀐다(반대 근거를 노트 §0.1 에 명시) |
| v1.7.0 | 계층별 회귀 실행 계약 축 (ADR-028) — meta-watch 러너 내장(채취+판정) + `WATCHES_ALL_REASON` 어휘 + 좁은 선언 7건 소탕 + mcp 2.1.1 대응(importlib 동적 해석, latest_2x 핀 2.1.1) | ✅ (2026-08-28) | §1.5 판정 **minor** — 러너 신기능 + 새 공개 모듈(`meta_watch`) + 어휘 신설. 시그니처 파괴 0 · 진입점 제거 0 · runner JSON 은 `meta_watch` 키 추가만. 게이트는 축소하지 않는다 (main-004 기각 불변) |
| v1.8.1 | `workflow_kit.cli` 가 wheel 에 실린다(v1.8.0 소비자 실고장) + 패키징 선언 누락 결함족을 디스크 대조로 마감(`check_deployed_layout` case 5 · `check_packaging` 디스크 파생) + 문서 스탬프 기대값을 리터럴에서 git 파생으로 | ✅ (2026-09-01) | §1.5 판정 **patch** — 공개 API 시그니처 변경 0 · 진입점 제거 0 · 산출물 형식 변경 0. 수리 2건뿐이지만 하나는 소비자에게 실제 고장이었다 |
| v1.9.0 | 발행 게이트가 필수 CI 워크플로 전수(`smoke`·`mypy-strict`·`os-matrix`·`mcp-sdk-matrix`)를 HEAD sha 로 조회해 **기본 차단** + `backlog-update` 의 `done` 강등이 이미 기록된 완료를 취소하지 않는다 | ✅ (2026-09-02) | §1.5 판정 **minor** — 공개 API **추가** 2건(`verify_required_ci` · `REQUIRED_CI_WORKFLOWS`), 제거·시그니처 변경 0 · 산출물 형식 변경 0. `release --apply` 의 기본 엄격도가 넓어진다(CI green 대기 필요, escape hatch 는 `--skip-ci-verify` 명시) |
| v1.9.1 | `session-start` 의 상태 불일치 경고가 handoff 를 하루치 backlog 가 아니라 **task corpus 전수**와 대조한다 (분모·ID 키·차집합 설명 3겹 교정) | ✅ (2026-09-03) | §1.5 판정 **patch** — 공개 API **추가** 3건(`collect_task_corpus_status` · `diff_state_lists` · `STATE_CONFLICT_MARKER`), 제거·시그니처 변경 0 · 산출물 형식 변경 0 (`warnings` 는 그대로 `list[str]`). 경고 **문안**이 바뀐다 — 리터럴로 매칭하던 소비자는 `STATE_CONFLICT_MARKER` 를 쓴다 |

> 회귀 표의 시점은 *적용 release* 기준. *GHRelease 본문 작성일*은 `gh release view` 로 확인 권장. v0.7.x follow-up batch 와 v0.8.x mypy 격상 구간은 follow-up batch 단위로 통합 표기.

## 다음에 읽을 문서

- [릴리스 노트 디렉토리](https://github.com/ykylee/standard_ai_workflow/tree/main/workflow-source/releases/)
- [릴리스 노트 v3.2.0](./../workflow-source/releases/Beta-v3.2.0.md)
- [현재 릴리스 노트 v3.16.4](./../workflow-source/releases/Beta-v3.16.4.md)
- [이전 릴리스 노트 v3.1.0](./../workflow-source/releases/Beta-v3.1.0.md)
- [Python wheel 릴리스 자산 v3.2.0](https://github.com/ykylee/standard_ai_workflow/releases/tag/v3.2.0)
- [Maturity Matrix](https://github.com/ykylee/standard_ai_workflow/blob/main/workflow-source/core/maturity_matrix.json)
- [설치·사용 가이드](./INSTALLATION_AND_USAGE.md)
- [Project Profile](./PROJECT_PROFILE.md)
