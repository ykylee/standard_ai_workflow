"""Project-scoped knowledge snapshots and decision change records."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from workflow_kit.hub import approval_grants, embedding
from workflow_kit.hub.errors import HubError, forbidden, invalid_field, not_found, version_conflict
from workflow_kit.hub.store import Ctx, Store, _iso, _json, scan_secrets
from workflow_kit.hub.wiki import Wiki

_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_PATH = re.compile(r"^(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.md$")
_ADR_PATH = re.compile(r"(?:^|/)adr-\d{3,}-.+\.md$", re.I)
_ADR_STATUS = re.compile(r"^status:\s*([a-z_-]+)\s*$", re.M | re.I)


def _frontmatter(body: str) -> str:
    if body.startswith("---\n"):
        end = body.find("\n---", 4)
        if end > 0:
            return body[4:end]
    return ""


def _fm_value(body: str, key: str) -> str:
    fm = _frontmatter(body)
    if not fm:
        return ""
    match = re.search(rf"^{re.escape(key)}:\s*(.*?)\s*$", fm, re.M | re.I)
    return match.group(1).strip() if match else ""


def _fm_list(body: str, key: str) -> list[str]:
    raw = _fm_value(body, key)
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed if isinstance(x, str) and x]
    except (TypeError, ValueError):
        pass
    cleaned = raw.strip().strip("\"'")
    if cleaned and cleaned not in ("[]", "null"):
        return [part.strip().strip("\"'") for part in cleaned.split(",") if part.strip()]
    return []


def _body_status(body: str, fallback: str) -> str:
    raw = _fm_value(body, "status")
    if raw:
        value = raw.strip().strip("\"'").lower()
        if value:
            return value
    match = _ADR_STATUS.search(body)
    return match.group(1).lower() if match else fallback


def _mark_adr_superseded(body: str, new_ref: str) -> str:
    """ADR 본문 frontmatter 만 superseded 로 표시한다 — 본문 나머지는 그대로 둔다."""
    if body.startswith("---\n"):
        end = body.find("\n---", 4)
        if end > 0:
            lines = body[4:end].split("\n")
            out: list[str] = []
            has_status = has_by = False
            for line in lines:
                if re.match(r"^status:\s*", line, re.I):
                    out.append("status: superseded")
                    has_status = True
                elif re.match(r"^superseded_by:\s*", line, re.I):
                    out.append(f"superseded_by: {new_ref}")
                    has_by = True
                else:
                    out.append(line)
            if not has_status:
                out.append("status: superseded")
            if not has_by:
                out.append(f"superseded_by: {new_ref}")
            return "---\n" + "\n".join(out) + body[end:]
    return f"---\ntype: decision\nstatus: superseded\nsuperseded_by: {new_ref}\n---\n\n{body}"


def _canonical_ref(ref: str) -> str:
    if not isinstance(ref, str):
        return ""
    if ref.startswith("hub-wiki:"):
        return "hub-wiki:" + ref[len("hub-wiki:"):].rsplit("@", 1)[0]
    if ref.startswith("hub-dcr:"):
        return "hub-dcr:" + ref[len("hub-dcr:"):].rsplit("@", 1)[0]
    if ref.startswith("hub-memory:"):
        return "hub-memory:" + ref[len("hub-memory:"):].rsplit("@", 1)[0]
    if ref.startswith("git:"):
        value = ref[4:].rsplit("@", 1)[0]
        repo, sep, path = value.partition(":")
        return f"{repo}:{path}" if sep else ref
    return ref


def _json_list(raw: Any) -> list[str]:
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def check_source(conn: Any, pid: str, source_id: Any, repo_key: Any, allowlist: Any) -> tuple[str, str, list[str]]:
    """지식 원본 등록의 검사 — 도구와 승인 요청이 같은 함수로 잰다. 경로는 처음 나온 순서로 겹침을 뺀다."""
    if not isinstance(source_id, str) or not _ID.fullmatch(source_id):
        raise invalid_field("source_id", "영문·숫자·._- 1~80자")
    if not isinstance(allowlist, list) or not allowlist or len(allowlist) > 500:
        raise invalid_field("allowlist", "허용할 markdown 경로가 하나 이상 필요해요")
    paths: list[str] = []
    for raw in allowlist:
        if not isinstance(raw, str) or not _PATH.fullmatch(raw) or ".." in raw.split("/"):
            raise invalid_field("allowlist", f"안전한 상대 .md 경로가 아니에요: {raw!r}")
        if raw not in paths:
            paths.append(raw)
    aliases = {r[0] for r in conn.execute("SELECT key FROM project_alias WHERE project_id=?", (pid,))}
    if not isinstance(repo_key, str) or repo_key not in aliases:
        raise invalid_field("repo_key", "프로젝트에 등록된 저장소 키가 아니에요")
    existing = conn.execute("SELECT version FROM knowledge_source WHERE project_id=? AND id=?", (pid, source_id)).fetchone()
    if existing:
        raise version_conflict(existing[0], {"source_id": source_id})
    # 저장소 하나에 원본은 하나 (DB 유일 제약) — 부딪치기 전에 이유를 말한다
    taken = conn.execute("SELECT id FROM knowledge_source WHERE project_id=? AND repo_key=?", (pid, repo_key)).fetchone()
    if taken:
        raise HubError(409, "source_exists_for_repo", f"이 저장소에는 이미 지식 원본이 있어요: {taken[0]}", {"source_id": taken[0]})
    return source_id, repo_key, paths


class Knowledge:
    def __init__(self, store: Store) -> None:
        self.store = store

    def _identity(self, ctx: Ctx, owner: bool = False) -> tuple[Any, str]:
        p = self.store._need_callsign(ctx)
        assert p.project_id and p.callsign
        if owner and (
            p.kind != "callsign"
            or p.callsign_kind != "human"
            or not p.human_approved
            or p.role != "owner"
        ):
            raise forbidden("DCR 결정에는 승인된 human project owner가 필요해요")
        return p, p.project_id

    def _read_identity(self, ctx: Ctx) -> tuple[Any, str]:
        p = self.store._need_reader(ctx)
        assert p.project_id
        return p, p.project_id

    def source_register(
        self, ctx: Ctx, source_id: str, repo_key: str, allowlist: list[Any], approval_id: str | None = None
    ) -> dict[str, Any]:
        """지식 원본 등록 — 승인된 human 소유자, 또는 같은 대상을 화면에서 승인받은 콜사인(approval_id)."""
        if approval_id:
            p = self.store._need_callsign(ctx)
            pid = str(p.project_id)
            with self.store.read() as conn:
                source_id, repo_key, paths = check_source(conn, pid, source_id, repo_key, allowlist)
            approval_grants.authorize(self.store, ctx, approval_id, "knowledge_source_register",
                                      source_id=source_id, repo_key=repo_key, allowlist=paths)
        else:
            p = self.store._need_callsign(ctx)
            if not (p.kind == "callsign" and p.callsign_kind == "human" and p.human_approved and p.role == "owner"):
                raise forbidden("지식 원본 등록은 승인된 human 소유자가 하거나, hub_approval_request(action={type: knowledge_source_register, "
                                "source_id, repo_key, allowlist}) 로 화면 승인을 받은 approval_id 가 필요해요")
            pid = str(p.project_id)
        with self.store.write() as conn:
            source_id, repo_key, paths = check_source(conn, pid, source_id, repo_key, allowlist)
            if approval_id:
                approval_grants.consume(conn, ctx, pid, approval_id)
            now = _iso(ctx.now)
            conn.execute(
                "INSERT INTO knowledge_source(project_id,id,kind,authority,repo_key,allowlist_json,created_by,created_at) VALUES(?,?,'git','git',?,?,?,?)",
                (pid, source_id, repo_key, _json(paths), p.callsign, now),
            )
            self.store._event(
                conn,
                ctx,
                pid,
                "knowledge_source",
                source_id,
                "register",
                None,
                {"repo_key": repo_key, "allowlist": paths},
            )
        return {
            "source_id": source_id,
            "repo_key": repo_key,
            "allowlist": paths,
            "authority": "git",
            "version": 1,
        }

    def sync(
        self, ctx: Ctx, source_id: str, commit_sha: str, documents: list[Any]
    ) -> dict[str, Any]:
        p, pid = self._identity(ctx)
        if not isinstance(commit_sha, str) or not _SHA.fullmatch(commit_sha.lower()):
            raise invalid_field("commit_sha", "40자리 이하 16진 커밋 SHA가 필요해요")
        if not isinstance(documents, list) or not documents or len(documents) > 500:
            raise invalid_field("documents", "문서가 1~500개 필요해요")
        with self.store.read() as conn:
            source = conn.execute(
                "SELECT * FROM knowledge_source WHERE project_id=? AND id=? AND enabled=1",
                (pid, source_id),
            ).fetchone()
        if not source:
            raise not_found(f"knowledge source가 없어요: {source_id}")
        allowed = set(json.loads(source["allowlist_json"]))
        clean = []
        for i, item in enumerate(documents):
            if not isinstance(item, dict) or set(item) - {"path", "title", "body"}:
                raise invalid_field(f"documents[{i}]", "path, title, body 필드만 허용해요")
            path, title, body = item.get("path"), item.get("title"), item.get("body")
            if path not in allowed:
                raise forbidden(f"source allowlist에 없는 경로: {path}")
            if (
                not isinstance(title, str)
                or not title.strip()
                or not isinstance(body, str)
                or not body.strip()
                or len(body.encode()) > 192 * 1024
            ):
                raise invalid_field(
                    f"documents[{i}]", "title/body가 비었거나 본문이 192KB를 넘어요"
                )
            scan_secrets(body, f"documents[{i}].body")
            clean.append((path, title.strip(), body))
        now = _iso(ctx.now)
        added = []
        with self.store.write() as conn:
            for path, title, body in clean:
                digest = hashlib.sha256(body.encode()).hexdigest()
                last = conn.execute(
                    "SELECT revision,content_sha256,commit_sha FROM knowledge_revision WHERE project_id=? AND source_id=? AND path=? ORDER BY revision DESC LIMIT 1",
                    (pid, source_id, path),
                ).fetchone()
                pending = conn.execute(
                    "SELECT id,target_refs_json FROM decision_change WHERE project_id=? AND status='approved_pending_export' AND adr_path=? AND adr_sha256=?",
                    (pid, path, digest),
                ).fetchall()
                for dcr in pending:
                    conn.execute(
                        "UPDATE decision_change SET status='accepted',version=version+1,updated_at=? WHERE project_id=? AND id=?",
                        (now, pid, dcr["id"]),
                    )
                    for target in json.loads(dcr["target_refs_json"]):
                        if (
                            isinstance(target, str)
                            and target.startswith("git:")
                            and ":" in target[4:]
                        ):
                            old_path = target[4:].split(":", 1)[1].split("@", 1)[0]
                            if re.search(r"(?:^|/)adr-[^/]+\.md$", old_path):
                                conn.execute(
                                    "UPDATE knowledge_revision SET status='superseded' WHERE project_id=? AND path=? AND status='active'",
                                    (pid, old_path),
                                )
                    conn.execute(
                        "INSERT INTO decision_event(project_id,dcr_id,at,actor,op,after_json) VALUES(?,?,?,?,?,?)",
                        (
                            pid,
                            dcr["id"],
                            now,
                            p.callsign,
                            "publish_confirmed",
                            _json(
                                {
                                    "path": path,
                                    "content_sha256": digest,
                                    "commit_sha": commit_sha.lower(),
                                }
                            ),
                        ),
                    )
                if (
                    last
                    and last["content_sha256"] == digest
                    and last["commit_sha"] == commit_sha.lower()
                ):
                    added.append({"path": path, "revision": last["revision"], "unchanged": True})
                    continue
                if last and "/decisions/adr-" in f"/{path}" and not pending:
                    raise HubError(
                        409, "adr_requires_dcr", f"기존 ADR은 DCR 승인으로만 새 판을 만들어요: {path}"
                    )
                if last:
                    conn.execute(
                        "UPDATE knowledge_revision SET status='superseded' WHERE project_id=? AND source_id=? AND path=? AND status='active'",
                        (pid, source_id, path),
                    )
                revision = (last["revision"] if last else 0) + 1
                conn.execute(
                    "INSERT INTO knowledge_revision(project_id,source_id,path,revision,commit_sha,content_sha256,title,body_md,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        pid,
                        source_id,
                        path,
                        revision,
                        commit_sha.lower(),
                        digest,
                        title,
                        body,
                        p.callsign,
                        now,
                    ),
                )
                added.append({"path": path, "revision": revision, "content_sha256": digest})
            self.store._event(
                conn,
                ctx,
                pid,
                "knowledge_source",
                source_id,
                "sync",
                None,
                {"commit_sha": commit_sha.lower(), "documents": added},
            )
        return {"source_id": source_id, "commit_sha": commit_sha.lower(), "documents": added}

    def _relation_index(self, conn: Any, pid: str) -> dict[str, Any]:
        wiki_versions = {
            r["path"]: r["version"]
            for r in conn.execute("SELECT path,version FROM wiki_page WHERE project_id=?", (pid,))
        }
        affected_by: dict[str, list[str]] = {}
        superseded_by: dict[str, list[str]] = {}
        records_by_adr: dict[str, str] = {}
        dcrs: dict[str, dict[str, Any]] = {}
        for d in conn.execute(
            "SELECT id,status,version,target_refs_json,adr_path,supersedes_json FROM decision_change WHERE project_id=? ORDER BY created_at",
            (pid,),
        ):
            ref = f"hub-dcr:{d['id']}@{d['version']}"
            targets = _json_list(d["target_refs_json"])
            supersedes = _json_list(d["supersedes_json"])
            adr_path = d["adr_path"] or ""
            adr_ref = f"hub-wiki:{adr_path}@{wiki_versions.get(adr_path, 1)}" if adr_path else ""
            dcrs[d["id"]] = {
                "ref": ref, "targets": targets, "supersedes": supersedes,
                "adr_ref": adr_ref, "adr_path": adr_path,
            }
            for target in targets:
                affected_by.setdefault(_canonical_ref(target), []).append(ref)
            for old in supersedes:
                if adr_ref:
                    superseded_by.setdefault(_canonical_ref(old), []).append(adr_ref)
            if adr_path:
                records_by_adr[f"hub-wiki:{adr_path}"] = ref
        return {
            "affected_by": affected_by, "superseded_by": superseded_by,
            "records_by_adr": records_by_adr, "dcrs": dcrs,
        }

    def _relations_for(
        self, index: dict[str, Any], *, ref: str, canonical_ref: str, kind: str,
        body: str, dcr_id: str | None = None,
    ) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def add(relation: str, target: str) -> None:
            if not target or target == ref or (relation, target) in seen:
                return
            seen.add((relation, target))
            out.append({"relation": relation, "ref": target})

        if kind in ("adr", "design_doc", "wiki"):
            for old in _fm_list(body, "supersedes"):
                add("supersedes", old)
            for new in _fm_list(body, "superseded_by"):
                add("superseded_by", new)
            for dcr_ref in index["affected_by"].get(canonical_ref, []):
                add("affected_by", dcr_ref)
            for new_ref in index["superseded_by"].get(canonical_ref, []):
                add("superseded_by", new_ref)
            if kind == "adr":
                dcr_ref = index["records_by_adr"].get(canonical_ref)
                if dcr_ref:
                    add("records", dcr_ref)
        if kind == "dcr" and dcr_id and dcr_id in index["dcrs"]:
            meta = index["dcrs"][dcr_id]
            for target in meta["targets"]:
                add("records", target)
            for old in meta["supersedes"]:
                add("supersedes", old)
            if meta["adr_ref"]:
                add("records", meta["adr_ref"])
        return out

    def search(
        self,
        ctx: Ctx,
        query: str,
        limit: int = 20,
        kinds: list[Any] | None = None,
        statuses: list[Any] | None = None,
        source_ids: list[Any] | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        _, pid = self._read_identity(ctx)
        if not isinstance(query, str) or not query.strip():
            raise invalid_field("query", "검색어가 비었어요")

        def filter_values(raw: Any, field: str) -> set[str] | None:
            if raw is None:
                return None
            if not isinstance(raw, list) or any(not isinstance(x, str) or not x.strip() for x in raw):
                raise invalid_field(field, "문자열 배열이어야 해요")
            return set(raw)

        kind_filter = filter_values(kinds, "kinds")
        status_filter = filter_values(statuses, "statuses")
        source_filter = filter_values(source_ids, "source_ids")
        if task_id is not None and (not isinstance(task_id, str) or not task_id.strip()):
            raise invalid_field("task_id", "비어 있지 않은 task ID가 필요해요")
        words = query.lower().split()
        hits: list[dict[str, Any]] = []
        lexical_refs: set[str] = set()
        semantic_refs: set[str] = set()
        semantic_counts = {"git": 0, "wiki": 0, "dcr": 0, "memory": 0}
        with self.store.read() as conn:
            relation_index = self._relation_index(conn, pid)
            task_text = ""
            if task_id is not None:
                task = conn.execute(
                    "SELECT title,description,plan_md,fields_json FROM task WHERE project_id=? AND id=?",
                    (pid, task_id.strip()),
                ).fetchone()
                if not task:
                    raise not_found(f"task가 없어요: {task_id}")
                task_text = "\n".join(str(task[k]) for k in ("title", "description", "plan_md", "fields_json"))
            rows = conn.execute(
                "SELECT r.*,s.repo_key FROM knowledge_revision r JOIN knowledge_source s ON s.project_id=r.project_id AND s.id=r.source_id WHERE r.project_id=? AND r.revision=(SELECT MAX(r2.revision) FROM knowledge_revision r2 WHERE r2.project_id=r.project_id AND r2.source_id=r.source_id AND r2.path=r.path) ORDER BY r.path",
                (pid,),
            ).fetchall()
            for r in rows:
                hay = f"{r['path']}\n{r['title']}\n{r['body_md']}".lower()
                lexical = all(w in hay for w in words)
                if lexical or (embedding.configured() and semantic_counts["git"] < 50):
                    is_adr = bool(_ADR_PATH.search(r["path"])) or "adr_id:" in r["body_md"]
                    status = (
                        "superseded"
                        if r["status"] == "superseded"
                        else (_body_status(r["body_md"], r["status"]) if is_adr else r["status"])
                    )
                    ref = f"git:{r['repo_key']}:{r['path']}@{r['commit_sha']}"
                    canonical = f"{r['repo_key']}:{r['path']}"
                    kind = "adr" if is_adr else "design_doc"
                    hits.append(
                        {
                            "ref": ref,
                            "canonical_ref": canonical,
                            "kind": kind,
                            "title": r["title"],
                            "path": r["path"],
                            "status": status,
                            "authority": "git",
                            "revision": r["revision"],
                            "source_sha": r["commit_sha"],
                            "content_sha256": r["content_sha256"],
                            "updated_at": r["created_at"],
                            "relations": self._relations_for(
                                relation_index, ref=ref, canonical_ref=canonical, kind=kind, body=r["body_md"]
                            ),
                            "excerpt": r["body_md"][:240],
                            "_source_id": r["source_id"],
                        }
                    )
                    if lexical:
                        lexical_refs.add(hits[-1]["ref"])
                    if embedding.configured() and semantic_counts["git"] < 50:
                        semantic_refs.add(hits[-1]["ref"])
                        semantic_counts["git"] += 1
            wiki = conn.execute(
                "SELECT path,body_md,version,updated_at FROM wiki_page WHERE project_id=? ORDER BY path",
                (pid,),
            ).fetchall()
            for r in wiki:
                hay = f"{r['path']}\n{r['body_md']}".lower()
                lexical = all(w in hay for w in words)
                if lexical or (embedding.configured() and semantic_counts["wiki"] < 50):
                    is_adr = (
                        bool(_ADR_PATH.search(r["path"]))
                        or "adr_id:" in r["body_md"]
                        or _fm_value(r["body_md"], "type").lower() == "decision"
                    )
                    kind = "adr" if is_adr else "wiki"
                    ref = f"hub-wiki:{r['path']}@{r['version']}"
                    canonical = f"hub-wiki:{r['path']}"
                    hits.append(
                        {
                            "ref": ref,
                            "canonical_ref": canonical,
                            "kind": kind,
                            "title": r["path"],
                            "path": r["path"],
                            "status": _body_status(r["body_md"], "active"),
                            "authority": "hub",
                            "revision": r["version"],
                            "source_sha": None,
                            "content_sha256": hashlib.sha256(r["body_md"].encode()).hexdigest(),
                            "updated_at": r["updated_at"],
                            "relations": self._relations_for(
                                relation_index, ref=ref, canonical_ref=canonical, kind=kind, body=r["body_md"]
                            ),
                            "excerpt": r["body_md"][:240],
                        }
                    )
                    if lexical:
                        lexical_refs.add(hits[-1]["ref"])
                    if embedding.configured() and semantic_counts["wiki"] < 50:
                        semantic_refs.add(hits[-1]["ref"])
                        semantic_counts["wiki"] += 1
            for r in conn.execute(
                "SELECT id,title,rationale,proposal_md,status,version,updated_at FROM decision_change WHERE project_id=? ORDER BY created_at",
                (pid,),
            ):
                hay = f"{r['id']}\n{r['title']}\n{r['rationale']}\n{r['proposal_md']}".lower()
                lexical = all(w in hay for w in words)
                if lexical or (embedding.configured() and semantic_counts["dcr"] < 50):
                    content = f"{r['rationale']}\n{r['proposal_md']}"
                    ref = f"hub-dcr:{r['id']}@{r['version']}"
                    canonical = f"hub-dcr:{r['id']}"
                    hits.append(
                        {
                            "ref": ref,
                            "canonical_ref": canonical,
                            "kind": "dcr",
                            "title": r["title"],
                            "path": None,
                            "status": r["status"],
                            "authority": "hub",
                            "revision": r["version"],
                            "source_sha": None,
                            "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
                            "updated_at": r["updated_at"],
                            "relations": self._relations_for(
                                relation_index, ref=ref, canonical_ref=canonical, kind="dcr",
                                body=content, dcr_id=r["id"],
                            ),
                            "excerpt": content[:240],
                        }
                    )
                    if lexical:
                        lexical_refs.add(hits[-1]["ref"])
                    if embedding.configured() and semantic_counts["dcr"] < 50:
                        semantic_refs.add(hits[-1]["ref"])
                        semantic_counts["dcr"] += 1
            for r in conn.execute(
                "SELECT id,body_json,version,updated_at FROM memory_entry WHERE project_id=? ORDER BY id",
                (pid,),
            ):
                hay = f"{r['id']}\n{r['body_json']}".lower()
                lexical = all(w in hay for w in words)
                if lexical or (embedding.configured() and semantic_counts["memory"] < 50):
                    hits.append(
                        {
                            "ref": f"hub-memory:{r['id']}@{r['version']}",
                            "canonical_ref": f"hub-memory:{r['id']}",
                            "kind": "memory",
                            "title": r["id"],
                            "path": None,
                            "status": "active",
                            "authority": "hub",
                            "revision": r["version"],
                            "source_sha": None,
                            "content_sha256": hashlib.sha256(r["body_json"].encode()).hexdigest(),
                            "updated_at": r["updated_at"],
                            "relations": [],
                            "excerpt": r["body_json"][:240],
                        }
                    )
                    if lexical:
                        lexical_refs.add(hits[-1]["ref"])
                    if embedding.configured() and semantic_counts["memory"] < 50:
                        semantic_refs.add(hits[-1]["ref"])
                        semantic_counts["memory"] += 1
        if kind_filter:
            hits = [h for h in hits if h["kind"] in kind_filter]
        if status_filter:
            hits = [h for h in hits if h["status"] in status_filter]
        if source_filter:
            hits = [h for h in hits if h.get("_source_id") in source_filter and h["authority"] == "git"]
        if task_id is not None:
            hits = [h for h in hits if h["ref"] in task_text or h["canonical_ref"] in task_text]
        for h in hits:
            h.pop("_source_id", None)
        search_mode = "keyword"
        if embedding.configured() and hits:
            semantic_hits = [h for h in hits if h["ref"] in semantic_refs]
            scored = embedding.rank(query, [(h["content_sha256"], f"{h['title']}\n{h['path'] or ''}\n{h['excerpt']}") for h in semantic_hits])
            scored = [(semantic_hits[index]["ref"], score) for index, (_, score) in enumerate(scored)]
            if scored:
                lexical_order = {ref: i for i, ref in enumerate(ref for ref in (h["ref"] for h in hits) if ref in lexical_refs)}
                semantic_order = {ref: i for i, (ref, _) in enumerate(sorted(scored, key=lambda item: item[1], reverse=True))}
                hits.sort(key=lambda h: (
                    (1 / (60 + lexical_order[h["ref"]]) if h["ref"] in lexical_order else 0)
                    + (1 / (60 + semantic_order[h["ref"]]) if h["ref"] in semantic_order else 0)
                ), reverse=True)
                search_mode = "hybrid"
            else:
                hits = [h for h in hits if h["ref"] in lexical_refs]
        return {"query": query, "search_mode": search_mode, "hits": hits[: max(1, min(limit, 100))], "total": len(hits)}

    def get(self, ctx: Ctx, ref: str) -> dict[str, Any]:
        _, pid = self._read_identity(ctx)
        if not isinstance(ref, str):
            raise invalid_field("ref", "문자열이어야 해요")
        with self.store.read() as conn:
            relation_index = self._relation_index(conn, pid)
            if ref.startswith("hub-dcr:"):
                key, sep, rev = ref[len("hub-dcr:") :].rpartition("@")
                if not sep or not rev.isdigit():
                    raise invalid_field("ref", "hub-dcr:id@version 형식")
                row = conn.execute(
                    "SELECT id,title,status,version,proposal_md FROM decision_change WHERE project_id=? AND id=?",
                    (pid, key),
                ).fetchone()
                if not row or row["version"] != int(rev):
                    raise not_found(f"knowledge ref가 없어요: {ref}")
                result = self.dcr_get(ctx, key)
                result["relations"] = self._relations_for(
                    relation_index, ref=ref, canonical_ref=f"hub-dcr:{key}",
                    kind="dcr", body="", dcr_id=key,
                )
                return result
            if ref.startswith("hub-memory:"):
                key, sep, rev = ref[len("hub-memory:") :].rpartition("@")
                if not sep or not rev.isdigit():
                    raise invalid_field("ref", "hub-memory:id@version 형식")
                row = conn.execute(
                    "SELECT body_json,version,updated_by,updated_at FROM memory_entry WHERE project_id=? AND id=? AND version=?",
                    (pid, key, int(rev)),
                ).fetchone()
                if not row:
                    raise not_found(f"knowledge ref가 없어요: {ref}")
                return {
                    "ref": ref,
                    "kind": "memory",
                    "id": key,
                    "body": json.loads(row["body_json"]),
                    "authority": "hub",
                    "revision": row["version"],
                    "updated_by": row["updated_by"],
                    "updated_at": row["updated_at"],
                    "relations": [],
                }
            if ref.startswith("hub-wiki:"):
                key, sep, rev = ref[len("hub-wiki:") :].rpartition("@")
                if not sep or not rev.isdigit():
                    raise invalid_field("ref", "hub-wiki:path@revision 형식")
                row = conn.execute(
                    "SELECT path,body_md,revision,status,updated_at FROM wiki_page_revision WHERE project_id=? AND path=? AND revision=?",
                    (pid, key, int(rev)),
                ).fetchone()
                if not row:
                    raise not_found(f"knowledge ref가 없어요: {ref}")
                if row["status"] == "tombstone":
                    raise not_found(f"위키 revision은 삭제 표식이에요: {ref}")
                is_adr = (
                    bool(_ADR_PATH.search(row["path"]))
                    or "adr_id:" in row["body_md"]
                    or _fm_value(row["body_md"], "type").lower() == "decision"
                )
                kind = "adr" if is_adr else "wiki"
                canonical = f"hub-wiki:{row['path']}"
                return {
                    "ref": ref,
                    "kind": kind,
                    "path": row["path"],
                    "body": row["body_md"],
                    "revision": row["revision"],
                    "status": _body_status(row["body_md"], row["status"] if row["status"] != "active" else "active"),
                    "authority": "hub",
                    "updated_at": row["updated_at"],
                    "relations": self._relations_for(
                        relation_index, ref=ref, canonical_ref=canonical,
                        kind=kind, body=row["body_md"],
                    ),
                }
            m = re.fullmatch(r"git:([^:]+):(.+)@([0-9a-f]{7,40})", ref)
            if not m:
                raise invalid_field(
                    "ref", "git:repo_key:path@commit 또는 hub-wiki:path@revision 형식"
                )
            row = conn.execute(
                "SELECT r.*,s.repo_key FROM knowledge_revision r JOIN knowledge_source s ON s.project_id=r.project_id AND s.id=r.source_id WHERE r.project_id=? AND s.repo_key=? AND r.path=? AND r.commit_sha=? ORDER BY r.revision DESC LIMIT 1",
                (pid, m.group(1), m.group(2), m.group(3)),
            ).fetchone()
            if not row:
                raise not_found(f"knowledge ref가 없어요: {ref}")
            is_adr = bool(_ADR_PATH.search(row["path"])) or "adr_id:" in row["body_md"]
            kind = "adr" if is_adr else "design_doc"
            status = (
                "superseded"
                if row["status"] == "superseded"
                else (_body_status(row["body_md"], row["status"]) if is_adr else row["status"])
            )
            canonical = f"{m.group(1)}:{m.group(2)}"
            return {
                "ref": ref,
                "kind": kind,
                "path": row["path"],
                "title": row["title"],
                "body": row["body_md"],
                "authority": "git",
                "revision": row["revision"],
                "source_sha": row["commit_sha"],
                "content_sha256": row["content_sha256"],
                "status": status,
                "relations": self._relations_for(
                    relation_index, ref=ref, canonical_ref=canonical,
                    kind=kind, body=row["body_md"],
                ),
            }

    def dcr_list(self, ctx: Ctx, status: str | None = None) -> dict[str, Any]:
        _, pid = self._read_identity(ctx)
        with self.store.read() as conn:
            if status:
                rows = conn.execute(
                    "SELECT id,title,status,version,author,reviewer,created_at,updated_at FROM decision_change WHERE project_id=? AND status=? ORDER BY created_at DESC",
                    (pid, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id,title,status,version,author,reviewer,created_at,updated_at FROM decision_change WHERE project_id=? ORDER BY created_at DESC",
                    (pid,),
                ).fetchall()
        return {"dcrs": [dict(r) for r in rows]}

    def dcr_get(self, ctx: Ctx, dcr_id: str) -> dict[str, Any]:
        _, pid = self._read_identity(ctx)
        with self.store.read() as conn:
            row = conn.execute(
                "SELECT * FROM decision_change WHERE project_id=? AND id=?", (pid, dcr_id)
            ).fetchone()
            if not row:
                raise not_found(f"DCR이 없어요: {dcr_id}")
            result = dict(row)
            for key in ("target_refs_json", "base_revisions_json", "supersedes_json"):
                result[key.removesuffix("_json")] = json.loads(result.pop(key))
            result["timeline"] = [
                dict(e)
                for e in conn.execute(
                    "SELECT at,actor,op,before_json,after_json FROM decision_event WHERE project_id=? AND dcr_id=? ORDER BY seq",
                    (pid, dcr_id),
                )
            ]
        return result

    def dcr_create(
        self,
        ctx: Ctx,
        title: str,
        rationale: str,
        proposal: str,
        target_refs: list[Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        p, pid = self._identity(ctx)
        if not all(isinstance(x, str) and x.strip() for x in (title, rationale, proposal)):
            raise invalid_field("DCR", "title, rationale, proposal이 필요해요")
        if len((title + rationale + proposal).encode("utf-8")) > 150 * 1024:
            raise invalid_field("DCR", "DCR 본문 합계는 150KB까지")
        for value, field in ((title, "title"), (rationale, "rationale"), (proposal, "proposal")):
            scan_secrets(value, field)
        refs = target_refs or []
        if not isinstance(refs, list) or any(not isinstance(x, str) for x in refs):
            raise invalid_field("target_refs", "문자열 배열이어야 해요")
        base_revisions: dict[str, Any] = {}
        for ref in refs:
            current = self.get(ctx, ref)
            base_revisions[ref] = {
                "revision": current["revision"],
                "source_sha": current.get("source_sha"),
                "content_sha256": current.get("content_sha256"),
            }

        def do(conn: Any) -> dict[str, Any]:
            row = conn.execute(
                "SELECT COALESCE(MAX(CAST(SUBSTR(id,5) AS INTEGER)),0)+1 FROM decision_change WHERE project_id=?",
                (pid,),
            ).fetchone()
            dcr_id = f"DCR-{row[0]:04d}"
            now = _iso(ctx.now)
            conn.execute(
                "INSERT INTO decision_change(project_id,id,title,rationale,proposal_md,target_refs_json,base_revisions_json,status,author,created_at,updated_at) VALUES(?,?,?,?,?,?,?,'open',?,?,?)",
                (
                    pid,
                    dcr_id,
                    title.strip(),
                    rationale.strip(),
                    proposal,
                    _json(refs),
                    _json(base_revisions),
                    p.callsign,
                    now,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO decision_event(project_id,dcr_id,at,actor,op,after_json) VALUES(?,?,?,?,?,?)",
                (
                    pid,
                    dcr_id,
                    now,
                    p.callsign,
                    "create",
                    _json({"status": "open", "title": title.strip()}),
                ),
            )
            return {"id": dcr_id, "status": "open", "version": 1, "title": title.strip()}

        return self.store.idempotent(ctx, request_id, do)

    def dcr_update(
        self,
        ctx: Ctx,
        dcr_id: str,
        expected_version: int,
        fields: dict[str, Any],
        request_id: str | None = None,
    ) -> dict[str, Any]:
        p, pid = self._identity(ctx)
        if not isinstance(fields, dict) or not fields:
            raise invalid_field("fields", "바꿀 칸이 하나 이상 필요해요")
        unknown = sorted(set(fields) - {"title", "rationale", "proposal", "target_refs"})
        if unknown:
            raise invalid_field("fields", f"허용 칸은 title · rationale · proposal · target_refs 예요: {', '.join(unknown)}")
        for field in ("title", "rationale", "proposal"):
            if field in fields:
                value = fields[field]
                if not isinstance(value, str) or not value.strip():
                    raise invalid_field(field, "비어 있지 않은 문자열이 필요해요")
                scan_secrets(value, field)
        new_refs: list[str] | None = None
        new_bases: dict[str, Any] | None = None
        if "target_refs" in fields:
            raw_refs = fields["target_refs"]
            if not isinstance(raw_refs, list) or any(not isinstance(x, str) for x in raw_refs):
                raise invalid_field("target_refs", "문자열 배열이어야 해요")
            new_refs = list(raw_refs)
            new_bases = {}
            for ref in new_refs:
                current = self.get(ctx, ref)
                new_bases[ref] = {
                    "revision": current["revision"],
                    "source_sha": current.get("source_sha"),
                    "content_sha256": current.get("content_sha256"),
                }

        def do(conn: Any) -> dict[str, Any]:
            row = conn.execute(
                "SELECT * FROM decision_change WHERE project_id=? AND id=?", (pid, dcr_id)
            ).fetchone()
            if not row:
                raise not_found(f"DCR이 없어요: {dcr_id}")
            if row["version"] != expected_version:
                raise version_conflict(row["version"], dict(row))
            if row["status"] != "open":
                raise HubError(409, "invalid_dcr_transition", f"open 상태만 바꿀 수 있어요: {row['status']}")
            title = str(fields.get("title", row["title"])).strip()
            rationale = str(fields.get("rationale", row["rationale"])).strip()
            proposal = str(fields.get("proposal", row["proposal_md"]))
            if len((title + rationale + proposal).encode("utf-8")) > 150 * 1024:
                raise invalid_field("DCR", "DCR 본문 합계는 150KB까지")
            target_json = _json(new_refs) if new_refs is not None else row["target_refs_json"]
            base_json = _json(new_bases) if new_bases is not None else row["base_revisions_json"]
            now = _iso(ctx.now)
            conn.execute(
                "UPDATE decision_change SET title=?,rationale=?,proposal_md=?,target_refs_json=?,base_revisions_json=?,version=version+1,updated_at=? WHERE project_id=? AND id=?",
                (title, rationale, proposal, target_json, base_json, now, pid, dcr_id),
            )
            conn.execute(
                "INSERT INTO decision_event(project_id,dcr_id,at,actor,op,before_json,after_json) VALUES(?,?,?,?,?,?,?)",
                (
                    pid, dcr_id, now, p.callsign, "update",
                    _json({"status": "open", "version": expected_version, "title": row["title"]}),
                    _json({"status": "open", "version": expected_version + 1, "title": title, "fields": sorted(fields)}),
                ),
            )
            return {"id": dcr_id, "status": "open", "version": expected_version + 1, "title": title}

        return self.store.idempotent(ctx, request_id, do)

    def dcr_withdraw(
        self,
        ctx: Ctx,
        dcr_id: str,
        expected_version: int,
        rationale: str,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        p, pid = self._identity(ctx)
        if not isinstance(rationale, str) or not rationale.strip():
            raise invalid_field("rationale", "철회 근거가 필요해요")
        scan_secrets(rationale, "rationale")

        def do(conn: Any) -> dict[str, Any]:
            row = conn.execute(
                "SELECT status,version FROM decision_change WHERE project_id=? AND id=?", (pid, dcr_id)
            ).fetchone()
            if not row:
                raise not_found(f"DCR이 없어요: {dcr_id}")
            if row["version"] != expected_version:
                raise version_conflict(row["version"], dict(row))
            if row["status"] != "open":
                raise HubError(409, "invalid_dcr_transition", f"open 상태만 철회할 수 있어요: {row['status']}")
            now = _iso(ctx.now)
            conn.execute(
                "UPDATE decision_change SET status='withdrawn',reviewer=?,decision_rationale=?,version=version+1,updated_at=? WHERE project_id=? AND id=?",
                (p.callsign, rationale.strip(), now, pid, dcr_id),
            )
            conn.execute(
                "INSERT INTO decision_event(project_id,dcr_id,at,actor,op,before_json,after_json) VALUES(?,?,?,?,?,?,?)",
                (
                    pid, dcr_id, now, p.callsign, "withdraw",
                    _json({"status": "open", "version": expected_version}),
                    _json({"status": "withdrawn", "rationale": rationale.strip()}),
                ),
            )
            return {"id": dcr_id, "status": "withdrawn", "version": expected_version + 1}

        return self.store.idempotent(ctx, request_id, do)

    def dcr_decide(
        self,
        ctx: Ctx,
        dcr_id: str,
        expected_version: int,
        outcome: str,
        rationale: str,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        p, pid = self._identity(ctx, owner=True)
        if (
            outcome not in ("approve", "reject")
            or not isinstance(rationale, str)
            or not rationale.strip()
        ):
            raise invalid_field("decision", "approve/reject와 판단 근거가 필요해요")
        scan_secrets(rationale, "rationale")

        def do(conn: Any) -> dict[str, Any]:
            row = conn.execute(
                "SELECT * FROM decision_change WHERE project_id=? AND id=?", (pid, dcr_id)
            ).fetchone()
            if not row:
                raise not_found(f"DCR이 없어요: {dcr_id}")
            if row["version"] != expected_version:
                raise version_conflict(row["version"], dict(row))
            if row["status"] != "open":
                raise HubError(
                    409, "invalid_dcr_transition", f"open 상태만 결정할 수 있어요: {row['status']}"
                )
            if outcome == "approve":
                bases = json.loads(row["base_revisions_json"])
                for ref, base in bases.items():
                    if ref.startswith("hub-wiki:"):
                        path = ref[len("hub-wiki:") :].rsplit("@", 1)[0]
                        current = conn.execute(
                            "SELECT version FROM wiki_page WHERE project_id=? AND path=?",
                            (pid, path),
                        ).fetchone()
                        if not current or current["version"] != base["revision"]:
                            raise HubError(
                                409, "stale_decision_base", f"DCR target가 바뀌었어요: {ref}"
                            )
                    else:
                        match = re.fullmatch(r"git:([^:]+):(.+)@([0-9a-f]{7,40})", ref)
                        if not match:
                            raise invalid_field("target_refs", "유효한 지식 ref가 아니에요")
                        current = conn.execute(
                            "SELECT commit_sha,content_sha256 FROM knowledge_revision r JOIN knowledge_source s ON s.project_id=r.project_id AND s.id=r.source_id WHERE r.project_id=? AND s.repo_key=? AND r.path=? AND r.status='active' ORDER BY r.revision DESC LIMIT 1",
                            (pid, match.group(1), match.group(2)),
                        ).fetchone()
                        if (
                            not current
                            or current["commit_sha"] != base.get("source_sha")
                            or current["content_sha256"] != base.get("content_sha256")
                        ):
                            raise HubError(
                                409, "stale_decision_base", f"DCR target가 바뀌었어요: {ref}"
                            )
            # 승인 = 확정 (소유자 2026-11-26): ADR 은 이 트랜잭션에서 허브 위키 decisions/ 에 쓰이고 DCR 은 곧바로 accepted.
            # Git 저장소에 두는 것은 위키 내보내기(hub_wiki_export)의 일이다 — 승인을 Git 커밋에 묶지 않는다.
            status = "accepted" if outcome == "approve" else "rejected"
            now = _iso(ctx.now)
            adr: str | None = None
            written: dict[str, Any] | None = None
            adr_id = adr_path = digest = ""
            superseded_refs: list[str] = []
            if outcome == "approve":
                max_adr = 0
                # 번호는 Git 지식 원본과 허브 위키의 ADR 을 모두 본다 — 한쪽만 보면 번호가 겹친다
                for item in [*conn.execute("SELECT path,body_md FROM knowledge_revision WHERE project_id=?", (pid,)),
                             *conn.execute("SELECT path,body_md FROM wiki_page WHERE project_id=?", (pid,))]:
                    for match in re.finditer(
                        r"(?:adr_id:\s*ADR-|id:\s*ADR-|(?:^|/)adr-)(\d{3,})",
                        item["path"] + "\n" + item["body_md"],
                        re.I | re.M,
                    ):
                        max_adr = max(max_adr, int(match.group(1)))
                adr_number = max_adr + 1
                adr_id = f"ADR-{adr_number:03d}"
                adr_suffix = f"{adr_number:03d}"
                slug = (
                    re.sub(r"[^a-z0-9]+", "-", row["title"].lower()).strip("-")[:48] or "decision"
                )
                superseded_refs = [
                    r
                    for r in json.loads(row["target_refs_json"])
                    if isinstance(r, str) and re.search(r"(?:^|/)adr-[^/]+\.md(?:@|$)", r)
                ]
                supersedes = json.dumps(superseded_refs, ensure_ascii=False, separators=(",", ":"))
                related = json.dumps(sorted({r[len("hub-wiki:"):].rsplit("@", 1)[0].removesuffix(".md")
                                             for r in json.loads(row["target_refs_json"])
                                             if isinstance(r, str) and r.startswith("hub-wiki:")}),
                                     ensure_ascii=False, separators=(",", ":"))
                day = ctx.now.strftime("%Y-%m-%d")
                adr_path = f"decisions/adr-{adr_suffix}-{slug}.md"
                adr = (
                    f"---\ntype: decision\nstatus: accepted\nadr_id: {adr_id}\ndecided_at: {day}\nalternatives_considered: []\n"
                    f"related_pages: {related}\nsupersedes: {supersedes}\ndcr: {dcr_id}\ncreated: {day}\nupdated: {day}\n---\n\n"
                    f"# {adr_id}: {row['title']}\n\n## Status\n\n**Accepted** ({day} {p.callsign} 승인 · {dcr_id})\n\n"
                    f"## Context\n\n{row['rationale']}\n\n## Decision\n\n{row['proposal_md']}\n\n## Approval\n\n{rationale.strip()}\n"
                )
                scan_secrets(adr, "adr")
                digest = hashlib.sha256(adr.encode()).hexdigest()
                pages: list[dict[str, Any]] = [
                    {"path": adr_path, "body": adr, "expected_version": 0, "delete": False, "source": None}
                ]
                old_wiki_paths: list[str] = []
                for target in superseded_refs:
                    if target.startswith("hub-wiki:"):
                        old_path = target[len("hub-wiki:") :].rsplit("@", 1)[0]
                        old = conn.execute(
                            "SELECT version,body_md FROM wiki_page WHERE project_id=? AND path=?",
                            (pid, old_path),
                        ).fetchone()
                        if old:
                            pages.append({
                                "path": old_path,
                                "body": _mark_adr_superseded(old["body_md"], f"hub-wiki:{adr_path}"),
                                "expected_version": old["version"],
                                "delete": False,
                                "source": None,
                            })
                            old_wiki_paths.append(old_path)
                written = Wiki(self.store).write_pages(
                    conn, ctx, pid, str(p.callsign), pages, f"{adr_id} — {dcr_id} 승인")
                # 대체되는 Git ADR 은 지식 원본에서 superseded 로 (그 문서 자체는 고치지 않는다 — D2)
                for target in superseded_refs:
                    if target.startswith("git:") and ":" in target[4:]:
                        old_path = target[4:].split(":", 1)[1].split("@", 1)[0]
                        conn.execute(
                            "UPDATE knowledge_revision SET status='superseded' WHERE project_id=? AND path=? AND status='active'",
                            (pid, old_path),
                        )
                conn.execute(
                    "UPDATE decision_change SET status=?,reviewer=?,decision_rationale=?,adr_path=?,adr_sha256=?,supersedes_json=?,version=version+1,updated_at=? WHERE project_id=? AND id=?",
                    (status, p.callsign, rationale.strip(), adr_path, digest, _json(superseded_refs), now, pid, dcr_id),
                )
            else:
                conn.execute(
                    "UPDATE decision_change SET status=?,reviewer=?,decision_rationale=?,version=version+1,updated_at=? WHERE project_id=? AND id=?",
                    (status, p.callsign, rationale.strip(), now, pid, dcr_id),
                )
            after_event: dict[str, Any] = {"status": status, "rationale": rationale.strip()}
            if outcome == "approve":
                after_event["supersedes"] = superseded_refs
            conn.execute(
                "INSERT INTO decision_event(project_id,dcr_id,at,actor,op,before_json,after_json) VALUES(?,?,?,?,?,?,?)",
                (
                    pid,
                    dcr_id,
                    now,
                    p.callsign,
                    outcome,
                    _json({"status": "open", "version": expected_version}),
                    _json(after_event),
                ),
            )
            result: dict[str, Any] = {"id": dcr_id, "status": status, "version": expected_version + 1}
            if adr is not None and written is not None:
                result.update(
                    {
                        "adr_id": adr_id,
                        "adr_path": adr_path,
                        "content": adr,
                        "content_sha256": digest,
                        "wiki": {"path": adr_path, "version": written["pages"][0]["version"], "ingest_id": written["ingest_id"]},
                    }
                )
            return result

        return self.store.idempotent(ctx, request_id, do)
