# Beta v3.16.3 — E5 임베딩 하이브리드 지식 검색 (2026-12-21)

> 허브 pilot pre-release. Go 런타임과 Python wheel을 함께 제공한다.
> 범위: `v3.16.2..HEAD`

## 핵심 변경

- `WORKFLOW_HUB_EMBEDDING_URL` 과 `WORKFLOW_HUB_EMBEDDING_MODEL` 이 설정된 허브에서 `hub_knowledge_search` 가 키워드 검색과 E5 임베딩 벡터 검색을 함께 사용한다.
- 임베딩 서버(TEI 등)가 없거나 호출이 실패해도 기존 키워드 검색으로 동작한다 — 설정은 선택이다.
- 임베딩 결과는 허브 DB에 캐시된다. DB 판은 24 그대로다.

## 검증

누적 smoke **366/366 PASS**

## Commit

| Hash | Subject |
|---|---|
| `5f25c477` | feat(hub): add optional E5 hybrid knowledge search |
| `ef48b94c` | docs(architecture): refresh ADR-009 stamp |

## Reference

- 이전 release note: `Beta-v3.16.2.md`
- 관련 task: `TASK-2026-11-24-main-002`

## Bidirectional link audit

_자동 emit (Phase 13 AC4+, 2026-12-21T01:50:32Z)_

- total wiki pages: **104**
- total memory entries: **30**
- symmetric links: **2**
- asymmetric count: **0**
- wiki pages with related memory: **2**
- memory entries with mentioned wiki: **2**
- is_symmetric: **True**
