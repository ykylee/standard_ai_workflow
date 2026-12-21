# Beta v3.16.4 — 지식 relations·검색 필터 · DCR 수명주기 · Wiki ADR 대체 (2026-12-21)

> 허브 pilot pre-release. Go 런타임과 Python wheel을 함께 제공한다.
> 범위: `v3.16.3..HEAD`

## 핵심 변경

- `hub_knowledge_search` 결과의 `relations`가 frontmatter와 DCR 이력에서 `records` · `supersedes` · `superseded_by` · `affected_by`를 계산해 채운다. Wiki ADR은 `kind: adr`과 frontmatter 상태(`accepted` · `superseded`)를 돌려준다.
- 검색에 `kinds` · `statuses` · `source_ids` · `task_id` 필터를 더한다.
- `hub_dcr_create` · `hub_dcr_decide` 가 `request_id` 멱등을 지원하고, `hub_dcr_update` · `hub_dcr_withdraw` 로 열린 DCR을 수정·철회한다.
- 후속 DCR이 Hub Wiki ADR을 대체하면 이전 Wiki ADR 페이지에 새 revision을 만들어 frontmatter `status: superseded`와 `superseded_by`를 남긴다. 이전 revision은 보존된다.
- Python·Go 구현에 같은 계약을 적용하고 DB 판은 24 그대로다.

## 검증

누적 smoke **366/366 PASS**

## Commit

| Hash | Subject |
|---|---|
| `f2ea1245` | fix(hub): complete knowledge relations and DCR lifecycle |

## Reference

- 이전 release note: `Beta-v3.16.3.md`
- 관련 task: `TASK-2026-11-24-main-002`

## Bidirectional link audit

_자동 emit (Phase 13 AC4+, 2026-12-21T02:57:08Z)_

- total wiki pages: **104**
- total memory entries: **30**
- symmetric links: **2**
- asymmetric count: **0**
- wiki pages with related memory: **2**
- memory entries with mentioned wiki: **2**
- is_symmetric: **True**
