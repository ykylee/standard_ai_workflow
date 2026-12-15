# ADR-008: Hub MCP 인증을 환경 자격 증명과 프로젝트 권한으로 분리

- 문서 목적: 프로젝트 콜사인 토큰을 Hub별 OS 사용자 환경 자격 증명으로 전환할 때 인증, 권한, 등록, 보관, 이전 계약을 정한다.
- 범위: Hub MCP 및 선택 클라이언트의 machine-to-machine 인증. 사람의 웹 로그인·세션과 relay host 인증은 범위 밖이다.
- 대상 독자: Hub 구현자, 운영자, MCP 하네스 통합자.
- 상태: Accepted — 구현을 위한 선택 확정 (2026-12-15).
- 날짜: 2026-12-15
- 최종 수정일: 2026-12-15
- 관련 문서: [`../../workflow-source/core/hub_spec.md`](../../workflow-source/core/hub_spec.md), [`../../workflow-source/core/hub_orchestration_spec.md`](../../workflow-source/core/hub_orchestration_spec.md), [`ADR-003-read-only-mcp-default-policy.md`](./ADR-003-read-only-mcp-default-policy.md).

## 배경

현재 `callsign.token_hash` 는 MCP Bearer token을 프로젝트·콜사인·역할에 바로 연결한다. `Store.authenticate` 는 토큰만으로 `Principal(project_id, callsign, role, …)` 을 만들고, MCP 도구는 그 주체로 프로젝트 경계를 지킨다. `hub_project_register` 와 `hub_callsign_register` 는 등록 응답에서 토큰을 한 번 반환하며, 저장소별 `.workflow-hub/env` 와 하네스 설정이 그 값을 사용한다.

사용자는 같은 Hub를 사용하는 한 OS 사용자 환경에서 프로젝트마다 토큰을 만들고 배포하는 대신, 한 환경 자격 증명을 여러 프로젝트에서 공유하고 싶다. 여기서 “환경”은 **하나의 Hub에 접속하는 하나의 OS 사용자 프로필**이다. 머신 전체를 뜻하지 않는다. 같은 컴퓨터의 다른 OS 계정은 각자 다른 환경 자격 증명을 갖는다.

콜사인 토큰을 환경 토큰으로 단순 치환하면 프로젝트·콜사인 구분과 작업 이력의 행위 주체가 사라진다. 인증과 권한을 별도 단계로 나눠야 한다.

## 결정

### 1. 자격 증명과 권한을 분리한다

1. Bearer token은 `environment` 를 인증한다. 토큰은 프로젝트·콜사인·역할을 직접 담지 않는다.
2. 각 도구 요청은 해당 MCP 연결에 설정된 `project_id` 와 `callsign` 선택자를 함께 보낸다. 새 환경 credential path의 기본 통합은 프로젝트별 local stdio credential bridge이며, bridge가 `X-Hub-Project` 와 `X-Hub-Callsign` HTTP 헤더를 Hub API에 붙인다. 도구 인자나 요청 본문으로 선택자를 덮어쓸 수 없다.
3. 서버는 `(environment_id, project_id, callsign)` 의 활성 grant를 확인한 뒤 기존 콜사인 레코드의 현재 승인·역할을 읽어 `Principal` 을 만든다. 허가되지 않은 조합은 403 `environment_grant_required` 를 반환한다.
4. task 할당, 소유권, 승인, 오케스트레이터 lease는 계속 프로젝트 콜사인에 귀속된다. 환경은 로그인 위치와 자격 증명 수명 주기를 식별할 뿐, 프로젝트 역할을 대신하지 않는다.
5. 한 환경 토큰은 그 환경에 명시적으로 연결된 여러 프로젝트·콜사인에서 쓸 수 있다. 권한은 각 grant와 현재 콜사인 권한의 교집합이다. 토큰 하나가 Hub 전체 접근권을 주지 않는다.

새 credential path는 하네스의 remote HTTP auth/config 차이에 의존하지 않는다. 각 지원 하네스는 project별 stdio bridge에 연결되고, bridge는 OS 사용자 프로필의 Hub별 token을 읽어 Hub token API를 호출한다. project ID와 callsign은 비밀이 아닌 로컬 설정값으로 bridge에 전달한다. bridge의 MCP tool list는 Hub의 같은 `ToolSpec` registry에서 얻고, calls는 같은 HTTP handler로 보낸다.

### 2. 환경 등록은 권한을 주지 않는다

