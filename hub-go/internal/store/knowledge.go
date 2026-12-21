package store

import (
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/ykylee/standard_ai_workflow/hub-go/internal/pytext"
	"regexp"
	"sort"
	"strings"
	"time"
)

var knowledgePath = regexp.MustCompile(`^(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.md$`)
var knowledgeID = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$`)
var adrSlugInvalid = regexp.MustCompile(`[^a-z0-9]+`)
var adrNumberPattern = regexp.MustCompile(`(?im)(?:adr_id:\s*ADR-|id:\s*ADR-|(?:^|/)adr-)(\d{3,})`)
var knowledgeADRPath = regexp.MustCompile(`(?i)(?:^|/)adr-\d{3,}-.+\.md$`)
var knowledgeADRStatus = regexp.MustCompile(`(?mi)^status:\s*([a-z_-]+)\s*$`)

func knowledgeFrontmatter(body string) string {
	if strings.HasPrefix(body, "---\n") {
		if end := strings.Index(body[4:], "\n---"); end >= 0 {
			return body[4 : 4+end]
		}
	}
	return ""
}

func knowledgeFMValue(body, key string) string {
	fm := knowledgeFrontmatter(body)
	if fm == "" {
		return ""
	}
	re := regexp.MustCompile(`(?mi)^` + regexp.QuoteMeta(key) + `:\s*(.*?)\s*$`)
	m := re.FindStringSubmatch(fm)
	if len(m) > 1 {
		return strings.TrimSpace(m[1])
	}
	return ""
}

func knowledgeFMList(body, key string) []string {
	raw := strings.TrimSpace(knowledgeFMValue(body, key))
	if raw == "" {
		return nil
	}
	var parsed []any
	if json.Unmarshal([]byte(raw), &parsed) == nil {
		out := []string{}
		for _, item := range parsed {
			if text, ok := item.(string); ok && text != "" {
				out = append(out, text)
			}
		}
		return out
	}
	cleaned := strings.Trim(raw, `"'`)
	if cleaned == "" || cleaned == "[]" || cleaned == "null" {
		return nil
	}
	out := []string{}
	for _, part := range strings.Split(cleaned, ",") {
		part = strings.Trim(strings.TrimSpace(part), `"'`)
		if part != "" {
			out = append(out, part)
		}
	}
	return out
}

func knowledgeBodyStatus(body, fallback string) string {
	raw := knowledgeFMValue(body, "status")
	if raw != "" {
		if value := strings.ToLower(strings.Trim(raw, `"'`)); value != "" {
			return value
		}
	}
	if m := knowledgeADRStatus.FindStringSubmatch(body); len(m) > 1 {
		return strings.ToLower(m[1])
	}
	return fallback
}

func markADRSuperseded(body, newRef string) string {
	if strings.HasPrefix(body, "---\n") {
		if end := strings.Index(body[4:], "\n---"); end >= 0 {
			lines := strings.Split(body[4:4+end], "\n")
			out := []string{}
			hasStatus, hasBy := false, false
			statusRe := regexp.MustCompile(`(?i)^status:\s*`)
			byRe := regexp.MustCompile(`(?i)^superseded_by:\s*`)
			for _, line := range lines {
				switch {
				case statusRe.MatchString(line):
					out = append(out, "status: superseded")
					hasStatus = true
				case byRe.MatchString(line):
					out = append(out, "superseded_by: "+newRef)
					hasBy = true
				default:
					out = append(out, line)
				}
			}
			if !hasStatus {
				out = append(out, "status: superseded")
			}
			if !hasBy {
				out = append(out, "superseded_by: "+newRef)
			}
			return "---\n" + strings.Join(out, "\n") + body[4+end:]
		}
	}
	return "---\ntype: decision\nstatus: superseded\nsuperseded_by: " + newRef + "\n---\n\n" + body
}

func knowledgeCanonicalRef(ref string) string {
	trimRevision := func(v string) string {
		if i := strings.LastIndex(v, "@"); i >= 0 {
			return v[:i]
		}
		return v
	}
	switch {
	case strings.HasPrefix(ref, "hub-wiki:"):
		return "hub-wiki:" + trimRevision(strings.TrimPrefix(ref, "hub-wiki:"))
	case strings.HasPrefix(ref, "hub-dcr:"):
		return "hub-dcr:" + trimRevision(strings.TrimPrefix(ref, "hub-dcr:"))
	case strings.HasPrefix(ref, "hub-memory:"):
		return "hub-memory:" + trimRevision(strings.TrimPrefix(ref, "hub-memory:"))
	case strings.HasPrefix(ref, "git:"):
		return trimRevision(strings.TrimPrefix(ref, "git:"))
	}
	return ref
}

type knowledgeDCRMeta struct {
	ref, adrRef, adrPath string
	targets, supersedes  []string
}

type knowledgeRelationIndex struct {
	affectedBy   map[string][]string
	supersededBy map[string][]string
	recordsByADR map[string]string
	dcrs         map[string]knowledgeDCRMeta
}

func (s *Store) knowledgeRelationIndex(pid string) (*knowledgeRelationIndex, error) {
	idx := &knowledgeRelationIndex{
		affectedBy: map[string][]string{}, supersededBy: map[string][]string{},
		recordsByADR: map[string]string{}, dcrs: map[string]knowledgeDCRMeta{},
	}
	wikiVersions := map[string]int{}
	wr, err := s.DB().Query("SELECT path,version FROM wiki_page WHERE project_id=?", pid)
	if err != nil {
		return nil, err
	}
	for wr.Next() {
		var path string
		var version int
		if err = wr.Scan(&path, &version); err != nil {
			wr.Close()
			return nil, err
		}
		wikiVersions[path] = version
	}
	if err = wr.Err(); err != nil {
		wr.Close()
		return nil, err
	}
	wr.Close()
	dr, err := s.DB().Query("SELECT id,version,target_refs_json,adr_path,supersedes_json FROM decision_change WHERE project_id=? ORDER BY created_at", pid)
	if err != nil {
		return nil, err
	}
	for dr.Next() {
		var id, targetsRaw, supersedesRaw string
		var version int
		var adrPath sql.NullString
		if err = dr.Scan(&id, &version, &targetsRaw, &adrPath, &supersedesRaw); err != nil {
			dr.Close()
			return nil, err
		}
		ref := fmt.Sprintf("hub-dcr:%s@%d", id, version)
		var targets, supersedes []string
		_ = json.Unmarshal([]byte(targetsRaw), &targets)
		_ = json.Unmarshal([]byte(supersedesRaw), &supersedes)
		adr := adrPath.String
		adrRef := ""
		if adr != "" {
			ver := wikiVersions[adr]
			if ver == 0 {
				ver = 1
			}
			adrRef = fmt.Sprintf("hub-wiki:%s@%d", adr, ver)
		}
		idx.dcrs[id] = knowledgeDCRMeta{ref: ref, adrRef: adrRef, adrPath: adr, targets: targets, supersedes: supersedes}
		for _, target := range targets {
			key := knowledgeCanonicalRef(target)
			idx.affectedBy[key] = append(idx.affectedBy[key], ref)
		}
		for _, old := range supersedes {
			if adrRef != "" {
				key := knowledgeCanonicalRef(old)
				idx.supersededBy[key] = append(idx.supersededBy[key], adrRef)
			}
		}
		if adr != "" {
			idx.recordsByADR["hub-wiki:"+adr] = ref
		}
	}
	if err = dr.Err(); err != nil {
		dr.Close()
		return nil, err
	}
	dr.Close()
	return idx, nil
}

