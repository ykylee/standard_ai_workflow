# Beta v3.14.1 — 소유권 이전 버튼 활성화 수정 (2026-12-04)

> 허브 pilot pre-release. Go 런타임과 Python wheel을 함께 제공한다.
> 범위: `v3.14.0..HEAD`

## 변경

시스템 관리자의 프로젝트 소유권 이전 버튼이 승인된 사람 콜사인 수만으로 비활성화되던 문제를 수정했다. 현재 소유자가 승인된 사람 목록에서 빠져도, 현재 소유자와 다른 승인된 사람 콜사인이 있으면 버튼을 사용할 수 있다. 대체 소유자가 없을 때는 비활성화 이유를 표시한다. DB 판(22) 변경 없음.

## 검증

- 누적 smoke **365/365 PASS**

- `check_hub_ui`: 24/24 통과
- `check_go_assets_sync`: 3/3 통과
- `check_self_application.py`: 8/8 통과
- `run_all_checks.py --changed`: 종료 코드 0

## Commit

| Hash | Subject |
|---|---|
| `a473b5a2` | fix(hub): enable valid owner transfers |

## Reference

- 이전 릴리스 노트: [`Beta-v3.14.0.md`](./Beta-v3.14.0.md)
