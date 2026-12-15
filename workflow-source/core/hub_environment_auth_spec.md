# Hub 환경 자격 증명 및 custom harness bridge — 계약 초안

- 문서 목적: Hub MCP 인증을 Hub별 OS 사용자 환경 credential과 project/callsign authorization으로 분리하는 additive 계약을 정의한다.
- 범위: DB schema, HTTP/MCP 인증·인가, credential lifecycle, 선택 클라이언트 stdio bridge, custom harness 적용과 Git 소유권 규칙.
- 대상 독자: Python/Go Hub 구현자, bootstrap/client 구현자, caller custom harness 운영자.
- 상태: implemented — Python/Go 구현과 적합성 검사가 반영됨 (3.15.0).
- 날짜: 2026-12-15.
- 관련 문서: [`hub_spec.md`](./hub_spec.md), [`hub_postgresql_spec.md`](./hub_postgresql_spec.md), [`../../docs/architecture/ADR-008-environment-scoped-hub-mcp-auth.md`](../../docs/architecture/ADR-008-environment-scoped-hub-mcp-auth.md), [`../../docs/planning/hub-environment-auth-requirements-2026-12.md`](../../docs/planning/hub-environment-auth-requirements-2026-12.md).

## 1. 불변 조건

1. 환경 = Hub 하나 × OS 사용자 프로필 하나. 다른 OS 계정과 Hub는 별도 environment다.
2. 환경 token은 `environment`만 인증한다. project, callsign, role 권한을 포함하지 않는다.
3. tool의 project scope는 매 호출에서 선택하고 `environment_grant` 및 현재 `callsign` 상태로 다시 확인한다.
4. 기존 호출 이력의 행위 주체, task owner, human approval, project role은 callsign이다. 환경 ID는 인증 출처/수명 주기를 추가로 기록한다.
5. 환경 등록만으로 grant는 생기지 않는다. 신규 환경은 관리자 승인 전까지 environment token 작업이 거절된다. 모든 매칭/미매칭/폐기 판정은 fail closed다.
6. token 원문과 pairing code 원문을 DB·로그·MCP 설정·git 경로에 저장하지 않는다.
7. Python Hub와 Go Hub는 schema, routes, response/error codes, MCP schemas, 권한, audit 결과가 같다.
8. 현재 callsign token 인증은 migration window 동안 보존한다. legacy token으로 처리된 요청은 기존처럼 callsign만 actor로 가진다.

## 2. DB schema

구현은 schema version 22에서 V23을 추가하고 V24에서 개발 환경 관리자 검토 상태를 더한다. 기존 환경은 기본 승인 상태로 유지하고 신규 등록만 `pending`으로 만든다. 양 runtime의 migration head는 동일하며, migrations는 PostgreSQL/SQLite 공통으로 transaction 안에서 수행한다.

| table | 칼럼/제약 |
|---|---|
| `environment` | `id` (`ENV-<ULID>`), `name`, `host_label`?, `client_label`?, `created_at`, `last_seen_at`, `revoked_at`, `version`, `approval_status` (`pending|approved`), `reviewed_at`?, `reviewed_by`? |
| `environment_credential` | `id`, `environment_id`, `token_hash` unique, `created_at`, `expires_at`?, `revoked_at`; hash만 저장 |
| `environment_grant` | `id`, `environment_id`, `project_id`, `callsign`, `created_by`, `created_at`, `revoked_at`; `(environment_id, project_id, callsign)` 활성 중복 금지, `(project_id,callsign)` callsign FK |
| `environment_pairing` | `code_hash` unique, `project_id`, `callsign`, `issued_by`, `created_at`, `expires_at`, `consumed_by_environment`?, `consumed_at`?, `revoked_at`?; 원문은 응답에서 한 번 |

`event`에 nullable `environment_id`를 추가하고 target kind에 `environment`, `environment_credential`, `environment_grant`, `environment_pairing`을 허용한다. project tool event의 `project_id`, `callsign`, `op`, before/after semantics는 유지한다. 환경 관리 audit은 project ID 없이 environment와 human admin/owner actor를 기록한다.

환경 표는 project bundle에 포함하지 않는다. Hub 간 이전은 project의 기존 callsign/task/wiki 자료만 옮기며 target Hub에서 environment credential과 grants를 다시 만든다. web/admin `hub_token`, relay `relay_host`, human browser session은 이 schema와 분리한다.