func knowledgeRelationsJSON(idx *knowledgeRelationIndex, ref, canonical, kind, body, dcrID string) []any {
	type pair struct{ relation, target string }
	seen := map[pair]bool{}
	out := []any{}
	add := func(relation, target string) {
		if target == "" || target == ref {
			return
		}
		key := pair{relation: relation, target: target}
		if seen[key] {
			return
		}
		seen[key] = true
		out = append(out, map[string]any{"relation": relation, "ref": target})
	}
	if kind == "adr" || kind == "design_doc" || kind == "wiki" {
		for _, old := range knowledgeFMList(body, "supersedes") {
			add("supersedes", old)
		}
		for _, nw := range knowledgeFMList(body, "superseded_by") {
			add("superseded_by", nw)
		}
		for _, dcrRef := range idx.affectedBy[canonical] {
			add("affected_by", dcrRef)
		}
		for _, newRef := range idx.supersededBy[canonical] {
			add("superseded_by", newRef)
		}
		if kind == "adr" {
			if dcrRef, ok := idx.recordsByADR[canonical]; ok {
				add("records", dcrRef)
			}
		}
	}
	if kind == "dcr" {
		if meta, ok := idx.dcrs[dcrID]; ok {
			for _, target := range meta.targets {
				add("records", target)
			}
			for _, old := range meta.supersedes {
				add("supersedes", old)
			}
			if meta.adrRef != "" {
				add("records", meta.adrRef)
			}
		}
	}
	return out
}

func containsPathTraversal(path string) bool {
	for _, part := range strings.Split(path, "/") {
		if part == ".." {
			return true
		}
	}
	return false
}

func knowledgeActor(ctx Ctx, owner bool) (*Principal, string, error) {
	p, err := NeedCallsign(ctx)
	if err != nil {
		return nil, "", err
	}
	if owner && (p.CallsignKind != "human" || !p.HumanApproved || p.Role != "owner") {
		return nil, "", Forbidden("DCR 결정에는 승인된 human project owner가 필요해요")
	}
	return p, p.ProjectID, nil
}

func knowledgeReader(ctx Ctx) (*Principal, string, error) {
	if ctx.Principal != nil && ctx.Principal.Kind == "viewer" && ctx.Principal.ProjectID != "" {
		return ctx.Principal, ctx.Principal.ProjectID, nil
	}
	return knowledgeActor(ctx, false)
}

// checkKnowledgeSource validates a source registration — the tool and the approval request use the same check.
// Paths keep their first-seen order without repeats (Python knowledge.check_source).
func checkKnowledgeSource(q queryExec, pid string, rawID, rawRepo, raw any) (string, string, []string, error) {
	id, _ := rawID.(string)
	if !knowledgeID.MatchString(id) {
		return "", "", nil, InvalidField("source_id", "영문·숫자·._- 1~80자")
	}
	items, ok := raw.([]any)
	if !ok || len(items) == 0 || len(items) > 500 {
		return "", "", nil, InvalidField("allowlist", "허용할 markdown 경로가 하나 이상 필요해요")
	}
	paths := []string{}
	seen := map[string]bool{}
	for _, v := range items {
		path, ok := v.(string)
		if !ok || !knowledgePath.MatchString(path) || containsPathTraversal(path) {
			return "", "", nil, InvalidField("allowlist", "안전한 상대 .md 경로가 필요해요")
		}
		if !seen[path] {
			seen[path] = true
			paths = append(paths, path)
		}
	}
	repo, _ := rawRepo.(string)
	var exists int
	if err := q.QueryRow("SELECT COUNT(*) FROM project_alias WHERE project_id=? AND key=?", pid, repo).Scan(&exists); err != nil {
		return "", "", nil, err
	}
	if exists == 0 {
		return "", "", nil, InvalidField("repo_key", "프로젝트에 등록된 저장소 키가 아니에요")
	}
	var version int
	err := q.QueryRow("SELECT version FROM knowledge_source WHERE project_id=? AND id=?", pid, id).Scan(&version)
	if err == nil {
		return "", "", nil, VersionConflict(version, map[string]any{"source_id": id})
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return "", "", nil, err
	}
	// 저장소 하나에 원본은 하나 (DB 유일 제약) — 부딪치기 전에 이유를 말한다
	var taken string
	err = q.QueryRow("SELECT id FROM knowledge_source WHERE project_id=? AND repo_key=?", pid, repo).Scan(&taken)
	if err == nil {
		return "", "", nil, &HubError{Status: 409, Code: "source_exists_for_repo", Message: "이 저장소에는 이미 지식 원본이 있어요: " + taken, Detail: map[string]any{"source_id": taken}}
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return "", "", nil, err
	}
	return id, repo, paths, nil
}

// KnowledgeSourceRegister registers a project's Git document source — by an approved human owner, or by a callsign
// whose request for the same target an owner approved on the screen (approvalID).
func (s *Store) KnowledgeSourceRegister(ctx Ctx, rawID, rawRepo string, raw any, approvalID string) (map[string]any, error) {
	p, err := NeedCallsign(ctx)
	if err != nil {
		return nil, err
	}
	pid := p.ProjectID
	if approvalID != "" {
		id, repo, paths, cerr := checkKnowledgeSource(s.DB(), pid, rawID, rawRepo, raw)
		if cerr != nil {
			return nil, cerr
		}
		if _, err := s.ApprovalAuthorize(ctx, approvalID, "knowledge_source_register", map[string]any{"source_id": id, "repo_key": repo, "allowlist": paths}); err != nil {
			return nil, err
		}
	} else if p.Kind != "callsign" || p.CallsignKind != "human" || !p.HumanApproved || p.Role != "owner" {
		return nil, Forbidden("지식 원본 등록은 승인된 human 소유자가 하거나, hub_approval_request(action={type: knowledge_source_register, source_id, repo_key, allowlist}) 로 화면 승인을 받은 approval_id 가 필요해요")
	}
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		id, repo, paths, cerr := checkKnowledgeSource(tx, pid, rawID, rawRepo, raw)
		if cerr != nil {
			return nil, cerr
		}
		if approvalID != "" {
			if e := ApprovalConsume(tx, ctx, pid, approvalID); e != nil {
				return nil, e
			}
		}
		blob, _ := json.Marshal(paths)
		if _, e := tx.Exec("INSERT INTO knowledge_source(project_id,id,kind,authority,repo_key,allowlist_json,created_by,created_at) VALUES(?,?,'git','git',?,?,?,?)", pid, id, repo, string(blob), p.Callsign, ctx.Now.Format(time.RFC3339Nano)); e != nil {
			return nil, &HubError{Status: 409, Code: "version_conflict", Message: "knowledge source already exists"}
		}
		projectID := pid
		if e := s.RecordEvent(tx, ctx, &projectID, "knowledge_source", id, "register", nil, map[string]any{"repo_key": repo, "allowlist": paths}, nil); e != nil {
			return nil, e
		}
		return map[string]any{"source_id": id, "repo_key": repo, "allowlist": paths, "authority": "git", "version": 1}, nil
	})
}

