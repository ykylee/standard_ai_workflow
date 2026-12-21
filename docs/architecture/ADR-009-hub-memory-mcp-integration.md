# ADR-009: Workflow Hub와 MCP Memory Service 연동

- 문서 목적: 별도 배포된 MCP Memory Service를 Workflow Hub의 프로젝트 범위 메모리 검색에 안전하게 연결하는 경계와 단계별 도입 결정을 제안한다.
- 범위: Hub Go/Python 런타임의 outbound 연동, 프로젝트 격리, 검색·조회 API, provenance, 장애·운영 정책.
- 대상 독자: Hub 구현자, 운영자, 프로젝트 owner, MCP 통합자.
- 상태: Proposed — 구현 전 설계 검토 필요. 2026-12-18 HomeLab 런타임 확인: API 스키마 일치, OAuth 미설정.
- 날짜: 2026-12-17
- 최종 수정일: 2026-12-18
- 관련 문서: [`ADR-001-source-state-knowledge-3-layer-separation.md`](./ADR-001-source-state-knowledge-3-layer-separation.md), [`ADR-003-read-only-mcp-default-policy.md`](./ADR-003-read-only-mcp-default-policy.md), [`ADR-008-environment-scoped-hub-mcp-auth.md`](./ADR-008-environment-scoped-hub-mcp-auth.md), [`../../workflow-source/core/hub_knowledge_decisions_spec.md`](../../workflow-source/core/hub_knowledge_decisions_spec.md), [`../HUB_OPERATIONS.md`](../HUB_OPERATIONS.md).

## 배경

Hub에는 이미 프로젝트 범위 `hub_knowledge_search`가 있다. 이 검색은 등록된 Git 지식 원본, Hub Wiki, DCR, 기존 `memory_entry`를 대상으로 키워드와 선택적 E5 embedding 순위를 결합한다. 각 결과는 Hub가 관리하는 ref, 버전, authority와 provenance를 갖는다.

별도로 배포한 `mcp-memory-service`는 SQLite-Vec 저장소와 자체 MCP/API 인증 키를 가진 지속 메모리 서비스다. 현재 HomeLab 배포는 Hub와 같은 호스트의 `127.0.0.1:8001`에만 바인딩되어 있고, Hub 프로세스는 이 서비스와 통신하지 않는다. 서비스의 설치·실행만으로 Hub RAG에 자동 포함되지 않는다.

2026-12-18 Hub 호스트에서 직접 확인한 상태: `/api/health`는 HTTP 200, `/openapi.json`은 OpenAPI 3.1.0 / 서비스 13.3.0이다. `POST /api/search` body는 `query`, `n_results`, `store`를 지원하고, `GET /api/memories/{content_hash}`는 `store` query parameter를 지원한다. 컨테이너에는 `MCP_API_KEY`가 설정되어 있으나 `MCP_OAUTH_ENABLED`, OAuth signing secret/storage 경로는 설정되지 않았고 `/oauth/*` route가 OpenAPI에 없다. 따라서 현재 실행 환경에서는 store-scoped OAuth credential 발급이 불가능하다. 자격 증명 값은 출력하거나 저장하지 않았다.

외부 서비스는 Hub DB와 다른 저장 수명 주기·검색 의미·authority를 가진다. 따라서 기존 Hub knowledge 결과처럼 취급하거나 클라이언트에 서비스의 전역 API 키를 전달하면 안 된다. 특히 전역 키는 여러 프로젝트 store에 접근할 수 있으므로, 프로젝트 경계를 서버 측에서 강제해야 한다.

## 결정 제안

### 1. Hub가 메모리 서비스의 게이트웨이가 된다

- 에이전트 MCP 클라이언트는 MCP Memory Service에 직접 연결하지 않는다. Hub의 인증·grant 확인 뒤 Hub가 서비스에 outbound 요청한다.
- Memory Service credential은 Hub 프로세스의 secret 설정에만 둔다. tool 응답, 환경 파일, task, event, 로그, MCP 설정에 복사하지 않는다.
- `MCP_API_KEY`는 v13.3.0에서 `read write admin` 전역 scope를 부여하므로 Hub adapter에 사용하지 않는다. Hub 검색은 프로젝트 store에 한정된 `read:<store>` OAuth token을 사용한다. 서비스 쪽 token을 프로젝트별로 안전하게 provision·회전할 수 없으면 통합을 활성화하지 않는다.
- 외부 서비스 주소는 운영자가 지정한다. 기본 배포처럼 loopback을 우선하고, Hub와 다른 호스트라면 TLS와 네트워크 접근 제어를 요구한다.
- Hub는 임의 MCP tool proxy를 제공하지 않는다. 허용된 검색·단건 조회 동작만 typed adapter로 호출하며, caller가 URL, HTTP header, `store` 값을 지정할 수 없다.