## 3. 인증 주체 구성

### 3.1 Environment credential

Bearer token hash를 `environment_credential`에서 constant-time 검증한다. credential 또는 parent environment의 `revoked_at`이 있거나 `expires_at <= now`면 401 `invalid_environment_credential`이다. 유효한 token은 아직 project Principal이 아니다.

project-scoped route에는 아래 선택자가 필요하다:

```http
Authorization: Bearer <environment-token>
X-Hub-Project: P-<ULID>
X-Hub-Callsign: <callsign>
```

identity 선택자는 HTTP header에서만 받는다. query, URL, MCP tool arguments, body 값은 권한 문맥으로 사용하지 않는다. 이 값은 secret이 아니지만 호출/로그의 잘못된 전달을 피하려고 표준 request log에는 쓰지 않는다.

인증 순서:

```text
token hash -> active environment + credential
           -> required project/callsign headers
           -> active environment_grant
           -> same-project active callsign + current approval/role
           -> project-scoped Principal(project_id, callsign, role, environment_id)
           -> existing tool authorization
```

| 실패 | HTTP | error |
|---|---:|---|
| unknown/revoked/expired token | 401 | `invalid_environment_credential` |
| pending environment | 403 | `environment_pending_approval` |
| project/callsign selector missing or malformed | 400 | `identity_required` |
| grant absent/revoked or project/callsign mismatch | 403 | `environment_grant_required` |
| callsign revoked or approval removed | 403 | existing callsign forbidden error |

### 3.2 Legacy credential

기존 callsign token은 기존 `Store.authenticate` 결과로 직접 처리한다. environment selector가 있어도 기존 token의 Principal을 다른 project/callsign으로 바꾸지 않는다. 충돌하거나 불일치하는 selector가 legacy token에 오면 거절한다. `hub_whoami` 응답에는 `credential_kind=environment|callsign`을 추가해 전환 상태를 확인할 수 있게 한다.

## 4. HTTP API / MCP 계약

MCP와 HTTP가 같은 도구 handler를 사용한다는 `hub_spec.md` 불변 조건을 유지한다. stdio bridge를 위해 다음 route를 추가한다:

| Route/tool | 인증/권한 | 계약 |
|---|---|---|
| `POST /v1/environments/register` | 인증 없음, rate limited | 환경 메타데이터 검증 → `pending` 환경과 credential hash 생성 → `{environment_id, approval_status, token}` 반환. grant 없음. token 원문은 이 응답에서 한 번 |
| `GET /api/environments` | 허브 system admin | token 원문 없이 개발 환경·연결 수·검토 상태 목록 |
| `POST /api/environments/{id}/decision` | 허브 system admin | pending 환경을 승인하고 검토자·시각 및 audit event 기록. 이미 검토한 건은 409 |
| `hub_environment_pairing_create(project, callsign, ttl)` | 해당 project의 승인된 human owner | callsign scope를 고정한 one-time code 발급; code 원문 한 번 반환 |
| `hub_environment_pair(code)` | valid environment token, 아직 grant 없어도 허용 | code hash compare + expiry/Hub/project/callsign 확인 + 소비 + grant 생성 원자 처리. 재사용/경합 loser는 거절 |
| `hub_environment_grant_list` | 환경 token(자기 grants) 또는 project owner(해당 project) | 원문 code/token 제외한 연결 목록 |
| `hub_environment_grant_revoke(id)` | environment 본인 또는 해당 project owner | 한 grant만 revoke; optimistic version check |
| `hub_environment_credential_rotate` | environment token, 로컬 CLI 전용 direct tool route | 새 token 한 번 반환; 기존 credential은 최대 10분 뒤 만료되어 저장 실패 시 복구 여지를 둠 |
| `hub_environment_revoke(id)` | 환경 본인 또는 로그인한 system admin | environment와 모든 credentials/grants 즉시 revoke |
| `GET /v1/tools` | environment token + project/callsign headers + grant | 현재 동일 `ToolSpec` registry를 MCP `tools/list`와 같은 형식으로 반환 |
| `POST /v1/tools/<name>` | 같은 identity check | 기존 handler 호출; body가 identity를 덮어쓰지 못함 |

