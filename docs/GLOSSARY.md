# Project Glossary & Cross-Reference Index

- 문서 목적: 프로젝트 핵심 도메인 용어의 정의와 정본 문서 · 구현 소스 · 검증 테스트 경로를 1:1로 연결하여 탐색 비용을 줄인다.
- 범위: 워크플로우 허브, 오케스트레이션, 하네스 부트스트랩, 배포 탐침, 테스트 게이트, 지식/문서 도구
- 대상 독자: 개발자, AI 에이전트, 프로젝트 온보딩 담당자
- 상태: active
- 최종 수정일: 2026-12-02
- 관련 문서: [Document Index](./DOCUMENT_INDEX.md), [Code Index](./CODE_INDEX.md), [Product](./../PRODUCT.md)

> [!TIP]
> 에이전트는 `wk glossary --query <키워드>` 로 용어에 연결된 문서·소스·테스트 경로를 바로 조회할 수 있습니다. 경로 무결성은 `wk glossary --verify` 및 `check_glossary.py` 가 검증합니다.

## 1. 허브 · 세션 · 오케스트레이션

### 워크플로우 허브 (Workflow Hub)
- **별칭**: Hub, Python Hub, Go Hub, hub-go
- **정의**: task · handoff · 이력 · 로드맵 · 공유 지침 · 위키의 정본을 관리하는 중앙 서버 및 웹 UI (Python/Starlette 및 Go/SQLite·Postgres 이중 구현).
- **문서**: `workflow-source/core/hub_spec.md`, `workflow-source/core/hub_go_spec.md`, `docs/HUB_OPERATIONS.md`
- **소스**: `workflow-source/workflow_kit/hub/app.py`, `workflow-source/workflow_kit/hub/tools.py`, `workflow-source/workflow_kit/hub/ui.py`, `workflow-source/workflow_kit/hub/static/hub.js`, `hub-go/cmd/workflow-hub/main.go`, `hub-go/internal/httpapi/ui.go`
- **검증**: `workflow-source/tests/check_hub_core.py`, `workflow-source/tests/check_hub_ui.py`, `workflow-source/tests/check_hub_screens.py`

### 콜사인 (Callsign)
- **별칭**: callsign, principal, 사람 콜사인, 에이전트 콜사인
- **정의**: 허브에서 사람과 에이전트를 구분해 권한·배정·세션 이력을 귀속시키는 프로젝트 단위 식별자.
- **문서**: `workflow-source/core/hub_spec.md`, `workflow-source/core/hub_workflow_standard.md`
- **소스**: `workflow-source/workflow_kit/hub/store.py`, `workflow-source/workflow_kit/hub/static/hub_orch.js`, `hub-go/internal/store/store.go`
- **검증**: `workflow-source/tests/check_hub_core.py`, `workflow-source/tests/check_hub_ui.py`

### PC 중계 · 오케스트레이션 (PC Relay · Orchestration)
- **별칭**: relay, 오케스트레이터, inbox, A2A, 승인 요청
- **정의**: 허브 오케스트레이터의 세션 띄우기·배정·확인 요청을 각 PC 로컬 런타임으로 전달하고 사람 승인을 거치는 실행 경계 시스템.
- **문서**: `workflow-source/core/hub_orchestration_spec.md`, `docs/HUB_OPERATIONS.md`
- **소스**: `workflow-source/workflow_kit/relay/cli.py`, `workflow-source/workflow_kit/relay/runner.py`, `workflow-source/workflow_kit/relay/ui.py`, `workflow-source/workflow_kit/hub/a2a.py`, `hub-go/internal/relay/adapters.go`, `workflow-source/workflow_kit/hub/static/hub_orch.js`
- **검증**: `workflow-source/tests/check_hub_orch.py`, `workflow-source/tests/check_hub_orch_assign.py`, `workflow-source/tests/check_go_assets_sync.py`

### 허브 클라이언트 (Hub Client)
- **별칭**: hub_client.py, outbox, 보낼편지함, 세션 캐시
- **정의**: 표준 라이브러리만으로 동작하며 허브 도구 호출, 오프라인 보낼편지함 적재, 세션 브리핑 캐시를 담당하는 저장소 로컬 클라이언트.
- **문서**: `workflow-source/core/hub_spec.md`, `docs/HUB_OPERATIONS.md`
- **소스**: `workflow-source/workflow_kit/hub/client/hub_client.py`, `hub-go/internal/assets/`
- **검증**: `workflow-source/tests/check_hub_bootstrap.py`, `workflow-source/tests/check_go_assets_sync.py`