func (s *Store) KnowledgeSync(ctx Ctx, sourceID, commit string, raw any) (map[string]any, error) {
	p, pid, err := knowledgeActor(ctx, false)
	if err != nil {
		return nil, err
	}
	if !ShaPattern.MatchString(strings.ToLower(commit)) {
		return nil, InvalidField("commit_sha", "40자리 이하 16진 커밋 SHA가 필요해요")
	}
	items, ok := raw.([]any)
	if !ok || len(items) == 0 || len(items) > 500 {
		return nil, InvalidField("documents", "문서가 1~500개 필요해요")
	}
	var allowedJSON string
	var repo string
	err = s.DB().QueryRow("SELECT allowlist_json,repo_key FROM knowledge_source WHERE project_id=? AND id=? AND enabled=1", pid, sourceID).Scan(&allowedJSON, &repo)
	if err == sql.ErrNoRows {
		return nil, NotFound("knowledge source가 없어요: " + sourceID)
	}
	if err != nil {
		return nil, err
	}
	var list []string
	_ = json.Unmarshal([]byte(allowedJSON), &list)
	allowed := map[string]bool{}
	for _, x := range list {
		allowed[x] = true
	}
	type doc struct{ path, title, body string }
	docs := []doc{}
	for i, v := range items {
		m, ok := v.(map[string]any)
		if !ok {
			return nil, InvalidField(fmt.Sprintf("documents[%d]", i), "객체여야 해요")
		}
		path, _ := m["path"].(string)
		title, _ := m["title"].(string)
		body, _ := m["body"].(string)
		if !allowed[path] {
			return nil, Forbidden("source allowlist에 없는 경로: " + path)
		}
		if pytext.Strip(title) == "" || pytext.Strip(body) == "" || len(body) > 192*1024 {
			return nil, InvalidField("documents", "title/body가 비었거나 본문이 192KB를 넘어요")
		}
		if err = ScanSecrets(body, "body"); err != nil {
			return nil, err
		}
		docs = append(docs, doc{path, pytext.Strip(title), body})
	}
	now := ctx.Now.Format(time.RFC3339Nano)
	results := []map[string]any{}
	tx, err := s.DB().Begin()
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	for _, d := range docs {
		sum := sha256.Sum256([]byte(d.body))
		digest := hex.EncodeToString(sum[:])
		pending, qerr := tx.Query("SELECT id,target_refs_json FROM decision_change WHERE project_id=? AND status='approved_pending_export' AND adr_path=? AND adr_sha256=?", pid, d.path, digest)
		if qerr != nil {
			return nil, qerr
		}
		for pending.Next() {
			var dcrID, targets string
			if qerr = pending.Scan(&dcrID, &targets); qerr != nil {
				pending.Close()
				return nil, qerr
			}
			_, qerr = tx.Exec("UPDATE decision_change SET status='accepted',version=version+1,updated_at=? WHERE project_id=? AND id=?", now, pid, dcrID)
			if qerr != nil {
				pending.Close()
				return nil, qerr
			}
			var refs []string
			_ = json.Unmarshal([]byte(targets), &refs)
			for _, ref := range refs {
				if strings.HasPrefix(ref, "git:") {
					v := strings.TrimPrefix(ref, "git:")
					if i := strings.Index(v, ":"); i >= 0 {
						oldPath := strings.SplitN(v[i+1:], "@", 2)[0]
						if regexp.MustCompile(`(?:^|/)adr-[^/]+\.md$`).MatchString(oldPath) {
							_, _ = tx.Exec("UPDATE knowledge_revision SET status='superseded' WHERE project_id=? AND path=? AND status='active'", pid, oldPath)
						}
					}
				}
			}
			_, qerr = tx.Exec("INSERT INTO decision_event(project_id,dcr_id,at,actor,op,after_json) VALUES(?,?,?,?,?,?)", pid, dcrID, now, p.Callsign, "publish_confirmed", MustJSON(map[string]any{"path": d.path, "content_sha256": digest, "commit_sha": strings.ToLower(commit)}))
			if qerr != nil {
				pending.Close()
				return nil, qerr
			}
		}
		pending.Close()
		var rev int
		var prior string
		e := tx.QueryRow("SELECT revision,content_sha256 FROM knowledge_revision WHERE project_id=? AND source_id=? AND path=? ORDER BY revision DESC LIMIT 1", pid, sourceID, d.path).Scan(&rev, &prior)
		if e != nil && e != sql.ErrNoRows {
			return nil, e
		}
		if e == nil && prior == digest && func() bool {
			var priorSHA string
			_ = tx.QueryRow("SELECT commit_sha FROM knowledge_revision WHERE project_id=? AND source_id=? AND path=? AND revision=?", pid, sourceID, d.path, rev).Scan(&priorSHA)
			return priorSHA == strings.ToLower(commit)
		}() {
			results = append(results, map[string]any{"path": d.path, "revision": rev, "unchanged": true})
			continue
		}
		if e == nil && strings.Contains("/"+d.path, "/decisions/adr-") {
			var approved int
			_ = tx.QueryRow("SELECT COUNT(*) FROM decision_change WHERE project_id=? AND status='approved_pending_export' AND adr_path=? AND adr_sha256=?", pid, d.path, digest).Scan(&approved)
			if approved == 0 {
				return nil, &HubError{Status: 409, Code: "adr_requires_dcr", Message: "기존 ADR은 DCR 승인으로만 새 판을 만들어요: " + d.path}
			}
		}
		if e == nil {
			_, err = tx.Exec("UPDATE knowledge_revision SET status='superseded' WHERE project_id=? AND source_id=? AND path=? AND status='active'", pid, sourceID, d.path)
			if err != nil {
				return nil, err
			}
		}
		rev++
		_, err = tx.Exec("INSERT INTO knowledge_revision(project_id,source_id,path,revision,commit_sha,content_sha256,title,body_md,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)", pid, sourceID, d.path, rev, strings.ToLower(commit), digest, d.title, d.body, p.Callsign, now)
		if err != nil {
			return nil, err
		}
		results = append(results, map[string]any{"path": d.path, "revision": rev, "content_sha256": digest})
	}
	projectID := pid
	if err = s.RecordEvent(tx, ctx, &projectID, "knowledge_source", sourceID, "sync", nil, map[string]any{"commit_sha": strings.ToLower(commit), "documents": results}, nil); err != nil {
		return nil, err
	}
	if err = tx.Commit(); err != nil {
		return nil, err
	}
	return map[string]any{"source_id": sourceID, "repo_key": repo, "commit_sha": strings.ToLower(commit), "documents": results}, nil
}