새 환경 등록은 인증 자격 증명만 만들고 grant 0개로 시작한다. 새 프로젝트를 등록하는 요청은 환경 grant를 동시에 만든다. 기존 프로젝트는 owner pairing 전까지 프로젝트 도구 접근이 없다. 환경 등록 응답에서 환경 식별자와 토큰을 한 번만 돌려준다.

무인 등록 endpoint는 project grant를 주지 않더라도 환경 레코드와 토큰을 만들 수 있으므로, IP·Hub 단위 발급 제한과 비정상 발급 감사를 둔다. 이름, host label 같은 환경 메타데이터는 표시용이며 인증 근거로 쓰지 않는다.

기존 프로젝트에 환경을 연결하는 권장 흐름은 다음과 같다:

1. 프로젝트의 승인된 human owner가 `hub_environment_pairing_create`로 callsign을 고정한 짧은 수명의 일회성 pairing code를 만든다.
2. 새 환경은 pairing code를 사용해 grant를 요청/교환한다. code는 특정 Hub, project, callsign, 만료 시각에 묶이고 한 환경에서 한 번만 소비된다.
3. 소비와 grant 생성은 한 트랜잭션으로 처리한다. 이벤트 이력에는 환경, 프로젝트, callsign, 발급자, 사용 시각을 남기며 code 원문은 기록하지 않는다.
4. `human` callsign의 기존 승인 규칙은 그대로 적용한다. pairing은 human 승인을 우회하지 않는다.

새 프로젝트는 environment token으로 `hub_project_register`를 호출해 프로젝트·owner callsign·첫 grant를 원자적으로 만든다. 이 응답은 `credential_kind=environment`를 표시하고 callsign token을 반환하지 않는다. 인증 없는 legacy bootstrap 등록은 기존 callsign token 응답을 유지한다.

### 3. 저장 구조를 추가한다

DB schema의 additive migration으로 다음 전역 표를 추가한다. 기존 `callsign.token_hash` 는 전환 기간 동안 읽기 호환을 위해 유지한다.

| 표 | 핵심 칼럼과 제약 |
|---|---|
| `environment` | `id` (`ENV-<ULID>`), `name`, 선택 메타데이터(`host_label`, `client_label`), `created_at`, `last_seen_at`, `revoked_at`, `version` |
| `hub_environment_credential` | `id`, `environment_id`, `token_hash`, `created_at`, `expires_at`, `revoked_at`; token hash 유일. 회전 후 구 token은 최대 10분 겹침 뒤 만료하고 원문은 저장하지 않는다. |
| `environment_grant` | `id`, `environment_id`, `project_id`, `callsign`, `created_at`, `created_by`, `revoked_at`; 참조 대상 callsign은 같은 project에 있어야 한다. 활성 중복 grant는 금지한다. |
| `environment_pairing` | `code_hash`, `project_id`, `callsign`, `issued_by`, `created_at`, `expires_at`, `consumed_by_environment`, `consumed_at`, `revoked_at`; code는 해시만 저장하고 한 번만 소비한다. |

전역 표에는 `project_id` 가 없으므로 프로젝트 export/import에 포함하지 않는다. `event` target kind에 environment, credential, grant, pairing lifecycle을 더하고 `event.environment_id` nullable 칼럼을 추가한다. project 도구 이벤트는 기존 `callsign` 행위자와 project 범위를 유지한다. 자격 증명 원문·pairing code는 event, 응답 캐시, 로그, task, handoff에 넣지 않는다.

인증 순서는 다음과 같다:

```text
Bearer token -> environment_credential hash 조회/폐기 확인
             -> X-Hub-Project + X-Hub-Callsign 선택자 필수
             -> active environment_grant 확인
             -> 현재 callsign 승인/role 확인
             -> 기존 project-scoped Principal 구성
             -> 기존 도구 권한 판정
```

환경 token만 있고 선택자가 없거나 grant가 없으면 프로젝트 도구를 실행하지 않는다. stdio bridge의 `tools/list`를 위해 authenticated `GET /v1/tools`를 추가하며 선택된 identity의 grant를 확인하고 현재 tool registry를 돌려준다. `POST /v1/tools/<name>` 역시 같은 token·grant 검사를 거친다. 환경 등록·pairing·회전·폐기용 공개 API의 입력과 권한 경계는 정본 `hub_spec.md` 개정에서 구체화한다. 등록 이외의 환경 관리 쓰기는 승인된 project owner 또는 해당 환경 token의 적절한 인증 주체만 허용한다.

### 4. 토큰은 OS 사용자 프로필에 한 번 저장하고 저장소에는 선택자만 둔다

