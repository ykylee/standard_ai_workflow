# Hub MCP 환경 자격 증명 — 요구사항 초안

- 문서 목적: 프로젝트 콜사인별 MCP 토큰을 Hub별 OS 사용자 환경 자격 증명과 project/callsign 권한으로 분리한다.
- 범위: Hub MCP 인증, pairing, OS credential 저장, stdio bridge와 마이그레이션 요구사항.
- 대상 독자: Hub 구현자, 운영자, MCP 하네스 통합자.
- 상태: draft — ADR-008 제안 기반, owner review 전.
- 날짜: 2026-12-15
- 최종 수정일: 2026-12-15
- 관련 문서: [`../architecture/ADR-008-environment-scoped-hub-mcp-auth.md`](../architecture/ADR-008-environment-scoped-hub-mcp-auth.md), [`../../workflow-source/core/hub_spec.md`](../../workflow-source/core/hub_spec.md), [`../../workflow-source/core/hub_orchestration_spec.md`](../../workflow-source/core/hub_orchestration_spec.md).

## 1. 사용자 흐름

환경 경계는 **Hub 하나 × OS 사용자 프로필 하나**다. 같은 OS 계정의 여러 저장소와 하네스는 그 Hub 환경 자격 증명을 공유한다. 같은 머신의 다른 OS 계정과 다른 Hub는 별도 환경과 token을 가진다.

### 기존 프로젝트에 처음 연결

1. 사용자가 선택한 Hub 주소에서 환경을 등록한다. 등록 정보는 이름, 선택적 host/client 라벨뿐이고, 자동 탐지한 host/user 값은 신뢰 근거로 쓰지 않는다.
2. Hub는 환경 ID와 무작위 bearer token을 한 번만 반환한다. 이 환경은 grant 0개로 시작한다.
3. 셋업 클라이언트가 token을 해당 OS 사용자 프로필의 Hub별 credential store에 저장하고, 저장 성공을 확인한 다음에만 MCP client 구성을 낸다.
4. 승인된 project owner가 Hub 화면에서 project/callsign에 묶인 짧은 수명의 일회성 pairing code를 발급한다. 환경 사용자가 이를 교환하면 해당 조합의 grant 하나만 생긴다.
5. 저장소별 설정에는 Hub 주소, project ID, callsign, credential profile 참조만 둔다. bearer token은 저장소 파일이나 MCP JSON/TOML에 넣지 않는다.
6. 하네스는 로컬 stdio credential bridge에 붙는다. bridge가 프로필에서 token을 읽고 선택한 project/callsign으로 Hub의 token HTTP API를 호출한다.

### 새 프로젝트의 첫 owner

최초 project registration은 project, owner callsign, environment credential, 최초 grant를 한 트랜잭션으로 만든다. 응답은 token 원문을 딱 한 번 포함한다. 이 기존 first-owner 예외는 타 프로젝트에 대한 grant를 만들지 않는다.

## 2. 권한·인증 요구사항

| ID | 요구사항 |
|---|---|
| R1 | 환경 token은 오직 environment credential을 인증한다. token 자체에 project, callsign, role을 인코딩하지 않는다. |
| R2 | 모든 project-scoped 도구 요청은 선택된 `(project_id, callsign)`를 명시한다. 호출자가 MCP tool arguments로 identity를 덮어쓸 수 없다. |
| R3 | Hub는 활성 `(environment_id, project_id, callsign)` grant와 현재 callsign 존재·승인·role을 모두 확인한 뒤 기존 project-scoped `Principal` 을 만든다. 둘 중 하나라도 유효하지 않으면 거절한다. |
| R4 | grant는 현재 callsign 권한을 더하지 않는다. task assignment, owner 권한, human 승인, plan 결정 및 audit actor는 지금처럼 callsign에 귀속된다. |
| R5 | 환경 등록은 project 권한을 전혀 주지 않는다. pairing code는 project/callsign/만료 시각에 묶이고 한 번만 원자적으로 소비된다. |
| R6 | project 도구 이력에는 `callsign` 을 기존 actor로 기록하고 `environment_id` 를 추가한다. 환경 및 credential 관리 작업은 환경 ID와 사람 actor를 각각 감사한다. |
| R7 | 환경 revoke는 모든 credentials/grants를 즉시 끊고, grant revoke는 해당 project/callsign 연결만 끊는다. callsign revoke/승인 취소는 모든 environment grant를 무효화한다. |
| R8 | 인증 없이 token 발급만 가능한 환경 등록 endpoint는 rate limit, 반복 시도 감지, 발급 감사가 있다. 메타데이터는 권한 부여 근거가 아니다. |
| R9 | 기존 `--harness custom` 호환을 유지하면서, 특정 제품에 종속되지 않는 실행 껍데기와 표준 MCP stdio bridge 연결 계약을 제공한다. caller는 자기 하네스의 system prompt/context 로더에 표준 진입점과 project 확장을 연결할 수 있어야 한다. |
| R10 | kit 갱신 파일과 caller 편집 파일을 서로 다른 경로에 둔다. bootstrap/upgrade는 caller 소유 경로를 쓰거나 고치지 않는다. 사용자 변경은 같은 파일을 덮어쓰거나 텍스트 끝에 반복 append하는 방식으로 합치지 않는다. |
| R11 | caller extension은 팀 공유용 tracked 파일과 기기별 runtime 설정을 분리한다. 비밀, 절대 경로, 개별 MCP endpoint credential은 tracked custom extension에 들어가지 않는다. |