func knowledgeFilterSet(values []string, field string) (map[string]bool, error) {
	set := map[string]bool{}
	for _, value := range values {
		if strings.TrimSpace(value) == "" {
			return nil, InvalidField(field, "문자열 배열이어야 해요")
		}
		set[value] = true
	}
	return set, nil
}

func (s *Store) KnowledgeSearch(ctx Ctx, query string, limit int, kinds, statuses, sourceIDs []string, taskID *string) (map[string]any, error) {
	_, pid, err := knowledgeReader(ctx)
	if err != nil {
		return nil, err
	}
	if pytext.Strip(query) == "" {
		return nil, InvalidField("query", "검색어가 비었어요")
	}
	kindsSet, err := knowledgeFilterSet(kinds, "kinds")
	if err != nil {
		return nil, err
	}
	statusesSet, err := knowledgeFilterSet(statuses, "statuses")
	if err != nil {
		return nil, err
	}
	sourceIDsSet, err := knowledgeFilterSet(sourceIDs, "source_ids")
	if err != nil {
		return nil, err
	}
	taskIDValue := ""
	if taskID != nil {
		if strings.TrimSpace(*taskID) == "" {
			return nil, InvalidField("task_id", "비어 있지 않은 task ID가 필요해요")
		}
		taskIDValue = strings.TrimSpace(*taskID)
	}
	taskText := ""
	if taskID != nil {
		var title, desc, plan, fields string
		e := s.DB().QueryRow("SELECT title,description,plan_md,fields_json FROM task WHERE project_id=? AND id=?", pid, taskIDValue).Scan(&title, &desc, &plan, &fields)
		if e == sql.ErrNoRows {
			return nil, NotFound("task가 없어요: " + *taskID)
		}
		if e != nil {
			return nil, e
		}
		taskText = title + "\n" + desc + "\n" + plan + "\n" + fields
	}
	if limit < 1 {
		limit = 20
	}
	if limit > 100 {
		limit = 100
	}
	relIndex, err := s.knowledgeRelationIndex(pid)
	if err != nil {
		return nil, err
	}
	words := strings.Fields(strings.ToLower(query))
	hits := []map[string]any{}
	lexicalRefs := map[string]bool{}
	semanticRefs := map[string]bool{}
	semanticCounts := map[string]int{"git": 0, "wiki": 0, "dcr": 0, "memory": 0}
	rows, err := s.DB().Query("SELECT r.source_id,r.path,r.revision,r.commit_sha,r.content_sha256,r.title,r.body_md,r.created_at,s.repo_key,r.status FROM knowledge_revision r JOIN knowledge_source s ON s.project_id=r.project_id AND s.id=r.source_id WHERE r.project_id=? AND r.revision=(SELECT MAX(r2.revision) FROM knowledge_revision r2 WHERE r2.project_id=r.project_id AND r2.source_id=r.source_id AND r2.path=r.path) ORDER BY r.path", pid)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var source, path, sha, digest, title, body, at, repo, revisionStatus string
		var rev int
		if err = rows.Scan(&source, &path, &rev, &sha, &digest, &title, &body, &at, &repo, &revisionStatus); err != nil {
			rows.Close()
			return nil, err
		}
		hay := strings.ToLower(path + "\n" + title + "\n" + body)
		found := true
		for _, w := range words {
			if !strings.Contains(hay, w) {
				found = false
				break
			}
		}
		if found || (semanticCounts["git"] < 50 && func() bool { url, _ := embeddingConfig(); return url != "" }()) {
			runes := []rune(body)
			isADR := knowledgeADRPath.MatchString(path) || strings.Contains(body, "adr_id:")
			kind := "design_doc"
			status := revisionStatus
			if isADR {
				kind = "adr"
				if revisionStatus != "superseded" {
					status = knowledgeBodyStatus(body, revisionStatus)
				}
			}
			ref := "git:" + repo + ":" + path + "@" + sha
			canonical := repo + ":" + path
			hits = append(hits, map[string]any{"ref": ref, "canonical_ref": canonical, "kind": kind, "title": title, "path": path, "status": status, "authority": "git", "revision": rev, "source_sha": sha, "content_sha256": digest, "updated_at": at, "relations": knowledgeRelationsJSON(relIndex, ref, canonical, kind, body, ""), "excerpt": string(runes[:min(len(runes), 240)]), "_source_id": source})
			if found {
				lexicalRefs[ref] = true
			}
			if base, _ := embeddingConfig(); base != "" && semanticCounts["git"] < 50 {
				semanticRefs[ref] = true
				semanticCounts["git"]++
			}
		}
	}
	rows.Close()
	wiki, err := s.DB().Query("SELECT path,body_md,version,updated_at FROM wiki_page WHERE project_id=?", pid)
	if err != nil {
		return nil, err
	}
	for wiki.Next() {
		var path, body, at string
		var ver int
		if err = wiki.Scan(&path, &body, &ver, &at); err != nil {
			wiki.Close()
			return nil, err
		}
		hay := strings.ToLower(path + "\n" + body)
		found := true
		for _, w := range words {
			if !strings.Contains(hay, w) {
				found = false
				break
			}
		}
		if found || (semanticCounts["wiki"] < 50 && func() bool { url, _ := embeddingConfig(); return url != "" }()) {
			runes := []rune(body)
			sum := sha256.Sum256([]byte(body))
			isADR := knowledgeADRPath.MatchString(path) || strings.Contains(body, "adr_id:") || strings.EqualFold(knowledgeFMValue(body, "type"), "decision")
			kind := "wiki"
			if isADR {
				kind = "adr"
			}
			ref := fmt.Sprintf("hub-wiki:%s@%d", path, ver)
			canonical := "hub-wiki:" + path
			hits = append(hits, map[string]any{"ref": ref, "canonical_ref": canonical, "kind": kind, "title": path, "path": path, "status": knowledgeBodyStatus(body, "active"), "authority": "hub", "revision": ver, "source_sha": nil, "content_sha256": hex.EncodeToString(sum[:]), "updated_at": at, "relations": knowledgeRelationsJSON(relIndex, ref, canonical, kind, body, ""), "excerpt": string(runes[:min(len(runes), 240)])})
			if found {
				lexicalRefs[ref] = true
			}
			if base, _ := embeddingConfig(); base != "" && semanticCounts["wiki"] < 50 {
				semanticRefs[ref] = true
				semanticCounts["wiki"]++
			}
		}
	}
	wiki.Close()
	dcrRows, err := s.DB().Query("SELECT id,title,rationale,proposal_md,status,version,updated_at FROM decision_change WHERE project_id=? ORDER BY created_at", pid)
	if err != nil {
		return nil, err
	}
	for dcrRows.Next() {
		var id, title, rationale, proposal, status, updated string
		var version int
		if err = dcrRows.Scan(&id, &title, &rationale, &proposal, &status, &version, &updated); err != nil {
			dcrRows.Close()
			return nil, err
		}
		content := rationale + "\n" + proposal
		hay := strings.ToLower(id + "\n" + title + "\n" + content)
		found := true
		for _, w := range words {
			if !strings.Contains(hay, w) {
				found = false
				break
			}
		}
		if found || (semanticCounts["dcr"] < 50 && func() bool { url, _ := embeddingConfig(); return url != "" }()) {
			sum := sha256.Sum256([]byte(content))
			ref := fmt.Sprintf("hub-dcr:%s@%d", id, version)
			canonical := "hub-dcr:" + id
			hits = append(hits, map[string]any{"ref": ref, "canonical_ref": canonical, "kind": "dcr", "title": title, "path": nil, "status": status, "authority": "hub", "revision": version, "source_sha": nil, "content_sha256": hex.EncodeToString(sum[:]), "updated_at": updated, "relations": knowledgeRelationsJSON(relIndex, ref, canonical, "dcr", content, id), "excerpt": string([]rune(content)[:min(len([]rune(content)), 240)])})
			if found {
				lexicalRefs[ref] = true
			}
			if base, _ := embeddingConfig(); base != "" && semanticCounts["dcr"] < 50 {
				semanticRefs[ref] = true
				semanticCounts["dcr"]++
			}
		}
	}
	if err = dcrRows.Err(); err != nil {
		dcrRows.Close()
		return nil, err
	}
	dcrRows.Close()
	memRows, err := s.DB().Query("SELECT id,body_json,version,updated_at FROM memory_entry WHERE project_id=? ORDER BY id", pid)
	if err != nil {
		return nil, err
	}
	for memRows.Next() {
		var id, body, updated string
		var version int
		if err = memRows.Scan(&id, &body, &version, &updated); err != nil {
			memRows.Close()
			return nil, err
		}
		hay := strings.ToLower(id + "\n" + body)
		found := true
		for _, w := range words {
			if !strings.Contains(hay, w) {
				found = false
				break
			}
		}
		if found || (semanticCounts["memory"] < 50 && func() bool { url, _ := embeddingConfig(); return url != "" }()) {
			sum := sha256.Sum256([]byte(body))
			runes := []rune(body)
			hits = append(hits, map[string]any{"ref": fmt.Sprintf("hub-memory:%s@%d", id, version), "canonical_ref": "hub-memory:" + id, "kind": "memory", "title": id, "path": nil, "status": "active", "authority": "hub", "revision": version, "source_sha": nil, "content_sha256": hex.EncodeToString(sum[:]), "updated_at": updated, "relations": []any{}, "excerpt": string(runes[:min(len(runes), 240)])})
			if found {
				lexicalRefs[fmt.Sprintf("hub-memory:%s@%d", id, version)] = true
			}
			if base, _ := embeddingConfig(); base != "" && semanticCounts["memory"] < 50 {
				semanticRefs[fmt.Sprintf("hub-memory:%s@%d", id, version)] = true
				semanticCounts["memory"]++
			}
		}
	}
	if err = memRows.Err(); err != nil {
		memRows.Close()
		return nil, err
	}
	memRows.Close()
	filtered := hits[:0]
	for _, hit := range hits {
		kind, _ := hit["kind"].(string)
		status, _ := hit["status"].(string)
		source, _ := hit["_source_id"].(string)
		delete(hit, "_source_id")
		if len(kindsSet) > 0 && !kindsSet[kind] {
			continue
		}
		if len(statusesSet) > 0 && !statusesSet[status] {
			continue
		}
		if len(sourceIDsSet) > 0 && (hit["authority"] != "git" || !sourceIDsSet[source]) {
			continue
		}
		if taskID != nil {
			ref, _ := hit["ref"].(string)
			canonical, _ := hit["canonical_ref"].(string)
			if !strings.Contains(taskText, ref) && !strings.Contains(taskText, canonical) {
				continue
			}
		}
		filtered = append(filtered, hit)
	}
	hits = filtered
	searchMode := "keyword"
	if base, _ := embeddingConfig(); base != "" && len(hits) > 0 {
		semanticHits := make([]map[string]any, 0, 200)
		for _, hit := range hits {
			if semanticRefs[hit["ref"].(string)] {
				semanticHits = append(semanticHits, hit)
			}
		}
		docs := make([]embeddingDocument, len(semanticHits))
		for i, hit := range semanticHits {
			docs[i] = embeddingDocument{Key: hit["ref"].(string), Text: fmt.Sprint(hit["title"]) + "\n" + fmt.Sprint(hit["path"]) + "\n" + fmt.Sprint(hit["excerpt"])}
		}
		semantic, ok := semanticScores(query, docs)
		if ok {
			lexicalOrder := map[string]int{}
			semanticOrder := map[string]int{}
			semanticRanked := append([]embeddingDocument(nil), docs...)
			sort.SliceStable(semanticRanked, func(i, j int) bool { return semantic[semanticRanked[i].Key] > semantic[semanticRanked[j].Key] })
			for rank, doc := range semanticRanked {
				semanticOrder[doc.Key] = rank
			}
			for _, hit := range hits {
				ref := hit["ref"].(string)
				if lexicalRefs[ref] {
					lexicalOrder[ref] = len(lexicalOrder)
				}
			}
			sort.SliceStable(hits, func(i, j int) bool {
				score := func(hit map[string]any) float64 {
					ref := hit["ref"].(string)
					v := 0.0
					if rank, exists := lexicalOrder[ref]; exists {
						v += 1.0 / (60 + float64(rank))
					}
					if rank, exists := semanticOrder[ref]; exists {
						v += 1.0 / (60 + float64(rank))
					}
					return v
				}
				return score(hits[i]) > score(hits[j])
			})
			searchMode = "hybrid"
		} else {
			filtered := hits[:0]
			for _, hit := range hits {
				if lexicalRefs[hit["ref"].(string)] {
					filtered = append(filtered, hit)
				}
			}
			hits = filtered
		}
	}
	total := len(hits)
	if len(hits) > limit {
		hits = hits[:limit]
	}
	return map[string]any{"query": query, "search_mode": searchMode, "hits": hits, "total": total}, nil
}