자격 증명 저장소는 사용자 프로필 범위이며 Hub별 항목을 갖는다. 프로젝트의 `.workflow-hub/env` 는 `WORKFLOW_HUB_URL`, `WORKFLOW_HUB_PROJECT`, `WORKFLOW_HUB_CALLSIGN`, 그리고 전역 자격 증명 프로필의 참조만 둔다. MCP 설정은 비밀 없는 project/callsign 선택자만 stdio bridge에 전달한다. bridge가 profile에서 공유 token을 읽어 Hub 호출에만 쓴다.

저장소별 설정, 생성 파일, 진입 문서, 로그, MCP process argv에 token 원문을 복사하지 않는다. 첫 구현의 저장 backend는 OS별 파일 저장소로 시작할 수 있으나, POSIX 권한과 Windows ACL을 각각 검증해야 한다. OS keychain 통합은 별도 adapter로 추가할 수 있으며, 저장 backend 차이가 서버 인증 계약을 바꾸지 않는다. 경로, 파일 형식, Windows 보호 수준은 [`../planning/hub-environment-auth-requirements-2026-12.md`](../planning/hub-environment-auth-requirements-2026-12.md) 에서 검증한다.

### 6. custom harness 적용 경계

기존 `--harness custom`의 중립 entrypoint를 유지하고, 표준 템플릿과 적용 프로젝트 소유 customization을 디렉터리로 분리한다. kit upgrade는 `.workflow-kits/custom/standard/`만 갱신한다. `.workflow-kits/custom/project/`는 첫 seed 뒤 kit이 다시 쓰지 않으며, `.workflow-kits/custom/local/`은 gitignore되는 host별 메모다. `standard/ENTRY.md`가 standard → project → local 로딩 순서를 안내하고, 적용처는 자신의 하네스가 제공하는 prompt/context loader에 연결한다. 이 단계는 적용처의 하네스 설정 파일을 직접 편집하거나 prompt를 생성·append하지 않는다. MCP는 같은 환경 credential stdio bridge를 사용한다. 기존 `.workflow-kits/custom/SKILL.md`는 자동 이동·병합하지 않고 보존한다. 구체 경로와 upgrade ownership 계약은 [`../planning/hub-environment-auth-requirements-2026-12.md`](../planning/hub-environment-auth-requirements-2026-12.md) 에 둔다.

### 5. 회전·회수·이전

- 환경 폐기는 그 환경의 모든 credential과 grant를 즉시 무효화한다. 콜사인 폐기/승인 해제도 해당 callsign에 대한 모든 환경 grant를 무효화한다.
- grant 하나의 해제는 다른 프로젝트의 grant와 환경 token에 영향을 주지 않는다.
- credential 회전은 새 token 발급, 제한된 짧은 겹침 기간, 새 token 사용 확인, 기존 token 폐기 순서다. 원문은 새로 발급할 때 한 번만 보여준다.
- 기존 callsign token은 호환 기간에 기존 경로로 인증한다. 새 bootstrap이 성공했다고 기존 token을 자동 폐기하지 않는다. 각 환경이 새 credential과 grant를 확인한 뒤 callsign token을 별도로 폐기한다.
- `WORKFLOW_HUB_TOKEN` 을 설정할 수 있는 이전 구성은 한동안 그대로 동작한다. client는 새 credential profile이 설정된 경우만 environment token 인증을 사용한다. 구형 client는 callsign token 경로에 남는다.
- 기존 토큰을 한 환경으로 자동 합치지 않는다. 기존 token이 어느 OS 사용자에게 복사됐는지 Hub가 알 수 없으므로, 환경 등록·pairing 후 사용자가 새 MCP 구성을 확인하고 기존 token을 폐기한다.

## 요청 흐름

```mermaid
sequenceDiagram
    participant E as 새 OS 사용자 환경
    participant H as Hub
    participant O as 프로젝트 owner
    E->>H: 환경 등록
    H-->>E: environment id + 일회성 bearer token (grant 없음)
    E->>E: OS 사용자 프로필 자격 증명 저장소에 보관
    O->>H: project/callsign 지정 pairing code 발급
    O-->>E: pairing code 안전한 경로로 전달
    E->>H: Bearer token + pairing code
    H-->>E: grant 활성화
    E->>H: MCP 요청 + project/callsign 선택자
    H->>H: environment grant + 현재 callsign role 확인
    H-->>E: 기존 project-scoped 도구 응답
```

## 결과

### 장점

