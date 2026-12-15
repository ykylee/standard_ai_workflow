package store

import (
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"errors"
	"strings"
	"time"

	"github.com/ykylee/standard_ai_workflow/hub-go/internal/db"
)

const environmentCredentialRotationGrace = 10 * time.Minute

func environmentID(prefix string) (string, error) {
	var raw [12]byte
	if _, err := rand.Read(raw[:]); err != nil {
		return "", err
	}
	return prefix + hex.EncodeToString(raw[:]), nil
}

// EnsureHubID returns a stable, public identifier for this database installation.
func (s *Store) EnsureHubID() (string, error) {
	var id string
	err := s.pool.QueryRow("SELECT value FROM meta WHERE key='hub_id'").Scan(&id)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return "", err
	}
	if id != "" {
		return id, nil
	}
	created, err := environmentID("HUB-")
	if err != nil {
		return "", err
	}
	if _, err := s.pool.Exec("INSERT INTO meta(key,value) VALUES('hub_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE meta.value=''", created); err != nil {
		return "", err
	}
	if err := s.pool.QueryRow("SELECT value FROM meta WHERE key='hub_id'").Scan(&id); err != nil {
		return "", err
	}
	return id, nil
}

// RegisterEnvironment creates an unbound environment. The token is returned once and only its hash is persisted.
func (s *Store) RegisterEnvironment(name, hostLabel, clientLabel string, now time.Time) (map[string]any, error) {
	name = strings.TrimSpace(name)
	if name == "" || len([]rune(name)) > 100 {
		return nil, InvalidField("name", "1~100자")
	}
	if len([]rune(hostLabel)) > 100 || len([]rune(clientLabel)) > 100 {
		return nil, InvalidField("label", "각각 100자 이하")
	}
	envID, err := environmentID("ENV-")
	if err != nil {
		return nil, err
	}
	credID, err := environmentID("ECR-")
	if err != nil {
		return nil, err
	}
	token, err := NewToken()
	if err != nil {
		return nil, err
	}
	_, err = s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		if _, err := tx.Exec("INSERT INTO hub_environment(id,name,host_label,client_label,created_at,approval_status) VALUES(?,?,?,?,?,'pending')",
			envID, name, hostLabel, clientLabel, db.FormatISO(now)); err != nil {
			return nil, err
		}
		if _, err := tx.Exec("INSERT INTO hub_environment_credential(id,environment_id,token_hash,created_at) VALUES(?,?,?,?)",
			credID, envID, HashToken(token), db.FormatISO(now)); err != nil {
			return nil, err
		}
		ctx := Ctx{Now: now, Via: "environment_register", Principal: &Principal{Kind: "environment", EnvironmentID: envID}}
		if err := s.RecordEvent(tx, ctx, nil, "environment", envID, "register", nil,
			map[string]any{"name": name, "host_label": hostLabel, "client_label": clientLabel}, nil); err != nil {
			return nil, err
		}
		return map[string]any{"environment_id": envID}, nil
	})
	if err != nil {
		return nil, err
	}
	hubID, err := s.EnsureHubID()
	if err != nil {
		return nil, err
	}
	return map[string]any{"hub_id": hubID, "environment_id": envID, "approval_status": "pending", "token": token}, nil
}

