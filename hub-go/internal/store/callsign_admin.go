package store

import (
	"database/sql"
	"errors"
	"fmt"
)

func adminActor(p *Principal) string {
	if p != nil && p.AuthMode == "account" && p.AccountName != "" {
		return "admin:" + p.AccountName
	}
	if p != nil && p.Name != "" {
		return "admin:" + p.Name
	}
	return "admin:hub"
}

// AdminApproveCallsign lets a system administrator approve a human callsign across projects.
// Project-owner approval remains on ApproveCallsign and keeps its existing scope.
func (s *Store) AdminApproveCallsign(ctx Ctx, projectID, callsign string) (map[string]any, error) {
	if ctx.Principal == nil || ctx.Principal.Kind != "admin" {
		return nil, Forbidden("시스템 관리자만 프로젝트 콜사인을 승인할 수 있어요")
	}
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var kind string
		var approved int
		err := tx.QueryRow("SELECT kind,human_approved FROM callsign WHERE project_id=? AND id=? AND revoked_at IS NULL",
			projectID, callsign).Scan(&kind, &approved)
		if errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("콜사인이 없어요: " + projectID + "/" + callsign)
		}
		if err != nil {
			return nil, err
		}
		if kind != "human" {
			return nil, InvalidField("callsign", "agent 콜사인은 승인 대상이 아니에요")
		}
		if approved != 0 {
			return map[string]any{"project_id": projectID, "callsign": callsign, "human_approved": true, "changed": false}, nil
		}
		if _, err := tx.Exec("UPDATE callsign SET human_approved=1,version=version+1 WHERE project_id=? AND id=?",
			projectID, callsign); err != nil {
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, &projectID, "callsign", callsign, "approve",
			map[string]any{"human_approved": false}, map[string]any{"human_approved": true}, ptr(adminActor(ctx.Principal))); err != nil {
			return nil, err
		}
		return map[string]any{"project_id": projectID, "callsign": callsign, "human_approved": true, "changed": true}, nil
	})
}

// TransferProjectOwner atomically moves project owner authority to an active, approved human callsign.
func (s *Store) TransferProjectOwner(ctx Ctx, projectID, callsign string, expectedVersion int) (map[string]any, error) {
	if ctx.Principal == nil || ctx.Principal.Kind != "admin" {
		return nil, Forbidden("시스템 관리자만 프로젝트 소유자를 지정할 수 있어요")
	}
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		var current string
		var version int
		err := tx.QueryRow("SELECT owner_callsign,version FROM project WHERE id=?", projectID).Scan(&current, &version)
		if errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("프로젝트가 없어요: " + projectID)
		}
		if err != nil {
			return nil, err
		}
		if version != expectedVersion {
			return nil, &HubError{Status: 409, Code: "version_conflict", Message: fmt.Sprintf("version 이 달라요 — 지금 %d", version), Detail: map[string]any{"current_version": version}}
		}
		var currentRole string
		err = tx.QueryRow("SELECT role FROM callsign WHERE project_id=? AND id=? AND revoked_at IS NULL",
			projectID, current).Scan(&currentRole)
		if errors.Is(err, sql.ErrNoRows) || (err == nil && currentRole != "owner") {
			return nil, &HubError{Status: 409, Code: "owner_state_conflict", Message: "현재 프로젝트 소유자 상태가 맞지 않아요 — 관리자가 확인해야 해요"}
		}
		if err != nil {
			return nil, err
		}
		var kind, role string
		var approved int
		err = tx.QueryRow("SELECT kind,human_approved,role FROM callsign WHERE project_id=? AND id=? AND revoked_at IS NULL",
			projectID, callsign).Scan(&kind, &approved, &role)
		if errors.Is(err, sql.ErrNoRows) {
			return nil, NotFound("콜사인이 없어요: " + projectID + "/" + callsign)
		}
		if err != nil {
			return nil, err
		}
		if kind != "human" || approved == 0 {
			return nil, &HubError{Status: 409, Code: "owner_requires_approved_human", Message: "소유자는 승인된 human 콜사인이어야 해요", Detail: map[string]any{"callsign": callsign}}
		}
		if callsign == current {
			return map[string]any{"project_id": projectID, "owner_callsign": current, "version": version, "changed": false}, nil
		}
		res, err := tx.Exec("UPDATE project SET owner_callsign=?,version=version+1 WHERE id=? AND version=?", callsign, projectID, expectedVersion)
		if err != nil {
			return nil, err
		}
		if n, err := res.RowsAffected(); err != nil {
			return nil, err
		} else if n != 1 {
			return nil, &HubError{Status: 409, Code: "version_conflict", Message: "프로젝트가 그 사이 바뀌었어요 — 다시 읽어요", Detail: map[string]any{"current_version": version}}
		}
		oldRole, err := tx.Exec("UPDATE callsign SET role='editor',version=version+1 WHERE project_id=? AND id=? AND revoked_at IS NULL", projectID, current)
		if err != nil {
			return nil, err
		}
		if n, err := oldRole.RowsAffected(); err != nil {
			return nil, err
		} else if n != 1 {
			return nil, &HubError{Status: 409, Code: "owner_state_conflict", Message: "현재 프로젝트 소유자 상태가 바뀌었어요 — 다시 읽어요"}
		}
		newRole, err := tx.Exec("UPDATE callsign SET role='owner',version=version+1 WHERE project_id=? AND id=? AND revoked_at IS NULL", projectID, callsign)
		if err != nil {
			return nil, err
		}
		if n, err := newRole.RowsAffected(); err != nil {
			return nil, err
		} else if n != 1 {
			return nil, &HubError{Status: 409, Code: "owner_state_conflict", Message: "새 소유자 콜사인 상태가 바뀌었어요 — 다시 읽어요"}
		}
		actor := ptr(adminActor(ctx.Principal))
		if err := s.RecordEvent(tx, ctx, &projectID, "project", projectID, "owner_transfer",
			map[string]any{"owner_callsign": current, "version": version},
			map[string]any{"owner_callsign": callsign, "version": version + 1}, actor); err != nil {
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, &projectID, "callsign", current, "role_change",
			map[string]any{"role": "owner"}, map[string]any{"role": "editor"}, actor); err != nil {
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, &projectID, "callsign", callsign, "role_change",
			map[string]any{"role": role}, map[string]any{"role": "owner"}, actor); err != nil {
			return nil, err
		}
		return map[string]any{"project_id": projectID, "owner_callsign": callsign, "previous_owner": current,
			"version": version + 1, "changed": true}, nil
	})
}
