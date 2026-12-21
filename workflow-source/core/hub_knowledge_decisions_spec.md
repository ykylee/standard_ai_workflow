# Hub Knowledge and Decisions Contract (draft)

- 문서 목적: 프로젝트 지식 카탈로그, 문서 provenance/version, DCR 및 ADR lifecycle의 저장·API·MCP·권한·충돌 계약을 정한다.
- 범위: 3.1 Hub Wiki/Memory Index를 확장하는 source sync와 decision workflow; Git 작업은 export instruction까지만 다룬다.
- 대상 독자: Python·Go hub 구현자, project owner, 검증자
- 상태: design contract accepted 2026-11-24 — TASK-2026-11-24-main-002, ADR-036; implementation WBS-59.3~59.4
- 최종 수정일: 2026-12-21
- 관련 문서: `../../docs/planning/project-knowledge-decisions-concept-2026-11.md`, `../../docs/planning/project-knowledge-decisions-requirements-2026-11.md`, `./hub_spec.md`, `./hub_go_spec.md`, `../../ai-workflow/wiki/decisions/adr-036-project-knowledge-decisions.md`

> D1~D3 are owner-approved. This contract is normative for implementation; any deviation requires a DCR.

## 1. Logical model proposal

| Record | Key data | Mutation policy |
|---|---|---|
| `knowledge_source` | project, id, kind, authority, remote key, allowlist, visibility, enabled, indexed SHA/status/time, version | project owner/admin; expected version; hub event |
| `knowledge_revision` | project/source/path, revision, commit SHA, content SHA-256, content MD, metadata JSON, indexed at | immutable snapshot; create on changed content |
| `decision_change` | DCR id, title, body, target refs/revisions, reason, alternatives, impact refs, validation, status, author, reviewer, decision | append-only decision/event; project writer creates; human owner decides |
| `decision_relation` | project, from ref, relation (`records`, `supersedes`, `superseded_by`, `affected_by`), to ref | immutable relation event, with current graph projection |

### 1.1 Accepted authority and visibility (D1, D3)

| Content | Authority | Hub representation | Default access |
|---|---|---|---|
| Repository design docs, requirements, specs, accepted ADRs | `git` | Immutable projection pinned to repository commit SHA and path | Project callsigns only |
| Project Wiki authored/managed in Hub | `hub` | Existing `wiki_page` version history and export instruction | Project callsigns only |
| DCR proposal and review history | `hub` | First-class project record and append-only events | Project callsigns only |
| Accepted ADR created by a DCR | `hub-wiki` (3.7.0~) | Hub writes the ADR to the wiki `decisions/` at approval; a Git copy is optional via wiki export | Project callsigns only |
| Memory Index | `hub` project entry or imported source | Existing `memory_entry`, returned as `memory` kind rather than canonical design/decision | Project callsigns only |

No cross-project knowledge search is provided by the initial contract. `hub_wide` requires a separate owner decision and authorization contract.

Existing `wiki_page`, `wiki_ingest`, `memory_entry`, `event` remain readable. Migration must not reinterpret or delete their payloads. Logical merge/storage deduplication is deferred until source authority and DCR decisions are accepted.

## 2. Read API proposal

```text
hub_knowledge_sources() -> sources[]
hub_knowledge_sync(source_id, expected_version?, request_id?) -> sync report
hub_knowledge_search(query, kinds?, statuses?, source_ids?, task_id?, limit?) -> hits[]
hub_knowledge_get(ref, revision?) -> document + provenance + relations
hub_dcr_list(status?, target_ref?) -> DCR summaries
hub_dcr_get(id) -> DCR + timeline + linked ADRs
```

Each hit carries `ref`, `kind`, `title`, `status`, `authority`, `canonical_ref`, `revision`, `source_sha`, `content_sha256`, `updated_at`, `excerpt`, and `relations`. `kind` is one of `design_doc`, `adr`, `wiki`, `dcr`, or `memory`; Wiki ADR pages (decision frontmatter or `adr_id`) report `adr` with the frontmatter status (for example `accepted` or `superseded`). `relations` is a list of `{relation, ref}` entries with `relation` in `records`, `supersedes`, `superseded_by`, or `affected_by`, derived from document frontmatter and DCR history. `kinds`, `statuses`, `source_ids`, and `task_id` filter results (a Git-only source filter; `task_id` keeps hits whose ref or canonical ref appears in that task). Results never cross the authorized project boundary. A Git source is read from its registered/approved remote identity and path allowlist at a pinned commit; sync cannot read an arbitrary local path or execute Git remote helpers.

## 3. DCR write proposal

```text
hub_dcr_create(title, rationale, proposal, target_refs?, request_id?)
hub_dcr_update(id, expected_version, fields={title?, rationale?, proposal?, target_refs?}, request_id?)
hub_dcr_decide(id, expected_version, outcome=approve|reject, rationale, request_id?)
hub_dcr_withdraw(id, expected_version, rationale, request_id?)
hub_adr_export_plan(id) -> expected source SHA + path + content hash + write instructions
```