func knowledgeStringSlice(raw any) ([]string, error) {
	switch values := raw.(type) {
	case []string:
		return values, nil
	case []any:
		out := make([]string, 0, len(values))
		for _, value := range values {
			text, ok := value.(string)
			if !ok {
				return nil, InvalidField("target_refs", "문자열 배열이어야 해요")
			}
			out = append(out, text)
		}
		return out, nil
	default:
		return nil, InvalidField("target_refs", "문자열 배열이어야 해요")
	}
}

func (s *Store) knowledgeBaseForRef(ctx Ctx, ref string) (map[string]any, error) {
	current, err := s.KnowledgeGet(ctx, ref)
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"revision": current["revision"], "source_sha": current["source_sha"],
		"content_sha256": current["content_sha256"],
	}, nil
}

func (s *Store) DCRCreate(ctx Ctx, title, rationale, proposal string, rawRefs any, requestID string) (map[string]any, error) {
	p, pid, err := knowledgeActor(ctx, false)
	if err != nil {
		return nil, err
	}
	if pytext.Strip(title) == "" || pytext.Strip(rationale) == "" || pytext.Strip(proposal) == "" {
		return nil, InvalidField("DCR", "title, rationale, proposal이 필요해요")
	}
	if len(title)+len(rationale)+len(proposal) > 150*1024 {
		return nil, InvalidField("DCR", "DCR 본문 합계는 150KB까지")
	}
	for _, v := range []string{title, rationale, proposal} {
		if err = ScanSecrets(v, "DCR"); err != nil {
			return nil, err
		}
	}
	refs := []string{}
	if rawRefs != nil {
		refs, err = knowledgeStringSlice(rawRefs)
		if err != nil {
			return nil, err
		}
	}
	bases := map[string]any{}
	for _, ref := range refs {
		var current map[string]any
		current, err = s.knowledgeBaseForRef(ctx, ref)
		if err != nil {
			return nil, err
		}
		bases[ref] = current
	}
	refsBlob, _ := json.Marshal(refs)
	baseBlob, _ := json.Marshal(bases)
	now := ctx.Now.Format(time.RFC3339Nano)
	return s.Idempotent(ctx, requestID, func(tx *sql.Tx) (map[string]any, error) {
		var n int
		if e := tx.QueryRow("SELECT COALESCE(MAX(CAST(SUBSTR(id,5) AS INTEGER)),0) FROM decision_change WHERE project_id=?", pid).Scan(&n); e != nil {
			return nil, e
		}
		id := fmt.Sprintf("DCR-%04d", n+1)
		if _, e := tx.Exec("INSERT INTO decision_change(project_id,id,title,rationale,proposal_md,target_refs_json,base_revisions_json,status,author,created_at,updated_at) VALUES(?,?,?,?,?,?,?,'open',?,?,?)", pid, id, pytext.Strip(title), pytext.Strip(rationale), proposal, string(refsBlob), string(baseBlob), p.Callsign, now, now); e != nil {
			return nil, e
		}
		if _, e := tx.Exec("INSERT INTO decision_event(project_id,dcr_id,at,actor,op,after_json) VALUES(?,?,?,?,?,?)", pid, id, now, p.Callsign, "create", MustJSON(map[string]any{"status": "open", "title": pytext.Strip(title)})); e != nil {
			return nil, e
		}
		return map[string]any{"id": id, "status": "open", "version": 1, "title": pytext.Strip(title)}, nil
	})
}