## 3. OS 사용자 credential profile

Hub별 credential profile은 환경 전역 한 곳에 token을 보관한다. OS 별 위치 결정은 구현 전 검증 대상이다. 기본안은 사용자 데이터 디렉터리 밑의 Hub ID별 credential 파일이다. 저장소 내 `.workflow-hub/env` 는 비밀 없는 환경 선택 설정만 유지한다.

- POSIX: 파일과 상위 디렉터리는 다른 사용자에게 읽기/탐색 권한이 없어야 한다(파일 `0600`, 디렉터리 `0700` 기준).
- Windows: 사용자 SID만 읽을 수 있는 ACL을 검사하고, 이를 적용/검증하지 못하면 저장·셋업을 완료로 보고하지 않는다.
- 원문 token은 발급 때 한 번만 출력하고 저장 이후에는 helper/stdio bridge 외 경로로 재출력하지 않는다.
- helper, MCP 설정, 프로세스 argv, config dump, 이벤트/로그, task/handoff, git diff/status에 token 원문을 쓰지 않는다.
- keychain backend는 대체 adapter로 가능하지만 첫 판의 필수 의존성이나 DB 계약이 되지 않는다.
- 쓰기 실패, 권한이 너무 넓은 파일, 깨진 credential profile은 fail closed 처리한다. 기존 유효 profile을 손상된 값으로 덮지 않는다.

## 4. 하네스 연결 계약

현재 하네스별 HTTP header 인증 경로가 균일하지 않다. 그래서 새 credential path의 기본 통합은 **하네스 표준 stdio MCP transport → 프로젝트별 로컬 bridge → Hub token API**로 한다. 이 경로에서 하네스 설정은 token을 읽거나 전달하지 않는다. project/callsign 선택자는 각 저장소의 비밀 없는 local MCP config에서 bridge에 전달한다.

bridge는 Python 표준 라이브러리만 쓰고 MCP의 `initialize`, `notifications/initialized`, `tools/list`, `tools/call` 및 사용 중인 protocol-version 협상을 지원한다. Hub의 도구 스키마 목록은 Hub 도구 레지스트리에서 얻는다. 실제 호출은 `/v1/tools/<name>` 으로 보내 MCP tool과 같은 handler/function, validation, `Principal`, 결과를 사용한다. 이 방식은 direct remote `/mcp` 설정을 쓰지 않는 harness adapter다.

| 하네스 | 현재 알려진 원격 HTTP 자격 증명 경로 | 새 경로 요구 |
|---|---|---|
| Claude Code | project `.mcp.json`의 environment expansion 및 `headersHelper`가 있다. helper는 연결 시 동적 헤더를 내며 project helper에는 사용자 shell credential env가 제거될 수 있어 프로필 저장소에서 직접 읽어야 한다. | stdio bridge를 호출하고 local env의 project/callsign만 넘긴다. project trust 승인 이전에는 token을 읽지 않는다. |
| Codex | `bearer_token_env_var`, 고정 `http_headers`, 현재 config reference의 `env_http_headers`가 있다. HTTP helper는 local HTTP 연결만 지원하므로 원격 Hub credential profile helper로 일반화할 수 없다. | stdio bridge로 direct HTTP 환경 변수 의존성을 없앤다. |
| MiniMax Code | `.mcp.json` remote HTTP header의 `${VAR}` 확장이 있고, 값은 MCode 프로세스 환경에서 온다. | stdio bridge로 shell/GUI 실행 환경에 token을 미리 올릴 필요를 없앤다. |
| Antigravity | 현재 MCP config의 HTTP `headers`는 정적 값, `env`는 local stdio 서버용이다. 기존 저장소의 2026-11 실측에서는 HTTP header environment expansion이 동작하지 않았다. 현재 공식 설정은 workspace `.agents/mcp_config.json`에서 stdio/HTTP 모두 지원한다. | stdio bridge를 사용해 token을 user config나 workspace HTTP header에 복사하지 않는다. |
| Grok Build 및 기타 | 기존 탐침에서 Grok HTTP header `${VAR}` 참조는 됐으나 tool invocation 및 현재판은 미확인. | setup adapter 지원을 별도 검증할 때까지 direct token 경로는 legacy로 두고 자동 지원 완료로 표시하지 않는다. |