// EnvironmentAdminList returns registered environments without credentials or grant secrets.
func (s *Store) EnvironmentAdminList(ctx Ctx) (map[string]any, error) {
	if ctx.Principal == nil || ctx.Principal.Kind != "admin" {
		return nil, Forbidden("허브 관리자만 개발 환경을 관리할 수 있어요")
	}
	rows, err := s.pool.Query(`SELECT e.id,e.name,e.host_label,e.client_label,e.created_at,
		COALESCE(e.last_seen_at,''),COALESCE(e.revoked_at,''),e.approval_status,
		COALESCE(e.reviewed_at,''),COALESCE(e.reviewed_by,''),e.version,
		(SELECT COUNT(*) FROM hub_environment_credential c WHERE c.environment_id=e.id AND c.revoked_at IS NULL AND (c.expires_at IS NULL OR c.expires_at>?)),
		(SELECT COUNT(*) FROM hub_environment_grant g WHERE g.environment_id=e.id AND g.revoked_at IS NULL)
		FROM hub_environment e ORDER BY CASE e.approval_status WHEN 'pending' THEN 0 ELSE 1 END,e.created_at DESC,e.id`, db.FormatISO(ctx.Now))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	environments := []map[string]any{}
	for rows.Next() {
		var id, name, host, client, created, lastSeen, revoked, status, reviewedAt, reviewedBy string
		var version, credentials, grants int
		if err := rows.Scan(&id, &name, &host, &client, &created, &lastSeen, &revoked, &status, &reviewedAt, &reviewedBy, &version, &credentials, &grants); err != nil {
			return nil, err
		}
		environments = append(environments, map[string]any{
			"environment_id": id, "name": name, "host_label": host, "client_label": client,
			"created_at": created, "last_seen_at": emptyStringNil(lastSeen), "revoked_at": emptyStringNil(revoked),
			"approval_status": status, "reviewed_at": emptyStringNil(reviewedAt), "reviewed_by": emptyStringNil(reviewedBy),
			"active_credentials": credentials, "active_grants": grants, "version": version,
		})
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return map[string]any{"environments": environments}, nil
}

// UpdateEnvironmentAdminMetadata edits the descriptive fields without exposing credentials.
func (s *Store) UpdateEnvironmentAdminMetadata(ctx Ctx, environmentID, name, hostLabel, clientLabel string, expectedVersion int) (map[string]any, error) {
	if ctx.Principal == nil || ctx.Principal.Kind != "admin" {
		return nil, Forbidden("허브 관리자만 개발 환경을 수정할 수 있어요")
	}
	name, hostLabel, clientLabel = strings.TrimSpace(name), strings.TrimSpace(hostLabel), strings.TrimSpace(clientLabel)
	if name == "" || len([]rune(name)) > 100 {
		return nil, InvalidField("name", "1~100자")
	}
	if len([]rune(hostLabel)) > 100 || len([]rune(clientLabel)) > 100 {
		return nil, InvalidField("label", "각각 100자 이하")
	}
	result, err := s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var oldName, oldHost, oldClient string
		var version int
		if err := tx.QueryRow("SELECT name,host_label,client_label,version FROM hub_environment WHERE id=?", environmentID).Scan(&oldName, &oldHost, &oldClient, &version); errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("개발 환경이 없어요: " + environmentID)
		} else if err != nil {
			return nil, err
		}
		if version != expectedVersion {
			return nil, &HubError{Status: 409, Code: "environment_version_conflict", Message: "개발 환경 정보가 바뀌었어요 — 최신 목록을 확인해 주세요"}
		}
		res, err := tx.Exec("UPDATE hub_environment SET name=?,host_label=?,client_label=?,version=version+1 WHERE id=? AND version=?",
			name, hostLabel, clientLabel, environmentID, expectedVersion)
		if err != nil {
			return nil, err
		}
		if n, err := res.RowsAffected(); err != nil {
			return nil, err
		} else if n != 1 {
			return nil, &HubError{Status: 409, Code: "environment_version_conflict", Message: "개발 환경 정보가 바뀌었어요 — 최신 목록을 확인해 주세요"}
		}
		before := map[string]any{"name": oldName, "host_label": oldHost, "client_label": oldClient}
		after := map[string]any{"name": name, "host_label": hostLabel, "client_label": clientLabel}
		actorName := ctx.Principal.Name
		if actorName == "" {
			actorName = "hub-admin"
		}
		actor := "admin:" + actorName
		if err := s.RecordEvent(tx, ctx, nil, "environment", environmentID, "update", before, after, &actor); err != nil {
			return nil, err
		}
		return map[string]any{"environment_id": environmentID, "name": name, "host_label": hostLabel,
			"client_label": clientLabel, "version": expectedVersion + 1}, nil
	})
	return result, err
}