- 같은 OS 사용자 환경에서 Hub token을 한 번 관리하면서 프로젝트별 권한을 분명히 유지한다.
- 프로젝트 task와 감사 기록은 계속 callsign에 귀속된다.
- 환경 token 유출의 피해 범위를 그 환경에 연결한 프로젝트·콜사인 grant로 제한한다.
- 프로젝트 grant 하나를 해제해도 다른 연결은 유지할 수 있고, 환경 전체 폐기도 가능하다.

### 비용과 위험

- MCP 연결마다 identity 선택자가 필요하다. 정적 헤더 지원이 부족한 하네스는 별도 통합 검토가 필요하다.
- 등록/ pairing/ grant/ 회전 lifecycle과 migration이 추가된다.
- 공유 환경 token은 해당 환경의 모든 활성 grant를 사용할 수 있다. OS 계정 자체의 접근 통제가 중요하고, 환경별 최소 grant 및 폐기 기능을 제공해야 한다.
- 파일 자격 증명 backend는 OS별 파일 권한 검증이 필요하다. Windows ACL을 보장할 수 없으면 그 환경에서는 OS 보호 저장소가 준비될 때까지 발급을 제한할 수 있다.

## 보안 및 실패 조건

| 상황 | 기대 동작 |
|---|---|
| 유효한 환경 token, project/callsign 선택자 없음 | 프로젝트 도구 실행 전 400 `identity_required` |
| 선택자가 있으나 grant 없음/폐기됨 | 403 `environment_grant_required` |
| grant는 활성이나 callsign 승인 취소/폐기 | 403; callsign 현재 상태가 grant보다 우선 |
| pairing code 만료·재사용·다른 Hub/project에서 사용 | 실패, grant 생성 없음, code 원문 로그 없음 |
| environment 전체 폐기 | 연결된 credential과 모든 grant가 즉시 무효화 |
| token 폐기·회전 중 구 token 사용 | 회전 후 최대 10분 overlap 뒤 401; 환경 폐기는 overlap 없이 즉시 무효화 |
| project/callsign을 요청 본문에서 위조 | 선택자 헤더와 무관하게 권한 변경 불가; 도구 인자와 identity 혼합 금지 |
| 두 OS 계정이 같은 머신에서 접속 | 별도 environment ID와 token, 서로 독립된 grant |
| 동일 OS 계정에서 여러 project 저장소 사용 | 하나의 Hub credential을 참조하되 각 저장소 연결의 선택자/grant를 각각 검사 |

## 구현 전 검증 기준

1. 인증 회귀: environment token이 grant 없는 project, 다른 callsign, 다른 Hub에 접근할 수 없고, grant 후에도 callsign 역할을 넘지 못한다.
2. 세션/작업 회귀: `hub_session_start`, task claim/list/report, audit event가 선택된 callsign으로 동작한다. 병행 프로젝트 호출 간 identity 누출이 없다.
3. lifecycle: pairing은 일회성·만료·원자성 보장, grant 폐기와 environment/token 폐기의 범위가 위 결정과 일치한다.
4. 이전: 기존 callsign token 및 구 client는 호환 기간에 동작하고, 새 client는 credential이 없거나 손상된 경우 비밀을 출력하지 않고 안전하게 실패한다.
5. 저장: POSIX file mode와 Windows ACL을 실측하고, credential이 repository tree, git diff/status, 진입 파일, MCP config, 로그에 나타나지 않는다.
6. 하네스: 지원 대상별 MCP 설정이 동적 Authorization과 프로젝트별 선택자를 실제로 전달하는지 실측한다. 확인하지 않은 하네스는 지원 완료로 표시하지 않는다.
7. DB: SQLite와 PostgreSQL migration, backup/restore, project export/import 경계, 동시 pairing/token rotation을 검증한다.

## 후속 requirements에서 확정할 항목

1. 등록 직후 grant 없는 token을 먼저 저장하고 owner pairing을 기다리는 흐름과, 미리 발급한 pairing code를 등록 시 함께 쓰는 흐름 중 UX 선택. 권한 판단은 어느 쪽도 grant 없이는 허용하지 않는다.
2. MCP 연결 선택자 헤더의 실제 전달 가능성 및 고정 이름을 각 지원 하네스에서 측정한다.
3. OS 자격 증명 저장소의 우선순위: OS keychain 연동 범위와 파일 fallback, 특히 Windows ACL 정책.
4. pairing code의 만료 시간·발급 수·owner 재인증·화면/API 표면.
5. legacy callsign token deprecation 기간과 새 token 전환 지표. 새 경로가 검증되기 전 폐기 일정을 선언하지 않는다.