### 2. 프로젝트 격리는 Hub 인증 주체에서 유도한다

- 요청의 프로젝트는 기존 Hub 인증으로 만들어진 `Principal.ProjectID`만 사용한다. tool argument의 project/store 선택자는 받지 않는다.
- Memory Service의 store 이름은 Hub가 project ID에서 결정적으로 만든다. 제안 형식은 `hubp_<hex(SHA-256(project_id))[0:32]>`다. 평문 프로젝트 ID를 서비스 metadata에 노출하지 않고, 사용자 입력으로 store 경계를 바꿀 수 없게 한다.
- callsign은 audit/context metadata 용도로만 전달할 수 있으며, 다른 callsign이나 프로젝트 store를 열 권한이 되지 않는다. 프로젝트 권한은 기존 Hub grant와 현재 callsign 상태가 계속 판정한다.
- store partition이 서비스 버전에서 강제되지 않거나 검색/조회 API가 지정 store 밖의 데이터를 반환하면 연동을 fail closed 처리한다. Hub 필터만으로 전역 결과를 사후 제거하는 방식을 격리로 간주하지 않는다.
- 프로젝트 간 공유 메모리는 초기 범위에서 지원하지 않는다. 공유가 필요하면 별도 명시적 grant와 감사 정책 ADR을 먼저 결정한다.

이 방식은 서비스 쪽 credential도 store 경계를 검사하게 해 Hub의 project→store 매핑 실수 영향을 줄인다. v13.3.0의 API-key 인증은 full scope이므로, 단순히 요청에 올바른 `store`를 넣는 것은 least-privilege credential을 대체하지 않는다.

### 3. 별도 검색 표면을 둔다

초기 MCP 표면은 기존 `hub_knowledge_search`를 변경하지 않고 다음 read-only 도구를 추가한다.

```text
hub_memory_search(query, limit?) -> hits[]
hub_memory_get(ref) -> memory + provenance
```

- 검색 결과는 기존 knowledge hit와 합치지 않는다. `hub_knowledge_search`의 `kind=memory`는 기존 Hub `memory_entry`를 계속 뜻한다.
- 결과의 kind는 `external_memory`, authority는 `memory_service`처럼 기존 `hub`/`git`과 구별되는 값으로 표시한다. 원문 시스템의 ID/hash, store의 Hub project binding, 태그, 생성·갱신 시각, 검색 시각, 결과가 요약/절단됐는지를 보존한다.
- Hub ref는 opaque하고 프로젝트 귀속을 검증할 수 있어야 한다. 제안 형식은 `hub-external-memory:<content_hash>`이며, get은 현재 인증 주체에서 계산한 store를 사용해 원본 ID를 다시 조회한다. 다른 store를 지정할 방법은 노출하지 않는다.
- 응답은 기억을 사실이나 승인된 결정으로 승격하지 않는다. 사용자는 내용과 provenance를 확인하고, canonical 문서/DCR은 기존 지식 흐름으로 별도 관리한다.
- 검색 결과 건수와 본문 길이를 제한한다. 요청·응답 body, bearer 키, 저장된 메모리 전문은 기본 로그에 남기지 않는다.

`hub_memory_search`는 ADR-003의 read-only 우선 정책에 맞춘다. 자동 저장·수정·삭제 도구는 첫 단계에 넣지 않는다. 향후 명시적 기억 저장을 도입하려면 저장 허용 조건, 동의, 출처 metadata, idempotency, 감사, 삭제 정책을 정한 별도 결정을 거친다.

### 4. 장애와 결과 상태를 드러낸다