// DeleteEnvironmentAdmin archives the environment and revokes all credentials and project grants.
func (s *Store) DeleteEnvironmentAdmin(ctx Ctx, environmentID string, expectedVersion int) (map[string]any, error) {
	if ctx.Principal == nil || ctx.Principal.Kind != "admin" {
		return nil, Forbidden("허브 관리자만 개발 환경을 삭제할 수 있어요")
	}
	result, err := s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var version int
		var revoked sql.NullString
		if err := tx.QueryRow("SELECT version,revoked_at FROM hub_environment WHERE id=?", environmentID).Scan(&version, &revoked); errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("개발 환경이 없어요: " + environmentID)
		} else if err != nil {
			return nil, err
		}
		if version != expectedVersion {
			return nil, &HubError{Status: 409, Code: "environment_version_conflict", Message: "개발 환경 정보가 바뀌었어요 — 최신 목록을 확인해 주세요"}
		}
		if revoked.Valid {
			return nil, &HubError{Status: 409, Code: "environment_already_deleted", Message: "이미 삭제된 개발 환경이에요"}
		}
		at := db.FormatISO(ctx.Now)
		if _, err := tx.Exec("UPDATE hub_environment SET revoked_at=?,version=version+1 WHERE id=? AND version=?", at, environmentID, expectedVersion); err != nil {
			return nil, err
		}
		if _, err := tx.Exec("UPDATE hub_environment_credential SET revoked_at=? WHERE environment_id=? AND revoked_at IS NULL", at, environmentID); err != nil {
			return nil, err
		}
		if _, err := tx.Exec("UPDATE hub_environment_grant SET revoked_at=?,version=version+1 WHERE environment_id=? AND revoked_at IS NULL", at, environmentID); err != nil {
			return nil, err
		}
		actorName := ctx.Principal.Name
		if actorName == "" {
			actorName = "hub-admin"
		}
		actor := "admin:" + actorName
		if err := s.RecordEvent(tx, ctx, nil, "environment", environmentID, "delete", map[string]any{"version": version},
			map[string]any{"version": expectedVersion + 1, "revoked_at": at}, &actor); err != nil {
			return nil, err
		}
		return map[string]any{"environment_id": environmentID, "deleted": true, "revoked_at": at, "version": expectedVersion + 1}, nil
	})
	return result, err
}

func emptyStringNil(value string) any {
	if value == "" {
		return nil
	}
	return value
}

// DecideEnvironmentApproval approves or rejects a pending environment registration.
func (s *Store) DecideEnvironmentApproval(ctx Ctx, environmentID, decision string) (map[string]any, error) {
	if ctx.Principal == nil || ctx.Principal.Kind != "admin" {
		return nil, Forbidden("허브 관리자만 개발 환경을 승인할 수 있어요")
	}
	if decision != "approve" {
		return nil, InvalidField("decision", "approve")
	}
	status := "approved"
	actor := ctx.Principal.Name
	if actor == "" {
		actor = "hub-admin"
	}
	eventActor := "admin:" + actor
	result, err := s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var current string
		if err := tx.QueryRow("SELECT approval_status FROM hub_environment WHERE id=?", environmentID).Scan(&current); errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("개발 환경이 없어요: " + environmentID)
		} else if err != nil {
			return nil, err
		}
		if current != "pending" {
			return nil, &HubError{Status: 409, Code: "environment_already_reviewed", Message: "이미 검토한 개발 환경이에요 — 최신 목록을 확인해 주세요"}
		}
		at := db.FormatISO(ctx.Now)
		if _, err := tx.Exec("UPDATE hub_environment SET approval_status=?,reviewed_at=?,reviewed_by=?,version=version+1 WHERE id=? AND approval_status='pending'",
			status, at, actor, environmentID); err != nil {
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, nil, "environment", environmentID, decision, map[string]any{"approval_status": current}, map[string]any{"approval_status": status}, &eventActor); err != nil {
			return nil, err
		}
		return map[string]any{"environment_id": environmentID, "approval_status": status, "reviewed_at": at, "reviewed_by": actor}, nil
	})
	return result, err
}