### 4.1 custom harness 껍데기와 소유권 분리

현재 `--harness custom` 은 neutral `.workflow-kits/custom/SKILL.md` 한 파일과 caller wire-up 안내만 제공한다. 이를 다음 **서로 다른 소유 경로**로 확장한다:

```text
.workflow-kits/custom/
  standard/                 # kit 소유, bootstrap이 버전 갱신
    ENTRY.md                # 표준 진입 및 custom harness 연결 순서
  project/                  # caller 소유, kit은 생성 후 읽기만 함
    INSTRUCTIONS.md         # 팀 공유 규칙 및 harness 연결
  local/                    # 기기 소유, 기본 gitignore
    .gitignore              # local 하위 환경 전용 파일 제외
    INSTRUCTIONS.md         # 환경 메모; 비밀은 기록하지 않음
```

custom scaffold는 `standard/ENTRY.md` 에 표준 진입 순서와 연결 방법을 안내하고, caller가 `project/INSTRUCTIONS.md` 와 `local/INSTRUCTIONS.md` 를 각 하네스의 system prompt/context loader에 순서대로 연결한다. scaffold는 하네스 전역 설정 파일을 직접 수정하거나 prompt 내용을 append하지 않는다. 전용 renderer/CLI는 추후 별도 작업으로 둔다.

소유권 규칙:

- upgrade가 쓸 수 있는 경로는 `standard/` 뿐이다. `project/`는 create-only seed 뒤 읽기 전용이며, `local/`은 사용자 전용으로 `.gitignore` 된다.
- custom 경로 update에 `--force`를 적용해도 user-owned 파일은 보존한다. 바뀐 template은 새 파일 경로 또는 별도의 `.example` 로 제공한다.
- Hub policy 렌더 파일(`AGENTS.md`, `CLAUDE.md`의 Hub marker 영역)이나 하네스 전역 설정을 편집/append 하지 않는다.
- shareable project extension에는 상대경로와 표준화된 adapter key를 사용한다. 비밀과 host별 절대경로는 runtime local config 또는 OS user credential profile로 분리한다.
- 기존 `.workflow-kits/custom/SKILL.md`는 legacy alias/reference로 유지한다. 업데이트 과정에서 사용자 변경본을 새 구조로 자동 이동·병합하지 않는다.

이름이 충돌하지 않는 별도 소유 디렉터리를 쓰므로 kit 내용 갱신과 project customization이 같은 Git blob을 수정하지 않는다. 팀원이 각각 같은 standard baseline과 동일한 tracked extension을 받으며, local 파일만 각자 다르게 둔다.

**중요 제한:** stdio bridge는 credential file을 보관하는 OS user와 같은 권한으로 실행된다. 같은 OS 계정 권한으로 임의 shell을 실행할 수 있는 agent에 대한 격리는 보장하지 않는다. grant 최소화와 environment revoke가 서버 측 피해 한계를 만든다.

## 5. Hub API와 데이터 계약 초안

DB migration은 양 Hub runtime(Go/Python)의 같은 logical schema를 추가한다. 현 spec상 schema version 22에서 다음 판으로 additive migration한다. project export/import에서 환경 표는 제외한다.

| 표 | 역할 |
|---|---|
| `environment` | Hub 내 OS 사용자 환경의 표시 정보, 생성/마지막 사용, 폐기, version |
| `environment_credential` | 환경별 credential hash, 발급/만료/폐기 시각. token hash만 저장하고 token 원문 없음 |
| `environment_grant` | environment ↔ project/callsign 연결, 발급 actor/시각, revoke 시각 |
| `environment_pairing` | hash된 일회성 code, project/callsign, 발급 actor, 만료 및 consume 상태 |

MCP stdio bridge를 지원하기 위해 Hub에 다음 내부 client API를 둔다:

- `GET /v1/tools` — Bearer environment token과 `X-Hub-Project`, `X-Hub-Callsign`로 grant를 확인하고 같은 `ToolSpec` registry에서 MCP `tools/list`와 동등한 tool definitions를 반환한다.
- `POST /v1/tools/<name>` — 같은 헤더 인증·grant 검사를 거쳐 기존 handler를 실행한다. body는 선택된 identity를 바꿀 수 없다.
- 신규 bootstrap/관리 API: environment register, pairing code issue/redeem, grant list/revoke, credential rotate/revoke. 사람의 owner/admin 행위는 기존 계정 권한으로 재확인한다. 구체 path와 입력은 Hub spec에서 확정한다.

`event`에는 nullable `environment_id`를 추가하며 새로운 target kind를 둔다. `hub_token` web/admin 토큰, relay host token, 사람 웹 세션과 이 환경 credential은 별개다.