## 2. 계획 · 결정 · 지식

### 결정 변경 (DCR)
- **별칭**: Decision Change Request, ADR, 지식·결정 공유
- **정의**: 프로젝트의 설계 결정이나 규칙을 변경하기 위해 제안하고 소유자 승인을 거쳐 ADR로 확정하는 거버넌스 절차.
- **문서**: `workflow-source/core/hub_knowledge_decisions_spec.md`, `workflow-source/core/hub_spec.md`
- **소스**: `workflow-source/workflow_kit/hub/static/hub_decide.js`, `hub-go/internal/store/knowledge.go`, `workflow-source/workflow_kit/hub/store.py`
- **검증**: `workflow-source/tests/check_hub_screens.py`, `workflow-source/tests/check_hub_ui.py`

### 로드맵 · WBS (Roadmap · WBS)
- **별칭**: milestone, 마일스톤, 진척 띠, WBS 게이트
- **정의**: 마일스톤과 세부 작업(WBS)으로 프로젝트 진척을 구조화하며 task 생성 시 로드맵 연결 또는 면제(`exempt`) 선언을 강제하는 기준.
- **문서**: `workflow-source/core/workflow_kit_roadmap.md`, `docs/planning/`
- **소스**: `workflow-source/workflow_kit/common/state/roadmap.py`, `workflow-source/workflow_kit/bootstrap_lib/roadmap_seed.py`, `hub-go/internal/judge/roadmap.go`
- **검증**: `workflow-source/tests/check_roadmap_state_generated.py`, `workflow-source/tests/check_roadmap_bootstrap_seed.py`

### 주장 트리 · 계획 게이트 (Claim Tree · Plan Gate)
- **별칭**: plan_md, decision_states, plan-import, plan_inbox
- **정의**: task의 `plan_md`에 주장과 미결 결정을 구조화해 기록하고, 열린 결정이 남으면 `done` 종료를 차단하는 검증 게이트.
- **문서**: `workflow-source/core/plan_workbench_spec.md`
- **소스**: `workflow-source/workflow_kit/common/plan_mcp.py`, `hub-go/internal/judge/plan.go`, `hub-go/internal/judge/state_build.go`
- **검증**: `workflow-source/tests/check_plan_gate.py`, `workflow-source/tests/check_plan_import.py`, `workflow-source/tests/check_plan_claims.py`, `workflow-source/tests/check_plan_mcp_tools.py`

### 워크벤치 (Plan Workbench)
- **별칭**: workbench, 브라우저 계획·진척 UI
- **정의**: 터미널 밖 브라우저에서 task 계획과 진척을 읽고 열린 결정에 응답하기 위한 로컬 웹 서버(현재 허브 전환 후 읽기 중심 동결).
- **문서**: `workflow-source/core/plan_workbench_spec.md`
- **소스**: `workflow-source/workflow_kit/workbench/server.py`, `workflow-source/workflow_kit/workbench/views.py`
- **검증**: `workflow-source/tests/check_workbench_live.py`, `workflow-source/tests/check_workbench_decide.py`

## 3. 하네스 · 부트스트랩 · 배포

### 하네스 · 오버레이 (Harness · Overlay)
- **별칭**: claude-code, codex, antigravity, opencode, minimax-code, grok-build, pi-dev, plugin_payload
- **정의**: 다양한 AI 코딩 에이전트 환경에 표준 워크플로우 규칙, 스킬, MCP 설정을 생성·주입하는 어댑터 계층.
- **문서**: `workflow-source/core/workflow_adoption_entrypoints.md`, `workflow-source/core/hub_harness_registry_spec.md`
- **소스**: `workflow-source/workflow_kit/bootstrap_lib/harnesses/__init__.py`, `workflow-source/workflow_kit/bootstrap_lib/harnesses/renderers.py`, `workflow-source/workflow_kit/plugin_payload.py`, `workflow-source/workflow_kit/bootstrap_lib/__main__.py`
- **검증**: `workflow-source/tests/check_agent_plugin_payload.py`, `workflow-source/tests/check_harness_overlay_consistency.py`, `workflow-source/tests/check_bootstrap.py`