func (s *Store) DCRUpdate(ctx Ctx, id string, expected int, rawFields any, requestID string) (map[string]any, error) {
	p, pid, err := knowledgeActor(ctx, false)
	if err != nil {
		return nil, err
	}
	fields, ok := rawFields.(map[string]any)
	if !ok || len(fields) == 0 {
		return nil, InvalidField("fields", "바꿀 칸이 하나 이상 필요해요")
	}
	unknownFields := []string{}
	for key := range fields {
		switch key {
		case "title", "rationale", "proposal", "target_refs":
		default:
			unknownFields = append(unknownFields, key)
		}
	}
	if len(unknownFields) > 0 {
		sort.Strings(unknownFields)
		return nil, InvalidField("fields", "허용 칸은 title · rationale · proposal · target_refs 예요: "+strings.Join(unknownFields, ", "))
	}
	for _, field := range []string{"title", "rationale", "proposal"} {
		if raw, exists := fields[field]; exists {
			value, isString := raw.(string)
			if !isString || pytext.Strip(value) == "" {
				return nil, InvalidField(field, "비어 있지 않은 문자열이 필요해요")
			}
			if err = ScanSecrets(value, field); err != nil {
				return nil, err
			}
		}
	}
	hasTargets := false
	var newRefsBlob, newBasesBlob string
	if raw, exists := fields["target_refs"]; exists {
		refs, sliceErr := knowledgeStringSlice(raw)
		if sliceErr != nil {
			return nil, sliceErr
		}
		bases := map[string]any{}
		for _, ref := range refs {
			var current map[string]any
			current, err = s.knowledgeBaseForRef(ctx, ref)
			if err != nil {
				return nil, err
			}
			bases[ref] = current
		}
		refsBlob, _ := json.Marshal(refs)
		baseBlob, _ := json.Marshal(bases)
		newRefsBlob, newBasesBlob = string(refsBlob), string(baseBlob)
		hasTargets = true
	}
	return s.Idempotent(ctx, requestID, func(tx *sql.Tx) (map[string]any, error) {
		var status, oldTitle, oldRationale, oldProposal, oldTargets, oldBases string
		var version int
		e := tx.QueryRow("SELECT status,version,title,rationale,proposal_md,target_refs_json,base_revisions_json FROM decision_change WHERE project_id=? AND id=?", pid, id).Scan(&status, &version, &oldTitle, &oldRationale, &oldProposal, &oldTargets, &oldBases)
		if e == sql.ErrNoRows {
			return nil, NotFound("DCR이 없어요: " + id)
		}
		if e != nil {
			return nil, e
		}
		if version != expected {
			return nil, VersionConflict(version, map[string]any{"status": status})
		}
		if status != "open" {
			return nil, &HubError{Status: 409, Code: "invalid_dcr_transition", Message: "open 상태만 바꿀 수 있어요"}
		}
		title, rationale, proposal := oldTitle, oldRationale, oldProposal
		if raw, exists := fields["title"]; exists {
			title = pytext.Strip(raw.(string))
		}
		if raw, exists := fields["rationale"]; exists {
			rationale = pytext.Strip(raw.(string))
		}
		if raw, exists := fields["proposal"]; exists {
			proposal = raw.(string)
		}
		if len(title)+len(rationale)+len(proposal) > 150*1024 {
			return nil, InvalidField("DCR", "DCR 본문 합계는 150KB까지")
		}
		targetsBlob, basesBlob := oldTargets, oldBases
		if hasTargets {
			targetsBlob, basesBlob = newRefsBlob, newBasesBlob
		}
		now := ctx.Now.Format(time.RFC3339Nano)
		if _, e = tx.Exec("UPDATE decision_change SET title=?,rationale=?,proposal_md=?,target_refs_json=?,base_revisions_json=?,version=version+1,updated_at=? WHERE project_id=? AND id=?", title, rationale, proposal, targetsBlob, basesBlob, now, pid, id); e != nil {
			return nil, e
		}
		names := make([]string, 0, len(fields))
		for key := range fields {
			names = append(names, key)
		}
		sort.Strings(names)
		if _, e = tx.Exec("INSERT INTO decision_event(project_id,dcr_id,at,actor,op,before_json,after_json) VALUES(?,?,?,?,?,?,?)", pid, id, now, p.Callsign, "update", MustJSON(map[string]any{"status": "open", "version": version, "title": oldTitle}), MustJSON(map[string]any{"status": "open", "version": version + 1, "title": title, "fields": names})); e != nil {
			return nil, e
		}
		return map[string]any{"id": id, "status": "open", "version": version + 1, "title": title}, nil
	})
}