- 외부 요청은 짧은 timeout, bounded response size, 제한된 동시성으로 실행한다. 네트워크 오류·인증 실패·응답 형식 오류는 Hub 전체 요청을 무기한 막지 않는다.
- 도구는 외부 서비스가 실패했을 때 `hits=[]`만 반환해 정상적인 빈 검색으로 오인시키지 않는다. 안정된 오류 코드(`memory_service_unavailable`, `memory_service_unauthorized`, `memory_service_invalid_response`)와 재시도 가능 여부를 반환한다.
- `hub_knowledge_search`는 외부 Memory Service 장애와 독립적으로 기존 keyword/hybrid 검색을 계속한다. 두 검색은 분리 표면이므로 자동 fallback이나 결과 누락이 발생하지 않는다.
- Hub readiness는 이 선택형 의존 서비스 하나가 내려갔다고 실패하지 않는다. 별도 health/diagnostic 상태에서 연결 여부와 마지막 성공 시각만 노출하고 secret은 절대 표시하지 않는다.
- 서비스가 재시작·업그레이드되어도 Hub DB migration은 필요하지 않도록 시작한다. store namespace는 기존 project ID에서 재계산 가능하게 둔다.

### 5. 연결 방식은 제한된 REST adapter로 시작한다

Hub 내부 MCP client를 새로 만들거나 upstream tool을 임의로 중계하지 않고, upstream이 제공하는 인증 REST search/get API를 사용하는 작은 adapter를 둔다. 계약은 `POST /api/search`에 `{query, n_results, store}`를 보내는 방식과 `GET /api/memories/{content_hash}?store=...` 방식이다. upstream v13.3.0 소스의 요청 모델과 route에서 이 shape와 store scope 확인을 확인했다. Search 응답은 `results[].memory` 안에 `content`, `content_hash`, `tags`, `memory_type`, `metadata`, timestamps를 담는다. Hub는 필요한 필드만 정규화한다.

인증은 전역 API key가 아니라 해당 project store에 제한된 OAuth `read:<store>` Bearer token으로 한다. upstream은 전역 `read` scope가 모든 store에 접근하도록 정의하고, API-key 인증 성공 시 `read write admin`을 반환한다. 따라서 전역 API key를 사용하거나 search/get 요청에 Hub가 store를 넣는 것만으로는 최소 권한 요구를 충족하지 못한다.

단, upstream API와 store 격리 의미는 버전별 계약이므로 다음을 implementation gate로 둔다:

1. ✅ 배포된 `/openapi.json`에서 search/get schema 및 서비스 버전을 확인했다 (2026-12-18).
2. ⏳ OAuth 활성화, signing key와 영속 OAuth storage 설정, 프로젝트별 `read:<store>` credential provision 및 회전 절차 확정. 현 서비스는 OAuth route가 없어 아직 발급할 수 없다. 이 설정은 서비스 재기동과 인증 동작 변경이므로 운영자 승인·점검 시간을 잡고 별도 배포해야 한다.
3. ⏳ 해당 scoped token으로 프로젝트 A/B 교차 search/get 거부와 누락 scope 거부를 확인한다. 전역 API key는 테스트 credential로도 쓰지 않는다.
4. OAuth credential provisioning이나 store confinement을 안전하게 보장할 수 없으면 project별 별도 DB/인스턴스를 쓰는 대안을 다시 설계한다.

구현 시 upstream API 버전이나 응답 shape을 가정하지 않고 adapter contract test fixture를 고정한다. URL을 운영 입력으로 받더라도 loopback/private endpoint 정책과 redirect 제한을 적용해 SSRF를 막는다.

## 단계별 도입안

| 단계 | 결과 | 완료 조건 |
|---|---|---|
| 0. 설계 확인 | upstream API/store 의미와 Hub 운영 설정 확인 | 검색·조회 API 및 프로젝트별 store 격리 보장 입증 |
| 1. 읽기 adapter | Go/Python 공통 설정 의미, typed client, timeout·오류 정규화 | 두 런타임 동작 parity, 서비스 미설정 시 기존 동작 무변화 |
| 2. 프로젝트 MCP 도구 | `hub_memory_search`와 `hub_memory_get` | 프로젝트 간 search/get 부정 테스트, ref/provenance 검사 |
| 3. 실제 운영 연결 | secret 주입, Hub loopback 접근, health 진단, 문서화 | Hub 재시작 후 유지, service down/up, secret 비노출 점검 |
| 4. 사용 흐름 평가 | 세션 시작 또는 사용자 요청에서 선택적으로 검색 | 유용성/노이즈 평가 뒤 명시적 opt-in 결정; 자동 주입은 별도 승인 |

Embedding 구성은 이 ADR의 서비스 연결 계약과 분리한다. Memory Service가 로컬 ONNX embedding을 사용할지 Hub와 공유 E5 TEI endpoint를 사용할지는 검색 품질, dimension, query/passage prefix, 재색인 비용, 버전 호환을 검증한 뒤 별도 운영 결정으로 고정한다. 모델 설정 변경으로 기존 vector 재생성이 필요한지 확인하기 전에는 운영 저장소의 모델을 바꾸지 않는다.