// CreateEnvironmentPairing issues a short-lived, single-use code for one callsign.
func (s *Store) CreateEnvironmentPairing(ctx Ctx, callsign string, ttlSeconds int) (map[string]any, error) {
	p := ctx.Principal
	if p == nil || p.Kind != "callsign" || p.Role != "owner" || p.CallsignKind != "human" || !p.HumanApproved {
		return nil, Forbidden("환경 연결 코드는 승인된 human owner만 만들 수 있어요")
	}
	if ttlSeconds == 0 {
		ttlSeconds = 900
	}
	if ttlSeconds < 60 || ttlSeconds > 3600 {
		return nil, InvalidField("ttl_s", "60~3600초")
	}
	var owner string
	var revoked string
	err := s.pool.QueryRow("SELECT p.owner_callsign,COALESCE(c.revoked_at,'') FROM project p JOIN callsign c ON c.project_id=p.id WHERE p.id=? AND c.id=?",
		p.ProjectID, callsign).Scan(&owner, &revoked)
	if errors.Is(err, sql.ErrNoRows) || revoked != "" {
		return nil, NotFound("활성 콜사인이 없어요: " + callsign)
	}
	if err != nil {
		return nil, err
	}
	if owner != p.Callsign {
		return nil, Forbidden("프로젝트 owner 콜사인만 환경 연결 코드를 발급할 수 있어요")
	}
	pairID, err := environmentID("EP-")
	if err != nil {
		return nil, err
	}
	random, err := NewToken()
	if err != nil {
		return nil, err
	}
	code := "wfp_" + strings.TrimPrefix(random, TokenPrefix)
	expires := ctx.Now.Add(time.Duration(ttlSeconds) * time.Second)
	_, err = s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var recent int
		if err := tx.QueryRow("SELECT COUNT(*) FROM hub_environment_pairing WHERE project_id=? AND issued_by=? AND created_at>?",
			p.ProjectID, p.Callsign, db.FormatISO(ctx.Now.Add(-time.Hour))).Scan(&recent); err != nil {
			return nil, err
		}
		if recent >= 10 {
			return nil, &HubError{Status: 429, Code: "pairing_rate_limited", Message: "연결 코드 발급 한도에 도달했어요"}
		}
		if _, err := tx.Exec("INSERT INTO hub_environment_pairing(id,code_hash,project_id,callsign,issued_by,created_at,expires_at) VALUES(?,?,?,?,?,?,?)",
			pairID, HashToken(code), p.ProjectID, callsign, p.Callsign, db.FormatISO(ctx.Now), db.FormatISO(expires)); err != nil {
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, &p.ProjectID, "environment_pairing", pairID, "create", nil,
			map[string]any{"callsign": callsign, "expires_at": db.FormatISO(expires)}, nil); err != nil {
			return nil, err
		}
		return map[string]any{"pairing_id": pairID}, nil
	})
	if err != nil {
		return nil, err
	}
	return map[string]any{"pairing_id": pairID, "project_id": p.ProjectID, "callsign": callsign,
		"expires_at": db.FormatISO(expires), "code": code}, nil
}

// PairEnvironment atomically consumes a pairing code and creates the environment grant.
func (s *Store) PairEnvironment(ctx Ctx, code string) (map[string]any, error) {
	p := ctx.Principal
	if p == nil || p.Kind != "environment" || p.EnvironmentID == "" {
		return nil, Forbidden("환경 토큰으로 연결해야 해요")
	}
	if !strings.HasPrefix(code, "wfp_") || len(code) > 128 {
		return nil, InvalidField("code", "pairing code 형식이 아니에요")
	}
	grantID, err := environmentID("EGR-")
	if err != nil {
		return nil, err
	}
	var projectID, callsign, issuer, pairingID, expires string
	_, err = s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		err := tx.QueryRow("SELECT id,project_id,callsign,issued_by,expires_at FROM hub_environment_pairing WHERE code_hash=? AND revoked_at IS NULL AND consumed_at IS NULL",
			HashToken(code)).Scan(&pairingID, &projectID, &callsign, &issuer, &expires)
		if errors.Is(err, sql.ErrNoRows) {
			return nil, &HubError{Status: 403, Code: "invalid_pairing_code", Message: "연결 코드가 유효하지 않거나 이미 사용됐어요"}
		}
		if err != nil {
			return nil, err
		}
		if expires <= db.FormatISO(ctx.Now) {
			return nil, &HubError{Status: 403, Code: "pairing_expired", Message: "연결 코드가 만료됐어요"}
		}
		// A pairing is authority granted by the owner at issue time. Revalidate both
		// the target callsign and the issuing owner when it is redeemed.
		var targetRevoked, issuerRevoked sql.NullString
		var targetApproved, issuerApproved int
		var owner string
		if err := tx.QueryRow(`SELECT target.revoked_at,target.human_approved,issuer.revoked_at,
			issuer.human_approved,project.owner_callsign
			FROM project
			JOIN callsign target ON target.project_id=project.id AND target.id=?
			JOIN callsign issuer ON issuer.project_id=project.id AND issuer.id=?
			WHERE project.id=?`, callsign, issuer, projectID).Scan(
			&targetRevoked, &targetApproved, &issuerRevoked, &issuerApproved, &owner); err != nil {
			if errors.Is(err, sql.ErrNoRows) {
				return nil, &HubError{Status: 403, Code: "pairing_issuer_invalid", Message: "발급자 또는 대상 콜사인의 권한이 바뀌어 연결할 수 없어요"}
			}
			return nil, err
		}
		if targetRevoked.Valid || issuerRevoked.Valid || issuerApproved != 1 || owner != issuer {
			return nil, &HubError{Status: 403, Code: "pairing_issuer_invalid", Message: "발급자 또는 대상 콜사인의 권한이 바뀌어 연결할 수 없어요"}
		}
		var activeGrant int
		if err := tx.QueryRow(`SELECT 1 FROM hub_environment_grant WHERE environment_id=? AND project_id=? AND callsign=? AND revoked_at IS NULL`,
			p.EnvironmentID, projectID, callsign).Scan(&activeGrant); err == nil {
			return nil, &HubError{Status: 409, Code: "environment_grant_exists", Message: "이미 연결된 프로젝트 콜사인이에요"}
		} else if !errors.Is(err, sql.ErrNoRows) {
			return nil, err
		}
		res, err := tx.Exec("UPDATE hub_environment_pairing SET consumed_by_environment=?,consumed_at=? WHERE id=? AND consumed_at IS NULL AND revoked_at IS NULL",
			p.EnvironmentID, db.FormatISO(ctx.Now), pairingID)
		if err != nil {
			return nil, err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return nil, err
		}
		if n != 1 {
			return nil, &HubError{Status: 409, Code: "pairing_consumed", Message: "연결 코드가 이미 사용됐어요"}
		}
		if _, err := tx.Exec("INSERT INTO hub_environment_grant(id,environment_id,project_id,callsign,created_by,created_at) VALUES(?,?,?,?,?,?)",
			grantID, p.EnvironmentID, projectID, callsign, issuer, db.FormatISO(ctx.Now)); err != nil {
			return nil, err
		}
		pid := projectID
		if err := s.RecordEvent(tx, ctx, &pid, "environment_grant", grantID, "create", nil,
			map[string]any{"environment_id": p.EnvironmentID, "callsign": callsign}, nil); err != nil {
			return nil, err
		}
		return map[string]any{"grant_id": grantID}, nil
	})
	if err != nil {
		return nil, err
	}
	return map[string]any{"grant_id": grantID, "environment_id": p.EnvironmentID,
		"project_id": projectID, "callsign": callsign}, nil
}