환경 등록은 grant를 만들지 않는다. 새 project registration은 인증된 environment credential로 기존 `hub_project_register`를 호출하면 project, owner callsign, environment grant를 한 트랜잭션에서 생성한다. 이 응답에는 `credential_kind=environment`와 `environment_id`를 주고 callsign token은 반환하지 않는다. 인증되지 않은 기존 bootstrap의 `hub_project_register`는 기존 callsign token 응답을 유지한다. 기존 project에는 승인된 human owner의 일회성 pairing 흐름을 쓴다.

pairing code는 특정 Hub ID, project/callsign, 만료 시각, 허용 발급자에 묶인다. 최소 128-bit 무작위 값을 만들고 hash만 저장한다. code 원문이 외부와 공유된다는 점을 알리는 화면 경고, 짧은 만료, 사용/발급 rate limit, 즉시 revoke, append-only event를 갖는다.

## 5. 로컬 stdio credential bridge

### 5.1 연결 모델

선택 클라이언트는 local process `python -m workflow_kit.hub.client.mcp_stdio` (실제 module name은 package layout 검증 뒤 고정)를 표준 stdio MCP server로 실행한다. bridge는 config의 비밀 없는 `WORKFLOW_HUB_URL`, `WORKFLOW_HUB_PROJECT`, `WORKFLOW_HUB_CALLSIGN`과 Hub별 OS profile credential store를 읽는다.

bridge가 처리할 MCP surface는 tools만이다:

- `initialize` / protocol negotiation, `notifications/initialized`
- `tools/list` → authenticated `GET /v1/tools`
- `tools/call` → authenticated `POST /v1/tools/<name>`
- stdio에는 JSON-RPC response만 출력한다. 진단/오류 문구는 stderr, token과 header 원문은 출력 금지.

bridge는 MCP SDK를 새 dependency로 요구하지 않는다. 표준 라이브러리 transport와 JSON parser를 사용하고 Hub 선택 클라이언트와 같은 version handshake/size limit/error mapping을 지킨다. tool annotations와 input/output schema는 Hub response를 그대로 전달한다. `resources/*`, prompts, sampling, roots 기능은 선언/forward하지 않는다.

bridge의 credential lookup key는 공개 Hub URL이 아닌 canonical `hub_id`다. 처음 URL만 아는 신규 등록 전에는 profile에 URL→hub_id alias를 둔 뒤 등록 응답을 저장한다. URL이 같은 여러 Hub instance와 Hub 주소 변경을 구별한다.

### 5.2 Config contract

프로젝트 MCP entry에는 다음만 둔다:

```text
command: trusted local workflow-kit launcher
args: stdio bridge subcommand
env: WORKFLOW_HUB_URL, WORKFLOW_HUB_PROJECT, WORKFLOW_HUB_CALLSIGN
```

`env` 값은 repo relative config에서 공유할 수 있다. HOME, token file path, token 원문은 config에 넣지 않는다. Claude Code helper/trust 정책, Codex project config, MiniMax project `.mcp.json`, Antigravity workspace stdio config는 각각 해당 client가 지원하는 표준 위치에서 adapter가 생성한다. 사용자 global config는 자동 덮어쓰기하지 않는다.

### 5.3 실패 동작

- credential profile 없음/불안전/읽기 실패 → bridge는 stderr에 안전한 원인 코드를 쓰고 MCP initialize를 실패시킨다.
- Hub offline → stale tool list/가짜 tool success를 반환하지 않는다.
- 401/403 → 원인을 분리해 client가 연결 실패를 표시하도록 전달; 자동으로 legacy token이나 다른 callsign으로 fallback하지 않는다.
- oversized response/unknown protocol frame → bounded error; stdout에 non-JSON diagnostics 금지.
- project/callsign 값은 config에서 오고 tool args에서 재선택할 수 없다.

## 6. Custom harness 파일 소유권

기존 `--harness custom`은 `.workflow-kits/custom/SKILL.md` neutral reference를 생성한다. additive compatibility로 다음 경로를 제공한다:

```text
.workflow-kits/custom/standard/ENTRY.md       # kit-managed, versioned
.workflow-kits/custom/project/INSTRUCTIONS.md # caller-owned, team-tracked
.workflow-kits/custom/local/.gitignore        # ignores host-specific files below local/
.workflow-kits/custom/local/INSTRUCTIONS.md   # host-only seed, ignored
```