### 엔트리 예산 (Entry Budget)
- **별칭**: entry_diet, entry_budget, 진입점 분량 예산
- **정의**: 세션마다 자동 로드되는 진입점 문서(`CLAUDE.md`, `AGENTS.md` 등)의 크기를 상한(8,192B) 이내로 제한해 초기 컨텍스트 낭비를 막는 규칙.
- **문서**: `workflow-source/core/global_workflow_standard.md`, `workflow-source/core/workflow_adoption_entrypoints.md`
- **소스**: `workflow-source/workflow_kit/bootstrap_lib/harnesses/entry_sections.py`, `workflow-source/workflow_kit/common/standard_rules.py`
- **검증**: `workflow-source/tests/check_entry_budget.py`, `workflow-source/tests/check_entry_diet.py`, `workflow-source/tests/check_standard_single_source.py`

### 배포 탐침 (Deploy Doctor)
- **별칭**: wk doctor, deploy_doctor, content drift, provenance
- **정의**: 배포된 플러그인·전역 설정·MCP 인터프리터·런타임 프로세스의 버전과 내용 일치 여부를 읽기 전용으로 진단하는 도구.
- **문서**: `workflow-source/core/workflow_deployment_idempotency.md`, `docs/INSTALLATION_AND_USAGE.md`
- **소스**: `workflow-source/workflow_kit/deploy_doctor.py`, `workflow-source/workflow_kit/deploy_doctor_specs.py`, `workflow-source/workflow_kit/deploy_doctor_content.py`, `workflow-source/workflow_kit/deploy_doctor_runtime.py`
- **검증**: `workflow-source/tests/check_deploy_doctor.py`, `workflow-source/tests/check_minimax_plugin_channel.py`

## 4. 품질 게이트 · 탐색 효율

### 정숙 구간 · WATCHES (Quiet Phase · meta-watch)
- **별칭**: run_all_checks, REQUIRES_QUIET_REPO, meta-watch, 로컬 게이트
- **정의**: 변경된 파일이 감시 대상(`WATCHES`)에 해당할 때만 검사를 실행(`--changed`)하고, 저장소 전역 상태를 읽는 검사는 병렬 구간 뒤 직렬로 격리 실행하는 테스트 러너 규약.
- **문서**: `docs/LOCAL_GATE.md`, `workflow-source/core/test_impact_tiering_spec.md`, `workflow-source/tests/README.md`
- **소스**: `workflow-source/tests/run_all_checks.py`
- **검증**: `workflow-source/tests/check_run_all_checks_lock.py`, `workflow-source/tests/check_no_repo_write.py`, `workflow-source/tests/check_warning_gate.py`

### 해요체 규율 (Screen Copy Register)
- **별칭**: screen copy, 반말 종결 금지
- **정의**: 웹 UI(`hub*.js`, `relay.js`)와 화면 노출 서버 메시지가 일관된 해요체로 작성되도록 강제하는 문구 검증 규칙.
- **문서**: `PRODUCT.md`, `DESIGN.md`
- **소스**: `workflow-source/workflow_kit/hub/static/hub_core.js`, `workflow-source/workflow_kit/relay/static/relay.js`
- **검증**: `workflow-source/tests/check_screen_copy_register.py`

### 코드 맵 · 아웃라인 리더 (Code Map · Smart Context Reader)
- **별칭**: code-map, tests-for, smart_context_reader, outline
- **정의**: 광역 grep 없이 심볼·줄 번호·연관 테스트(`WATCHES` 역인덱스)를 즉시 조회하고, 파일 전체 대신 목차(`outline`)만 먼저 읽는 탐색 절약 장치.
- **문서**: `workflow-source/core/global_workflow_standard.md`, `docs/CODE_INDEX.md`
- **소스**: `workflow-source/workflow_kit/common/code_outline.py`, `workflow-source/workflow_kit/common/code_map.py`, `workflow-source/workflow_kit/cli_commands_codemap.py`, `workflow-source/workflow_kit/common/read_only_bundle.py`
- **검증**: `workflow-source/tests/check_code_map.py`, `workflow-source/tests/check_smart_context_reader.py`

### OKF (Open Knowledge Format)
- **별칭**: okf-export, okf-import, 지식 번들
- **정의**: 프로젝트 위키와 지식 자산을 표준 번들로 내보내고(`okf-export`) 검증·가져오기(`okf-import`)하는 교환 형식.
- **문서**: `docs/DOCUMENT_INDEX.md`
- **소스**: `workflow-source/workflow_kit/okf_export.py`, `workflow-source/workflow_kit/okf_import.py`, `workflow-source/workflow_kit/cli_commands_okf.py`
- **검증**: `workflow-source/tests/check_okf_export.py`