func (s *Store) EnvironmentGrantList(ctx Ctx) (map[string]any, error) {
	p := ctx.Principal
	if p == nil {
		return nil, Forbidden("환경 토큰 또는 승인된 프로젝트 owner가 필요해요")
	}
	query := "SELECT id,environment_id,project_id,callsign,created_by,created_at,version FROM hub_environment_grant WHERE environment_id=? AND revoked_at IS NULL ORDER BY created_at,id"
	arg := any(p.EnvironmentID)
	ownerView := p.Kind == "callsign" && p.Role == "owner" && p.CallsignKind == "human" && p.HumanApproved
	if ownerView {
		query = "SELECT id,environment_id,project_id,callsign,created_by,created_at,version FROM hub_environment_grant WHERE project_id=? AND revoked_at IS NULL ORDER BY created_at,id"
		arg = p.ProjectID
	} else if p.EnvironmentID == "" {
		return nil, Forbidden("환경 token 또는 승인된 프로젝트 owner가 필요해요")
	}
	rows, err := s.pool.Query(query, arg)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	grants := []map[string]any{}
	for rows.Next() {
		var id, environmentID, projectID, callsign, createdBy, createdAt string
		var version int
		if err := rows.Scan(&id, &environmentID, &projectID, &callsign, &createdBy, &createdAt, &version); err != nil {
			return nil, err
		}
		grants = append(grants, map[string]any{"grant_id": id, "environment_id": environmentID, "project_id": projectID, "callsign": callsign,
			"created_by": createdBy, "created_at": createdAt, "version": version})
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if ownerView {
		return map[string]any{"project_id": p.ProjectID, "grants": grants}, nil
	}
	return map[string]any{"environment_id": p.EnvironmentID, "grants": grants}, nil
}

func (s *Store) RevokeEnvironmentGrant(ctx Ctx, grantID string, expectedVersion int) (map[string]any, error) {
	p := ctx.Principal
	if p == nil {
		return nil, Forbidden("환경 토큰 또는 승인된 프로젝트 owner가 필요해요")
	}
	var current int
	var projectID, callsign, environmentID string
	var revoked sql.NullString
	result, err := s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		err := tx.QueryRow("SELECT project_id,callsign,environment_id,version,revoked_at FROM hub_environment_grant WHERE id=?", grantID).Scan(&projectID, &callsign, &environmentID, &current, &revoked)
		if errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("환경 연결이 없어요: " + grantID)
		}
		if err != nil {
			return nil, err
		}
		ownsGrant := p.EnvironmentID != "" && environmentID == p.EnvironmentID
		isProjectOwner := p.Kind == "callsign" && p.Role == "owner" && p.CallsignKind == "human" && p.HumanApproved && p.ProjectID == projectID
		if !ownsGrant && !isProjectOwner {
			return nil, Forbidden("해당 환경 연결의 환경 token 또는 프로젝트 owner만 폐기할 수 있어요")
		}
		if current != expectedVersion {
			return nil, VersionConflict(current, map[string]any{"grant_id": grantID, "version": current})
		}
		if revoked.Valid {
			return map[string]any{"grant_id": grantID, "revoked": true, "version": current}, nil
		}
		if _, err := tx.Exec("UPDATE hub_environment_grant SET revoked_at=?,version=version+1 WHERE id=?", db.FormatISO(ctx.Now), grantID); err != nil {
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, &projectID, "environment_grant", grantID, "revoke", map[string]any{"version": current}, map[string]any{"version": current + 1}, nil); err != nil {
			return nil, err
		}
		return map[string]any{"grant_id": grantID, "revoked": true, "version": current + 1}, nil
	})
	return result, err
}

