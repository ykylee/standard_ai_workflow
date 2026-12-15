# Beta v3.16.0 — Hub 개발 환경 관리자 승인 (2026-12-15)

> 허브 pilot pre-release. Go 런타임과 Python wheel을 함께 제공한다.
> 범위: `v3.15.0..HEAD`

## 핵심 변경

개발 환경 credential은 등록 직후 `pending` 상태로 생성되고, 허브 시스템 관리자가 관리자 화면의 **개발 환경** 메뉴에서 승인해야 사용할 수 있다. 승인 대기 환경은 pairing 및 MCP 인증이 거부된다. 관리자는 환경 이름·호스트·클라이언트, 승인 상태, 연결 및 credential 수를 확인하고 승인할 수 있다. credential 값은 관리자 목록에 노출하지 않는다.

- DB migration V24에 승인 상태와 검토 이력을 추가한다. 기존 환경은 계속 사용할 수 있도록 승인 상태로 이관한다.
- Python·Go Hub에 관리자 목록 및 승인 API와 관리자 화면을 구현한다.
- setup 안내와 신규 환경 등록 CLI 응답에 승인 절차를 설명한다.
- 승인 전 거부, 승인 후 pairing, 관리자 화면 렌더링 회귀 검사를 추가한다.

## 검증

- 누적 smoke **366/366 PASS**
- `go test ./...` 통과
- `check_hub_environment_auth` 통과
- `check_hub_screens`: 143/143 통과
- `check_go_assets_sync`: 3/3 통과
- `check_self_application.py`: 8/8 통과
- `run_all_checks.py --changed`: 345/345 통과
- 깨끗한 트리의 `--branch-context=all` 게이트: 366/366 통과 (native · slash 각 축)

DB 판은 23에서 24로 오른다. 기존 개발 환경은 승인된 상태로 유지한다.

## Commit

| Hash | Subject |
|---|---|
| `f023af9e` | feat(hub): require admin approval for environments |

## Bidirectional link audit

_발행 파이프라인이 자동 갱신한다._