func (s *Store) DCRWithdraw(ctx Ctx, id string, expected int, rationale, requestID string) (map[string]any, error) {
	p, pid, err := knowledgeActor(ctx, false)
	if err != nil {
		return nil, err
	}
	if pytext.Strip(rationale) == "" {
		return nil, InvalidField("rationale", "철회 근거가 필요해요")
	}
	if err = ScanSecrets(rationale, "rationale"); err != nil {
		return nil, err
	}
	return s.Idempotent(ctx, requestID, func(tx *sql.Tx) (map[string]any, error) {
		var status string
		var version int
		e := tx.QueryRow("SELECT status,version FROM decision_change WHERE project_id=? AND id=?", pid, id).Scan(&status, &version)
		if e == sql.ErrNoRows {
			return nil, NotFound("DCR이 없어요: " + id)
		}
		if e != nil {
			return nil, e
		}
		if version != expected {
			return nil, VersionConflict(version, map[string]any{"status": status})
		}
		if status != "open" {
			return nil, &HubError{Status: 409, Code: "invalid_dcr_transition", Message: "open 상태만 철회할 수 있어요"}
		}
		now := ctx.Now.Format(time.RFC3339Nano)
		if _, e = tx.Exec("UPDATE decision_change SET status='withdrawn',reviewer=?,decision_rationale=?,version=version+1,updated_at=? WHERE project_id=? AND id=?", p.Callsign, pytext.Strip(rationale), now, pid, id); e != nil {
			return nil, e
		}
		if _, e = tx.Exec("INSERT INTO decision_event(project_id,dcr_id,at,actor,op,before_json,after_json) VALUES(?,?,?,?,?,?,?)", pid, id, now, p.Callsign, "withdraw", MustJSON(map[string]any{"status": "open", "version": version}), MustJSON(map[string]any{"status": "withdrawn", "rationale": pytext.Strip(rationale)})); e != nil {
			return nil, e
		}
		return map[string]any{"id": id, "status": "withdrawn", "version": version + 1}, nil
	})
}

