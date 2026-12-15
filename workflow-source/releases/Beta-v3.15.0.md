# Beta v3.15.0 — Hub 환경별 MCP 인증 (2026-12-15)

> 허브 pilot pre-release. Go 런타임과 Python wheel을 함께 제공한다.
> 범위: `v3.14.1..HEAD`

## 핵심 변경

Hub MCP 토큰을 프로젝트 콜사인에서 분리해 **Hub 하나 × OS 사용자 환경 하나**의 자격 증명으로 발급한다. 환경은 토큰을 보관하고, 프로젝트 소유자의 1회 pairing 승인으로 프로젝트 grant를 얻는다. 도구 호출 때 환경 grant와 콜사인 상태를 다시 확인하므로 환경 토큰 하나가 프로젝트 역할이나 콜사인을 대신하지 않는다.

- SQLite/PostgreSQL 공통 DB migration V23, Python/Go 동작 parity
- 환경 등록, pairing 발급·소비, grant 조회·폐기, credential 회전·환경 폐기
- 사용자 프로필의 제한된 자격 증명 파일과 선택형 stdio→HTTP MCP bridge
- setup 가이드에 신규 프로젝트 등록 및 기존 프로젝트 pairing 절차 반영
- 적용처가 관리하는 `custom` harness scaffold 추가

## 검증

- 누적 smoke **366/366 PASS**
- `go test ./...` 통과
- `check_hub_environment_auth`: 통과
- `check_hub_transfer`: 25/25 통과 (Python·Go 왕복 및 교차 호환)
- `check_hub_setup_guide`: 10/10 통과
- `check_go_assets_sync`: 3/3 통과 (V1~V23 및 내장 자산)
- `check_self_application`: 8/8 통과
- `run_all_checks.py --changed`: 350/350 통과
- `run_all_checks.py --branch-context=all`: 366/366 통과 (native · slash 각 축)

DB 판은 22에서 23으로 오른다. 기존 콜사인 토큰 인증은 호환 기간 동안 유지된다.

## Commit

| Hash | Subject |
|---|---|
| `9fdebbef` | feat(hub): add environment-scoped MCP authentication |

## Bidirectional link audit

_자동 emit (Phase 13 AC4+, 2026-12-15T04:10:17Z)_

- total wiki pages: **104**
- total memory entries: **30**
- symmetric links: **0**
- asymmetric count: **2**
- wiki pages with related memory: **0**
- memory entries with mentioned wiki: **2**
- is_symmetric: **False**

### Asymmetric links (advisory)

- `memory_only`: `MEM-2026-07-09-001` ↔ `topics/workflow-audit-2026-07-09.md`
- `memory_only`: `MEM-2026-08-10-001` ↔ `topics/memory-index-retrospective-2026.md`
