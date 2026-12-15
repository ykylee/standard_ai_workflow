# Beta v3.16.2 — 오케스트레이션 콜사인 페어링 표시 (2026-12-15)

> 허브 pilot pre-release. Go 런타임과 Python wheel을 함께 제공한다.
> 범위: `v3.16.1..HEAD`

## 핵심 변경

- 기존에는 프로젝트 개요에서만 발급할 수 있던 환경 연결 코드를 오케스트레이션 화면의 콜사인 표에서도 발급할 수 있다.
- 오케스트레이션 화면이 콜사인 목록을 조회하고, 프로젝트 권한에 따라 활성 콜사인에 15분짜리 일회용 페어링 코드를 표시한다.
- Python·Go Hub 정적 UI 자산을 동기화했다. DB 판은 24 그대로다.

## 검증

누적 smoke **366/366 PASS**

- `check_hub_ui.py`: 24/24 PASS
- `check_hub_screens.py`: 145/145 PASS (Python · Go)
- `check_relay_screen.py`: 25/25 PASS
- `check_workbench_decide.py`: 6/6 PASS
- `check_self_application.py`: 8/8 PASS

## Commit

| Hash | Subject |
|---|---|
| `647644e9` | fix(hub): show callsign pairing in orchestration |
| `333bd8cd` | chore(release): record 3.16.1 publication |

## Reference

- 이전 release note: `Beta-v3.16.1.md`
- 관련 task: `TASK-2026-12-15-claude-plex-005`

---

## Bidirectional link audit

_자동 emit (Phase 13 AC4+, 2026-12-15T15:44:01Z)_

- total wiki pages: **104**
- total memory entries: **30**
- symmetric links: **2**
- asymmetric count: **0**
- wiki pages with related memory: **2**
- memory entries with mentioned wiki: **2**
- is_symmetric: **True**