## 보안·정합성 요구

| 조건 | 기대 동작 |
|---|---|
| 인증되지 않은 요청 또는 Hub project grant 없음 | 기존 Hub 인증/권한 단계에서 거부 |
| caller가 다른 project/store/ref를 인자로 전달 | 지원하지 않음; 입력 거부 또는 무시가 아니라 schema에서 받지 않음 |
| store-scoped OAuth credential 누락·거부 | 명시적 service auth 오류; Hub 권한 오류로 위장하지 않음 |
| 전역 `MCP_API_KEY`만 구성됨 | 통합을 시작하지 않고 비활성 상태로 유지 |
| service가 store partition을 적용하지 않음 | 연동 비활성/fail closed; 결과를 내보내지 않음 |
| 잘못된/다른 프로젝트 ref의 get | 존재 여부를 드러내지 않는 not found 응답 |
| Memory Service 일시 중단 | memory tool에 명시적 unavailable; 기존 knowledge 검색은 정상 |
| 결과에 승인되지 않은 결정/오래된 기억 포함 | 외부 memory authority와 시각을 유지하고 canonical 지식처럼 표시하지 않음 |
| Hub 로그/이벤트/오류 추적 | 자격 증명과 메모리 본문 제외; 요청 식별자·지연·결과 수만 기록 |

## 결과와 미결 결정

### 기대 효과

- 저장소별 MCP 직접 연결과 전역 key 배포 없이 Hub의 project grant로 접근을 통제한다.
- 기존 canonical knowledge와 외부의 지속 메모리를 authority/provenance가 다른 자료로 유지한다.
- 서비스 장애가 Hub task·세션·기존 지식 검색을 막지 않는다.

### 비용과 위험

- Hub 두 런타임의 adapter/config/schema parity가 필요하다.
- partition의 실효성은 Hub가 아니라 upstream 서비스 버전 및 endpoint 구현에 의존한다.
- 검색 결과는 오래되거나 부정확할 수 있으며, Hub의 승인된 기록으로 오인되지 않도록 UI와 MCP 설명이 필요하다.
- 현재 loopback 배포는 같은 호스트의 Hub만 접근할 수 있다. Hub가 다른 서버로 이동하면 네트워크/인증 구성을 다시 결정해야 한다.

### 구현 착수 전에 확정할 항목

1. 프로젝트 store scoped OAuth token 발급 및 회수 절차. 현재 HomeLab Memory Service는 OAuth 비활성이다.
2. `hub_memory_get`가 제공할 본문 길이/필드와 search hit의 excerpt 상한.
3. Hub의 프로젝트별 store credential 저장 경로, 런타임 설정 이름, 회전 절차.
4. 실제 사용 주체와 저장 책임: 외부 agent가 Memory Service에 직접 write하는 경우의 store naming/metadata 계약.
5. 검색을 session start에 자동 추가할지 여부. 기본은 자동 주입하지 않고 별도 도구로 opt-in.

## 참고

- [`../HUB_OPERATIONS.md` §8.2](../HUB_OPERATIONS.md): 현재 MCP Memory Service 배포 및 보안 설정.
- [`../../workflow-source/core/hub_knowledge_decisions_spec.md`](../../workflow-source/core/hub_knowledge_decisions_spec.md): 기존 knowledge authority, project scope, provenance 계약.
- [`ADR-003-read-only-mcp-default-policy.md`](./ADR-003-read-only-mcp-default-policy.md): Hub MCP read-only 우선 원칙.
- [v13.3.0 `search.py`](https://raw.githubusercontent.com/doobidoo/mcp-memory-service/v13.3.0/src/mcp_memory_service/web/api/search.py) 및 [`memories.py`](https://raw.githubusercontent.com/doobidoo/mcp-memory-service/v13.3.0/src/mcp_memory_service/web/api/memories.py): REST 모델·route·store scope 검사. 2026-12-18 live `/openapi.json`과 대조.
- [v13.3.0 `middleware.py`](https://raw.githubusercontent.com/doobidoo/mcp-memory-service/v13.3.0/src/mcp_memory_service/web/oauth/middleware.py): API key가 global `read write admin` 권한을 부여하고 store별 OAuth scope를 검사하는 동작.
- Upstream: [mcp-memory-service](https://github.com/doobidoo/mcp-memory-service) — 실제 구현 시 pin된 release의 OpenAPI와 운영 문서를 재확인한다.