- `standard/`만 bootstrap/upgrade가 업데이트한다.
- `project/`는 seed 생성만 한 뒤 모든 upgrade/`--force`에서 보존한다. caller는 표준 원칙을 복사하지 않고 project 전용 규칙과 custom harness wire-up만 적는다.
- `local/`은 기본 `.gitignore`이며 machine paths만 둔다. token은 여기에 두지 않고 global credential profile에서 bridge가 읽는다.
- `standard/ENTRY.md`가 standard → project → local load 순서를 설명한다. caller가 각 파일을 하네스가 제공하는 prompt/context loader에 연결한다. scaffold는 하네스 설정을 직접 수정하지 않으며 전용 renderer는 별도 구현 범위다.
- 기존 `SKILL.md`는 현 파일을 덮거나 자동 이동/병합하지 않는 legacy entry reference다.
- harness global/project configuration의 파일 일부에 직접 text append하지 않는다. caller adapter config는 kit-managed config와 분리된 파일 또는 harness가 지원하는 include/import 기능을 사용한다.
- generated/project/local file ownership는 setup manifest에 구분하여 기록한다. tracked project files만 Git에 커밋하고 secret 및 host-local config는 무시한다.

## 7. Credential 저장소

저장소 경로는 OS user-data convention 및 Hub ID scope를 만족해야 한다:

| OS | 기본 경로 후보 | 보호 |
|---|---|---|
| Linux | `${XDG_CONFIG_HOME:-~/.config}/workflow-hub/credentials.json` | dir 0700, file 0600 |
| macOS | `~/Library/Application Support/WorkflowHub/credentials.json` | 사용자 소유 dir, group/other 접근 차단; Keychain adapter는 후속 선택 |
| Windows | `%LOCALAPPDATA%\WorkflowHub\credentials.json` | 현재 user SID만 허용하는 DACL 검증; 권한 축소 실패면 발급 완료하지 않음 |

한 JSON document 안에는 Hub ID별 credential profile만 둔다. atomic temp write → flush/fsync → replace, restrictive create mode, symlink/reparse point 검사를 적용한다. Windows ACL와 macOS/Linus 디렉터리 정책은 요구사항의 host matrix로 실측한다. DB에는 그 파일 위치를 저장하지 않는다.

## 8. 이전·호환

1. 새 DB migration은 additive이며 기존 callsign token hash를 삭제하지 않는다.
2. 기존 token으로 접속하는 MCP direct HTTP는 legacy path로 계속 동작한다.
3. 새 setup은 environment 등록 → token secure store 저장/읽기 재검증 → project pairing → stdio bridge 왕복 → legacy token 폐기 순서다.
4. rollback은 environment grant/credential을 revoke하고 기존 callsign token을 되살리는 방식이 아니다. 기존 token이 아직 유효하면 owner가 그 상태로 유지한다.
5. 모든 client/Hub 경로에서 old/new token 혼용을 허용하되, 한 request에서 두 credential scheme을 함께 주면 거절한다.
6. deprecation 일정은 전환 성공률과 owner 결정 전까지 선언하지 않는다.

## 9. 검증 계약

Python/Go 공통 conformance cases:

1. unbound environment: tools/list와 모든 project tool deny.
2. two projects + different callsigns: context isolation under concurrent calls.
3. revoked callsign and human approval change invalidate grant immediately.
4. pairing: owner authorization, expiry, wrong Hub, one-time consume race, replay, version conflict.
5. credential: hash-only, one-time display, 10분 rotation overlap, environment revoke, token output/log scan.
6. legacy callsign token behavior and direct MCP remain unchanged during migration.
7. `/v1/tools` schema exactly equals MCP `tools/list`; `/v1/tools/<name>` equals MCP `tools/call` result/error.
8. bridge protocol: initialize, list, call, errors, max payload, stdout purity; four client pilots verify actual process path.
9. credential profile: POSIX mode, Windows DACL, symlink/reparse, atomic-write interruption, corrupt profile, two OS accounts, same-user two projects.
10. custom upgrade: standard files advance; caller project files stay byte-identical even with `--force`; local adapter stays ignored; two fresh clones have equal tracked output; renderer output deterministic and has no repeated append.
11. project export excludes global credential tables. SQLite and PostgreSQL migration parity.