func (s *Store) RotateEnvironmentCredential(ctx Ctx) (map[string]any, error) {
	p := ctx.Principal
	if p == nil || p.EnvironmentID == "" {
		return nil, Forbidden("환경 토큰이 필요해요")
	}
	token, err := NewToken()
	if err != nil {
		return nil, err
	}
	credID, err := environmentID("ECR-")
	if err != nil {
		return nil, err
	}
	_, err = s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var revoked sql.NullString
		if err := tx.QueryRow("SELECT revoked_at FROM hub_environment WHERE id=?", p.EnvironmentID).Scan(&revoked); err != nil {
			return nil, err
		}
		if revoked.Valid {
			return nil, &HubError{Status: 401, Code: "invalid_environment_credential", Message: "환경이 폐기됐어요"}
		}
		if _, err := tx.Exec("UPDATE hub_environment_credential SET expires_at=COALESCE(expires_at,?) WHERE environment_id=? AND revoked_at IS NULL",
			db.FormatISO(ctx.Now.Add(environmentCredentialRotationGrace)), p.EnvironmentID); err != nil {
			return nil, err
		}
		if _, err := tx.Exec("INSERT INTO hub_environment_credential(id,environment_id,token_hash,created_at) VALUES(?,?,?,?)", credID, p.EnvironmentID, HashToken(token), db.FormatISO(ctx.Now)); err != nil {
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, nil, "environment_credential", credID, "rotate", nil, map[string]any{"environment_id": p.EnvironmentID}, nil); err != nil {
			return nil, err
		}
		return map[string]any{"credential_id": credID}, nil
	})
	if err != nil {
		return nil, err
	}
	return map[string]any{"environment_id": p.EnvironmentID, "credential_id": credID, "token": token}, nil
}

func (s *Store) RevokeEnvironment(ctx Ctx) (map[string]any, error) {
	p := ctx.Principal
	if p == nil || p.EnvironmentID == "" {
		return nil, Forbidden("환경 토큰이 필요해요")
	}
	result, err := s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var version int
		var revoked sql.NullString
		if err := tx.QueryRow("SELECT version,revoked_at FROM hub_environment WHERE id=?", p.EnvironmentID).Scan(&version, &revoked); errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("환경이 없어요: " + p.EnvironmentID)
		} else if err != nil {
			return nil, err
		}
		if !revoked.Valid {
			at := db.FormatISO(ctx.Now)
			if _, err := tx.Exec("UPDATE hub_environment SET revoked_at=?,version=version+1 WHERE id=?", at, p.EnvironmentID); err != nil {
				return nil, err
			}
			if _, err := tx.Exec("UPDATE hub_environment_credential SET revoked_at=? WHERE environment_id=? AND revoked_at IS NULL", at, p.EnvironmentID); err != nil {
				return nil, err
			}
			if _, err := tx.Exec("UPDATE hub_environment_grant SET revoked_at=?,version=version+1 WHERE environment_id=? AND revoked_at IS NULL", at, p.EnvironmentID); err != nil {
				return nil, err
			}
			if err := s.RecordEvent(tx, ctx, nil, "environment", p.EnvironmentID, "revoke", map[string]any{"version": version}, map[string]any{"version": version + 1}, nil); err != nil {
				return nil, err
			}
		}
		return map[string]any{"environment_id": p.EnvironmentID, "revoked": true}, nil
	})
	return result, err
}