Normative transitions:

```text
draft → open → accepted | rejected   (3.7.0~ — 승인 = 확정)
  └──────────→ withdrawn
approved_pending_export → accepted (3.6.1 이하에서 승인된 DCR 만 — 그 ADR 을 source sync 로 확인하면)
open + stale target revision → stale (requires rebase/reproposal before decision)
```

- `hub_knowledge_source_register` requires an approved human project owner, **or** (3.8.0~, 소유자 2026-11-26) a callsign holding an owner's screen approval for the same `{source_id, repo_key, allowlist}` (`approval_id`, one use, 24h) — onboarding agents no longer stop here. One source per repository key (`409 source_exists_for_repo`).
- `decide` requires an approved `human` project owner; web/admin generic access does not imply project decision authority.
- **변경 (소유자 2026-11-26, 3.7.0):** Owner approval creates a new ADR ID and writes the ADR to the Hub wiki at `decisions/adr-NNN-<slug>.md` in the same transaction; the DCR becomes `accepted` immediately. 이유: 허브 이관 뒤 위키의 정본은 허브이고 저장소의 `ai-workflow/` 는 읽기 전용 기록이라, Git 커밋을 확정 조건으로 두면 온보딩한 저장소에서 승인만으로 결정이 끝나지 않았다. It still does not push or write Git; a repository copy comes from wiki export.
- ~~The ADR becomes `accepted` only after a subsequent Git source sync confirms the new ADR path and content hash.~~ (3.6.1 까지의 계약 — 그때 승인돼 `approved_pending_export` 에 남은 DCR 은 여전히 이 sync 로 끝낸다.)
- The prior ADR's Git projection is marked `superseded` at approval; the old ADR body is never edited (D2), and history remains queryable by pinned revision.
- (3.16.4~) When a Hub Wiki ADR is superseded at approval, its page gets a new revision whose frontmatter sets `status: superseded` and `superseded_by: hub-wiki:<new ADR path>`. The previous page revision is preserved and remains readable, and the new ADR, old ADR, and DCR are linked through `relations`.
- `hub_dcr_update` and `hub_dcr_withdraw` apply only to `open` DCRs and require `expected_version`; create, update, withdraw, and decide are idempotent when retried with the same `request_id`.
- `rejected` retains proposal and decision rationale. `withdrawn` retains history. No terminal state is silently reopened; a changed proposal uses a new DCR or explicit revision flow.
- If target revision no longer matches `base_revisions`, decision returns 409 `stale_decision_base` without state mutation.

## 4. Authority and visibility proposal

| Source authority | Canonical bytes | Hub behavior | Git output |
|---|---|---|---|
| `git` | Repository path at commit SHA | Read snapshot, search index, revision history, source status | Hash-bound write instruction only |
| `hub` | Hub source record/page | Versioned Hub content, event trail, project access | Explicit export; commit SHA checked on re-sync |

Hub scopes source, revisions, search and DCR by `project_id`. Cross-project sharing is a future extension requiring separate authorization and data-retention decisions. `web` principal cannot decide a DCR or write canonical ADR content.

## 5. Search and session integration

- Search indexes only explicitly registered sources and does not read a working tree from a server-side path supplied by the caller.
- Search output includes canonical path/URL, commit SHA or Hub revision, status, and relation identifiers so a session can cite and re-read the same revision.
- Session start may accept `knowledge_refs[]` or a task relation and return a bounded list of relevant references. It does not inject whole source documents by default.
- Memory Index entries are labeled `memory`, never represented as a canonical design doc or accepted ADR.

## 6. Conflict, audit, and failure behavior

- Snapshot revisions are immutable. New content appends a revision; deletes create a tombstone rather than erase provenance.
- DCR writes are optimistic-concurrency checked with `expected_version` and idempotent by request ID.
- Each write and decision has an event in the same transaction. Decision events include actual principal identity and before/after states.
- Source fetch, parsing, indexing, and commit comparison failures produce an explicit failed/partial sync report. Existing indexed revision stays readable and is marked stale.
- Git export instructions include exact expected SHA and content hash. Consumers must refuse to apply if either no longer matches.

## 7. Proposed parity contract

Python and Go expose the same MCP tool schemas, HTTP JSON shapes, transitions, role checks, error codes, stale behavior, and SQL schema version. Python remains a contract reference until the owner approves any change to the current Go/Python shadow policy. The implementation plan must add conformance cases for two projects, two callsigns, web principal, owner/editor, conflict, replay, stale source, superseded ADR, and export mismatch.

## 8. Open design decisions

1. D1 accepted: hybrid authority as specified in §1.1.
2. D2 accepted: new ADR and `supersedes` relation; existing ADR is never edited in place by DCR acceptance.
3. D3 accepted: project-only visibility; cross-project search is excluded.