func (s *Store) DCRDecide(ctx Ctx, id string, expected int, outcome, rationale, requestID string) (map[string]any, error) {
	p, pid, err := knowledgeActor(ctx, true)
	if err != nil {
		return nil, err
	}
	if outcome != "approve" && outcome != "reject" || pytext.Strip(rationale) == "" {
		return nil, InvalidField("decision", "approve/reject와 판단 근거가 필요해요")
	}
	if err = ScanSecrets(rationale, "rationale"); err != nil {
		return nil, err
	}
	return s.Idempotent(ctx, requestID, func(tx *sql.Tx) (map[string]any, error) {
		var status, title, context, proposal, targetRefs, baseRefs string
		var version int
		e := tx.QueryRow("SELECT status,version,title,rationale,proposal_md,target_refs_json,base_revisions_json FROM decision_change WHERE project_id=? AND id=?", pid, id).Scan(&status, &version, &title, &context, &proposal, &targetRefs, &baseRefs)
		if e == sql.ErrNoRows {
			return nil, NotFound("DCR이 없어요: " + id)
		}
		if e != nil {
			return nil, e
		}
		if version != expected {
			return nil, VersionConflict(version, map[string]any{"status": status})
		}
		if status != "open" {
			return nil, &HubError{Status: 409, Code: "invalid_dcr_transition", Message: "open 상태만 결정할 수 있어요"}
		}
		if outcome == "approve" {
			var bases map[string]map[string]any
			if e = json.Unmarshal([]byte(baseRefs), &bases); e != nil {
				return nil, e
			}
			for ref, base := range bases {
				if strings.HasPrefix(ref, "hub-wiki:") {
					v := strings.TrimPrefix(ref, "hub-wiki:")
					i := strings.LastIndex(v, "@")
					if i < 0 {
						return nil, InvalidField("target_refs", "invalid wiki revision")
					}
					var revision int
					qErr := tx.QueryRow("SELECT version FROM wiki_page WHERE project_id=? AND path=?", pid, v[:i]).Scan(&revision)
					if qErr == sql.ErrNoRows || (qErr == nil && base["revision"] != float64(revision) && base["revision"] != revision) {
						return nil, &HubError{Status: 409, Code: "stale_decision_base", Message: "DCR target가 바뀌었어요: " + ref}
					}
					if qErr != nil {
						return nil, qErr
					}
				} else {
					v := strings.TrimPrefix(ref, "git:")
					i := strings.Index(v, ":")
					j := strings.LastIndex(v, "@")
					if i < 1 || j <= i {
						return nil, InvalidField("target_refs", "invalid Git revision")
					}
					var sha, digest string
					qErr := tx.QueryRow("SELECT r.commit_sha,r.content_sha256 FROM knowledge_revision r JOIN knowledge_source s ON s.project_id=r.project_id AND s.id=r.source_id WHERE r.project_id=? AND s.repo_key=? AND r.path=? AND r.status='active' ORDER BY r.revision DESC LIMIT 1", pid, v[:i], v[i+1:j]).Scan(&sha, &digest)
					if qErr == sql.ErrNoRows || (qErr == nil && (base["source_sha"] != sha || base["content_sha256"] != digest)) {
						return nil, &HubError{Status: 409, Code: "stale_decision_base", Message: "DCR target가 바뀌었어요: " + ref}
					}
					if qErr != nil {
						return nil, qErr
					}
				}
			}
		}
		// 승인 = 확정 (소유자 2026-11-26): ADR 은 이 트랜잭션에서 허브 위키 decisions/ 에 쓰이고 DCR 은 곧바로 accepted.
		// Git 저장소에 두는 것은 위키 내보내기의 일이다 — 승인을 Git 커밋에 묶지 않는다 (Python knowledge.dcr_decide 와 같다).
		next := "rejected"
		if outcome == "approve" {
			next = "accepted"
		}
		now := ctx.Now.Format(time.RFC3339Nano)
		adrPath, adrBody, digest, adrIDOut := "", "", "", ""
		supersededRefs := []string{}
		var wikiWritten map[string]any
		if outcome == "approve" {
			rows, queryErr := tx.Query("SELECT path,body_md FROM knowledge_revision WHERE project_id=? UNION ALL SELECT path,body_md FROM wiki_page WHERE project_id=?", pid, pid)
			if queryErr != nil {
				return nil, queryErr
			}
			maxADR := 0
			for rows.Next() {
				var path, body string
				if queryErr = rows.Scan(&path, &body); queryErr != nil {
					rows.Close()
					return nil, queryErr
				}
				for _, m := range adrNumberPattern.FindAllStringSubmatch(path+"\n"+body, -1) {
					var n int
					if _, scanErr := fmt.Sscanf(m[1], "%d", &n); scanErr == nil && n > maxADR {
						maxADR = n
					}
				}
			}
			if queryErr = rows.Err(); queryErr != nil {
				rows.Close()
				return nil, queryErr
			}
			rows.Close()
			adrNum := maxADR + 1
			adrSuffix := fmt.Sprintf("%03d", adrNum)
			adrID := fmt.Sprintf("ADR-%03d", adrNum)
			slug := strings.Trim(adrSlugInvalid.ReplaceAllString(strings.ToLower(title), "-"), "-")
			if len(slug) > 48 {
				slug = slug[:48]
			}
			if slug == "" {
				slug = "decision"
			}
			var refs []string
			_ = json.Unmarshal([]byte(targetRefs), &refs)
			adrRefRe := regexp.MustCompile(`(?:^|/)adr-[^/]+\.md$`)
			supersedes := []string{}
			for _, ref := range refs {
				v := strings.TrimPrefix(strings.TrimPrefix(ref, "git:"), "hub-wiki:")
				if at := strings.LastIndex(v, "@"); at >= 0 {
					v = v[:at]
				}
				if adrRefRe.MatchString(v) {
					supersedes = append(supersedes, ref)
				}
			}
			supersededRefs = supersedes
			supersedesJSON, _ := json.Marshal(supersedes)
			relatedSet := map[string]bool{}
			for _, ref := range refs {
				if v, ok := strings.CutPrefix(ref, "hub-wiki:"); ok {
					if at := strings.LastIndex(v, "@"); at >= 0 {
						v = v[:at]
					}
					relatedSet[strings.TrimSuffix(v, ".md")] = true
				}
			}
			related := []string{}
			for r := range relatedSet {
				related = append(related, r)
			}
			sort.Strings(related)
			relatedJSON, _ := json.Marshal(related)
			day := ctx.Now.Format("2006-01-02")
			adrIDOut = adrID
			adrPath = "decisions/adr-" + adrSuffix + "-" + slug + ".md"
			adrBody = fmt.Sprintf("---\ntype: decision\nstatus: accepted\nadr_id: %s\ndecided_at: %s\nalternatives_considered: []\nrelated_pages: %s\nsupersedes: %s\ndcr: %s\ncreated: %s\nupdated: %s\n---\n\n# %s: %s\n\n## Status\n\n**Accepted** (%s %s 승인 · %s)\n\n## Context\n\n%s\n\n## Decision\n\n%s\n\n## Approval\n\n%s\n",
				adrID, day, string(relatedJSON), string(supersedesJSON), id, day, day, adrID, title, day, p.Callsign, id, context, proposal, pytext.Strip(rationale))
			sum := sha256.Sum256([]byte(adrBody))
			digest = hex.EncodeToString(sum[:])
			if err = ScanSecrets(adrBody, "adr"); err != nil {
				return nil, err
			}
			pages := []wikiWrite{{path: adrPath, body: adrBody, expected: 0}}
			for _, ref := range supersedes {
				if strings.HasPrefix(ref, "hub-wiki:") {
					oldPath := strings.TrimPrefix(ref, "hub-wiki:")
					if at := strings.LastIndex(oldPath, "@"); at >= 0 {
						oldPath = oldPath[:at]
					}
					var oldVer int
					var oldBody string
					qe := tx.QueryRow("SELECT version,body_md FROM wiki_page WHERE project_id=? AND path=?", pid, oldPath).Scan(&oldVer, &oldBody)
					if qe == sql.ErrNoRows {
						continue
					}
					if qe != nil {
						return nil, qe
					}
					pages = append(pages, wikiWrite{path: oldPath, body: markADRSuperseded(oldBody, "hub-wiki:"+adrPath), expected: oldVer})
				}
			}
			written, we := s.wikiWritePages(tx, ctx, pid, p.Callsign, pages, adrIDOut+" — "+id+" 승인")
			if we != nil {
				return nil, we
			}
			wikiWritten = written
			for _, ref := range supersededRefs {
				if strings.HasPrefix(ref, "git:") {
					v := strings.TrimPrefix(ref, "git:")
					if i := strings.Index(v, ":"); i >= 0 {
						oldPath := strings.SplitN(v[i+1:], "@", 2)[0]
						if adrRefRe.MatchString(oldPath) {
							if _, we = tx.Exec("UPDATE knowledge_revision SET status='superseded' WHERE project_id=? AND path=? AND status='active'", pid, oldPath); we != nil {
								return nil, we
							}
						}
					}
				}
			}
			execResult, ue := tx.Exec("UPDATE decision_change SET status=?,reviewer=?,decision_rationale=?,adr_path=?,adr_sha256=?,supersedes_json=?,version=version+1,updated_at=? WHERE project_id=? AND id=? AND version=? AND status='open'", next, p.Callsign, pytext.Strip(rationale), adrPath, digest, string(supersedesJSON), now, pid, id, expected)
			if ue != nil {
				return nil, ue
			}
			if n, _ := execResult.RowsAffected(); n != 1 {
				return nil, &HubError{Status: 409, Code: "version_conflict", Message: "DCR이 다른 요청에서 갱신됐어요"}
			}
		} else {
			execResult, ue := tx.Exec("UPDATE decision_change SET status=?,reviewer=?,decision_rationale=?,version=version+1,updated_at=? WHERE project_id=? AND id=? AND version=? AND status='open'", next, p.Callsign, pytext.Strip(rationale), now, pid, id, expected)
			if ue != nil {
				return nil, ue
			}
			if n, _ := execResult.RowsAffected(); n != 1 {
				return nil, &HubError{Status: 409, Code: "version_conflict", Message: "DCR이 다른 요청에서 갱신됐어요"}
			}
		}
		after := map[string]any{"status": next, "rationale": pytext.Strip(rationale)}
		if outcome == "approve" {
			after["supersedes"] = supersededRefs
		}
		if _, e = tx.Exec("INSERT INTO decision_event(project_id,dcr_id,at,actor,op,before_json,after_json) VALUES(?,?,?,?,?,?,?)", pid, id, now, p.Callsign, outcome, MustJSON(map[string]any{"status": "open", "version": version}), MustJSON(after)); e != nil {
			return nil, e
		}
		out := map[string]any{"id": id, "status": next, "version": version + 1}
		if adrBody != "" && wikiWritten != nil {
			pages, _ := wikiWritten["pages"].([]map[string]any)
			wikiVersion := 0
			if len(pages) > 0 {
				switch v := pages[0]["version"].(type) {
				case int:
					wikiVersion = v
				case int64:
					wikiVersion = int(v)
				}
			}
			out["adr_id"] = adrIDOut
			out["adr_path"] = adrPath
			out["content"] = adrBody
			out["content_sha256"] = digest
			out["wiki"] = map[string]any{"path": adrPath, "version": wikiVersion, "ingest_id": wikiWritten["ingest_id"]}
		}
		return out, nil
	})
}