## 6. 이전 요구사항

1. 기존 callsign token 인증과 구 client는 migration 기간에 계속 유효하다.
2. 자동으로 callsign token을 environment token으로 승격하거나 여러 callsign token을 합치지 않는다. 기존 token의 복사 범위는 Hub가 알 수 없다.
3. 새 환경은 등록 → global profile 저장 확인 → project pairing → 새 MCP path 성공 확인 → 기존 callsign token 폐기 순서로 옮긴다.
4. 새/legacy token 모두 `Principal` 역할, project scope, task owner, audit semantics에 같은 기존 정책을 적용한다.
5. 회전은 새 credential 발급 → OS profile 저장 → 최대 10분 overlap 뒤 기존 credential 만료다. profile 저장에 실패해도 짧은 복구 시간이 남는다.
6. Hub export/import는 environment/credential/grant/pairing 데이터를 옮기지 않는다. 대상 Hub 환경은 별도로 등록·pairing한다.

## 7. 완료 기준과 검증

- 등록만 된 grant 0 환경은 어떤 project 데이터도 읽거나 쓸 수 없다.
- 한 환경이 두 project에서 각각 다른 callsign으로 연결돼도 concurrent request, session, task claim/list, handoff, audit의 identity가 서로 섞이지 않는다.
- pairing code 재사용, 만료, 잘못된 Hub, 다른 project/callsign 변경, revoke race는 grant 생성 없이 거부된다.
- environment revoke는 모든 연결에서 즉시 401/403, grant revoke는 선택된 연결만 실패하게 한다.
- legacy callsign token과 새 environment credential의 동시 사용, 새 client/구 client 혼합, DB 이전 후에도 기존 기능이 유지된다.
- Go/Python DB migration, route, error code, ToolSpec 목록, HTTP/MCP handler 결과가 동일하다.
- 실제 Codex, Claude Code, MiniMax Code, Antigravity client에서 stdio bridge discover/list/call 왕복을 확인하고 client 버전·서버 log로 실제 bridge 경로를 검증한다.
- POSIX mode 및 Windows ACL을 확인한다. 비밀 없는 project config, repository scan, MCP config, log, error, argv에 token이 없는 것을 확인한다.
- token profile이 없거나 손상된 경우 bridge가 fail closed하고 tool schema/도구 호출을 허위 성공으로 보이지 않는다.
- custom clean bootstrap이 기존 `SKILL.md` compatibility를 보존하고 새 디렉터리 구조를 한 번 생성한다.
- `project/INSTRUCTIONS.md` 및 `local/INSTRUCTIONS.md` 에 임의 변경을 한 뒤 kit upgrade와 `--force`를 실행해도 바이트가 그대로이며, `standard/ENTRY.md`만 새 kit 판으로 갱신된다.
- 두 개의 clean clone에서 같은 tracked `standard/`와 `project/` 파일이 생기고, 서로 다른 `local/` 설정은 Git status/diff에 나타나지 않는다.
- scaffold의 표준 → project → local load 순서가 entry 문서에 명시되고, 적용은 매번 caller 설정을 덮어쓰거나 내용을 중복 append하지 않는다.
- 적용은 root `AGENTS.md`·`CLAUDE.md`, 기타 하네스 설정, provider/model/permission 설정을 수정하지 않는다.

## 8. 근거 및 남은 측정

저장소의 기존 원격 MCP 실측은 `workflow-hub-requirements-2026-11.md` §16.3–16.4에 있다. 거기서는 2026-11에 Claude Code 2.1.330, Codex 0.167.1, MiniMax Code 0.7.7, Antigravity 1.2.12/1.5.13을 측정했다. 실제 셋업 때 지원되는 harn 버전은 바뀔 수 있으므로 구현 pilot 전에 다시 잰다.

- [Claude Code MCP 인증 및 headersHelper](https://code.claude.com/docs/en/mcp#use-dynamic-headers-for-custom-authentication)
- [Codex configuration reference](https://developers.openai.com/ja-JP/docs/config-file/config-reference) — `bearer_token_env_var`, `env_http_headers`, `http_headers_helper` 항목
- [MiniMax Code MCP configuration](https://github.com/MiniMax-AI/minimax-code/blob/main/docs/examples.md)
- [Google Antigravity MCP configuration](https://antigravity.google/docs/mcp/)

다음 단계에서 확인할 사항:

1. 각 하네스의 workspace/local stdio 설정 위치, trust 승인, process cwd, helper 실행 조건.
2. Antigravity Desktop/CLI workspace MCP config가 실제 프로젝트별 setup과 재시작 뒤에도 분리되는지.
3. Windows ACL 저장 구현과 POSIX credential 디렉터리 관례.
4. 새 API tool list의 direct endpoint 보안과 response size/page limits.
5. 현재 Hub의 정확한 schema version과 Go/Python migration map.

