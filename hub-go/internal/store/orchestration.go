package store

import (
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"

	"github.com/ykylee/standard_ai_workflow/hub-go/internal/db"
	"github.com/ykylee/standard_ai_workflow/hub-go/internal/pytext"
)

const orchestratorLeaseTTL = 15 * time.Minute

var orchestratorSessionID = regexp.MustCompile(`^S-\d{8}-[0-9a-f]{8}$`)

func needOwner(ctx Ctx) (*Principal, error) {
	p, err := NeedCallsign(ctx)
	if err != nil {
		return nil, err
	}
	if p.Role != "owner" || p.CallsignKind != "human" || !p.HumanApproved {
		return nil, Forbidden("승인된 human 소유자(owner)만 — 오케스트레이터 지정 · 인계 · 정지는 사람이 해요 (요구 R19.1)")
	}
	return p, nil
}

// NeedOwner is the exported form of the orchestrator owner gate used by the screen API.
func NeedOwner(ctx Ctx) (*Principal, error) {
	return needOwner(ctx)
}

func (s *Store) activeSession(tx *sql.Tx, projectID string, raw any) (map[string]any, error) {
	id, ok := raw.(string)
	if !ok || !orchestratorSessionID.MatchString(id) {
		return nil, InvalidField("session", "S-YYYYMMDD-xxxxxxxx 꼴이어야 해요")
	}
	var callsign, delivery, status string
	err := tx.QueryRow(`SELECT callsign,delivery_json,status FROM session WHERE project_id=? AND id=?`, projectID, id).Scan(&callsign, &delivery, &status)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, NotFound("세션이 없어요: " + id)
	}
	if err != nil {
		return nil, err
	}
	if status == "ended" {
		return nil, &HubError{Status: 410, Code: "session_ended", Message: "끝난 세션이에요", Detail: map[string]any{"session": id}}
	}
	return map[string]any{"id": id, "callsign": callsign, "delivery_json": delivery, "status": status}, nil
}

func (s *Store) orchestratorLease(tx *sql.Tx, ctx Ctx, projectID string) (map[string]any, error) {
	var sessionID, callsign, expires string
	var halted int
	err := tx.QueryRow("SELECT session_id,callsign,expires_at,halted FROM orchestrator_lease WHERE project_id=?", projectID).Scan(&sessionID, &callsign, &expires, &halted)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if expires > db.FormatISO(ctx.Now) {
		return map[string]any{"session_id": sessionID, "callsign": callsign, "expires_at": expires, "halted": halted != 0}, nil
	}
	if _, err := tx.Exec("DELETE FROM orchestrator_lease WHERE project_id=?", projectID); err != nil {
		return nil, err
	}
	if err := s.RecordEvent(tx, ctx, &projectID, "orchestrator_lease", sessionID, "expire", map[string]any{"session": sessionID, "expires_at": expires}, nil, nil); err != nil {
		return nil, err
	}
	var owner string
	if err := tx.QueryRow("SELECT owner_callsign FROM project WHERE id=?", projectID).Scan(&owner); err != nil {
		return nil, err
	}
	_, err = s.EnqueueMessage(tx, ctx, projectID, "callsign", owner, "note", map[string]any{"event": "orchestrator_lease_expired", "session": sessionID, "text": "오케스트레이터 lease 가 만료됐다 — 작업 세션의 배정은 그대로다. 다시 지정하려면 hub_orch_declare"}, "hub", "", false, "", "")
	return nil, err
}

func (s *Store) orchestratorAddress(tx *sql.Tx, ctx Ctx, pid string) (string, string, error) {
	l, err := s.orchestratorLease(tx, ctx, pid)
	if err != nil {
		return "", "", err
	}
	if l != nil {
		return "callsign", l["callsign"].(string), nil
	}
	var owner string
	err = tx.QueryRow("SELECT owner_callsign FROM project WHERE id=?", pid).Scan(&owner)
	return "callsign", owner, err
}

func (s *Store) needOrchestrator(tx *sql.Tx, ctx Ctx, session any) (*Principal, map[string]any, error) {
	p, err := NeedCallsign(ctx)
	if err != nil {
		return nil, nil, err
	}
	if sid, ok := session.(string); ok && sid != "" {
		if err := s.checkOwnSession(tx, p, sid); err != nil {
			return nil, nil, err
		}
	}
	l, err := s.orchestratorLease(tx, ctx, p.ProjectID)
	if err != nil {
		return nil, nil, err
	}
	if l == nil || l["callsign"] != p.Callsign {
		return nil, nil, &HubError{Status: 403, Code: "not_orchestrator", Message: "지정된 오케스트레이터 콜사인만 할 수 있어요"}
	}
	return p, l, nil
}

func (s *Store) targetCallsignAndSession(tx *sql.Tx, pid, session, callsign string) (string, string, error) {
	if session != "" {
		target, err := s.activeSession(tx, pid, session)
		if err != nil {
			return "", "", err
		}
		return target["callsign"].(string), target["id"].(string), nil
	}
	if pytext.Strip(callsign) == "" {
		return "", "", InvalidField("session", "대상 콜사인(callsign) 또는 세션 ID(session)가 필요해요")
	}
	var one int
	err := tx.QueryRow("SELECT 1 FROM callsign WHERE project_id=? AND id=? AND revoked_at IS NULL", pid, callsign).Scan(&one)
	if errors.Is(err, sql.ErrNoRows) {
		return "", "", NotFound("콜사인이 없어요: " + callsign)
	}
	if err != nil {
		return "", "", err
	}
	var sid string
	err = tx.QueryRow("SELECT id FROM session WHERE project_id=? AND callsign=? AND status='active' ORDER BY last_signal_at DESC, rowid DESC LIMIT 1", pid, callsign).Scan(&sid)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return "", "", err
	}
	return callsign, sid, nil
}

func nullableStr(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func (s *Store) OrchDeclare(ctx Ctx, session string, callsign ...string) (map[string]any, error) {
	p, err := needOwner(ctx)
	if err != nil {
		return nil, err
	}
	csArg := ""
	if len(callsign) > 0 {
		csArg = callsign[0]
	}
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		call, sid, err := s.targetCallsignAndSession(tx, p.ProjectID, session, csArg)
		if err != nil {
			return nil, err
		}
		lease, err := s.orchestratorLease(tx, ctx, p.ProjectID)
		if err != nil {
			return nil, err
		}
		if lease != nil {
			return nil, &HubError{Status: 409, Code: "orchestrator_exists", Message: "오케스트레이터가 이미 있어요 — 바꾸려면 hub_orch_transfer"}
		}
		expires := db.FormatISO(ctx.Now.Add(orchestratorLeaseTTL))
		if _, err := tx.Exec("INSERT INTO orchestrator_lease(project_id,session_id,callsign,declared_by,declared_at,expires_at) VALUES(?,?,?,?,?,?)", p.ProjectID, sid, call, p.Callsign, db.FormatISO(ctx.Now), expires); err != nil {
			return nil, err
		}
		targetID := sid
		if targetID == "" {
			targetID = call
		}
		if err := s.RecordEvent(tx, ctx, &p.ProjectID, "orchestrator_lease", targetID, "declare", nil, map[string]any{"session": nullableStr(sid), "callsign": call}, nil); err != nil {
			return nil, err
		}
		if _, err := s.EnqueueMessage(tx, ctx, p.ProjectID, "callsign", call, "note", map[string]any{"event": "orchestrator_declared", "text": "이 콜사인이 프로젝트 오케스트레이터로 지정됐다 — hub_session_list 로 상태를 보고 hub_orch_assign 으로 배정한다"}, p.Callsign, "", false, "", ""); err != nil {
			return nil, err
		}
		return map[string]any{"orchestrator": map[string]any{"session": nullableStr(sid), "callsign": call, "expires_at": expires}}, nil
	})
}

func (s *Store) OrchTransfer(ctx Ctx, session string, callsign ...string) (map[string]any, error) {
	p, err := needOwner(ctx)
	if err != nil {
		return nil, err
	}
	csArg := ""
	if len(callsign) > 0 {
		csArg = callsign[0]
	}
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		call, sid, err := s.targetCallsignAndSession(tx, p.ProjectID, session, csArg)
		if err != nil {
			return nil, err
		}
		old, err := s.orchestratorLease(tx, ctx, p.ProjectID)
		if err != nil {
			return nil, err
		}
		if old == nil {
			return nil, &HubError{Status: 409, Code: "no_orchestrator", Message: "지금 오케스트레이터가 없어요 — hub_orch_declare 로 지정해요"}
		}
		expiry := db.FormatISO(ctx.Now.Add(orchestratorLeaseTTL))
		if _, err := tx.Exec("UPDATE orchestrator_lease SET session_id=?,callsign=?,expires_at=?,version=version+1 WHERE project_id=?", sid, call, expiry, p.ProjectID); err != nil {
			return nil, err
		}
		targetID := sid
		if targetID == "" {
			targetID = call
		}
		if err := s.RecordEvent(tx, ctx, &p.ProjectID, "orchestrator_lease", targetID, "transfer", map[string]any{"session": old["session_id"], "callsign": old["callsign"]}, map[string]any{"session": nullableStr(sid), "callsign": call}, nil); err != nil {
			return nil, err
		}
		var n int
		if err := tx.QueryRow("SELECT COUNT(*) FROM assignment WHERE project_id=? AND state IN ('offered','accepted')", p.ProjectID).Scan(&n); err != nil {
			return nil, err
		}
		for _, x := range []struct{ id, msg string }{{call, fmt.Sprintf("오케스트레이터를 넘겨받았다 — 열린 배정 %d건", n)}, {old["callsign"].(string), "오케스트레이터가 다른 콜사인으로 넘어갔다 — 배정 · 메시지를 더 보내지 않는다"}} {
			if _, err := s.EnqueueMessage(tx, ctx, p.ProjectID, "callsign", x.id, "note", map[string]any{"event": "orchestrator_transfer", "text": x.msg}, p.Callsign, "", false, "", ""); err != nil {
				return nil, err
			}
		}
		return map[string]any{"orchestrator": map[string]any{"session": nullableStr(sid), "callsign": call}, "open_assignments": n}, nil
	})
}

func (s *Store) OrchRelease(ctx Ctx, session string) (map[string]any, error) {
	p, err := NeedCallsign(ctx)
	if err != nil {
		return nil, err
	}
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		l, err := s.orchestratorLease(tx, ctx, p.ProjectID)
		if err != nil {
			return nil, err
		}
		if l == nil {
			return map[string]any{"released": false, "note": "오케스트레이터가 없다"}, nil
		}
		owner := p.Role == "owner" && p.CallsignKind == "human" && p.HumanApproved
		if !owner && l["callsign"] != p.Callsign {
			return nil, Forbidden("owner 나 오케스트레이터 콜사인 자신만 lease 를 풀어요")
		}
		if _, err := tx.Exec("DELETE FROM orchestrator_lease WHERE project_id=?", p.ProjectID); err != nil {
			return nil, err
		}
		targetID, _ := l["session_id"].(string)
		if targetID == "" {
			targetID, _ = l["callsign"].(string)
		}
		if err := s.RecordEvent(tx, ctx, &p.ProjectID, "orchestrator_lease", targetID, "release", map[string]any{"session": l["session_id"], "callsign": l["callsign"]}, nil, nil); err != nil {
			return nil, err
		}
		return map[string]any{"released": true}, nil
	})
}

func (s *Store) OrchHalt(ctx Ctx, on bool) (map[string]any, error) {
	p, err := needOwner(ctx)
	if err != nil {
		return nil, err
	}
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		l, err := s.orchestratorLease(tx, ctx, p.ProjectID)
		if err != nil {
			return nil, err
		}
		if l == nil {
			return nil, &HubError{Status: 409, Code: "no_orchestrator", Message: "지금 오케스트레이터가 없어요 — 멈출 것이 없어요"}
		}
		if _, err := tx.Exec("UPDATE orchestrator_lease SET halted=?,version=version+1 WHERE project_id=?", boolInt(on), p.ProjectID); err != nil {
			return nil, err
		}
		op := "resume"
		if on {
			op = "halt"
		}
		if err := s.RecordEvent(tx, ctx, &p.ProjectID, "orchestrator_lease", p.ProjectID, op, nil, map[string]any{"halted": on}, nil); err != nil {
			return nil, err
		}
		woke := []string{}
		if on {
			rows, err := tx.Query("SELECT id FROM session WHERE project_id=? AND waiting_since IS NOT NULL AND status='active'", p.ProjectID)
			if err != nil {
				return nil, err
			}
			for rows.Next() {
				var id string
				if err := rows.Scan(&id); err != nil {
					rows.Close()
					return nil, err
				}
				woke = append(woke, id)
			}
			if err := rows.Close(); err != nil {
				return nil, err
			}
			for _, id := range woke {
				if _, err := s.EnqueueMessage(tx, ctx, p.ProjectID, "session", id, "release", map[string]any{"event": "halted", "text": "오케스트레이션이 정지됐다 — 지금 일을 마무리하고 턴을 끝낸다"}, p.Callsign, "", false, "", ""); err != nil {
					return nil, err
				}
			}
		}
		return map[string]any{"halted": on, "released_waiting": woke}, nil
	})
}

func (s *Store) OrchAssign(ctx Ctx, session, taskID, toSession, note, requestID string, toCallsign ...string) (map[string]any, error) {
	if err := ScanSecrets(note, "note"); err != nil {
		return nil, err
	}
	toCSArg := ""
	if len(toCallsign) > 0 {
		toCSArg = toCallsign[0]
	}
	return s.Idempotent(ctx, requestID, func(tx *sql.Tx) (map[string]any, error) {
		p, l, err := s.needOrchestrator(tx, ctx, session)
		if err != nil {
			return nil, err
		}
		if l["halted"].(bool) {
			return nil, &HubError{Status: 423, Code: "halted", Message: "오케스트레이션이 정지돼 있어요 (hub_orch_halt)"}
		}
		task, err := s.GetTask(tx, p.ProjectID, taskID)
		if err != nil {
			return nil, err
		}
		if task["status"] == "done" {
			return nil, &HubError{Status: 409, Code: "task_done", Message: "닫힌 task 는 배정할 수 없어요"}
		}
		var targetCallsign, targetSession string
		if toSession != "" {
			target, err := s.activeSession(tx, p.ProjectID, toSession)
			if err != nil {
				return nil, err
			}
			targetCallsign = target["callsign"].(string)
			targetSession = target["id"].(string)
			var delivery string
			if err := tx.QueryRow("SELECT delivery_json FROM session WHERE project_id=? AND id=?", p.ProjectID, targetSession).Scan(&delivery); err != nil {
				return nil, err
			}
			var paths []string
			if err := json.Unmarshal([]byte(delivery), &paths); err != nil {
				return nil, err
			}
			if len(paths) == 0 {
				return nil, &HubError{Status: 409, Code: "no_delivery_path", Message: "그 세션에 전달 경로가 없어요", Detail: map[string]any{"session": targetSession}}
			}
		} else if pytext.Strip(toCSArg) != "" {
			targetCallsign = toCSArg
			var one int
			err := tx.QueryRow("SELECT 1 FROM callsign WHERE project_id=? AND id=? AND revoked_at IS NULL", p.ProjectID, targetCallsign).Scan(&one)
			if errors.Is(err, sql.ErrNoRows) {
				return nil, NotFound("콜사인이 없어요: " + targetCallsign)
			}
			if err != nil {
				return nil, err
			}
			var delivery string
			err = tx.QueryRow("SELECT id, delivery_json FROM session WHERE project_id=? AND callsign=? AND status='active' ORDER BY last_signal_at DESC, rowid DESC LIMIT 1", p.ProjectID, targetCallsign).Scan(&targetSession, &delivery)
			if err != nil && !errors.Is(err, sql.ErrNoRows) {
				return nil, err
			}
			if err == nil {
				var paths []string
				if err := json.Unmarshal([]byte(delivery), &paths); err != nil {
					return nil, err
				}
				if len(paths) == 0 {
					return nil, &HubError{Status: 409, Code: "no_delivery_path", Message: "그 세션에 전달 경로가 없어요", Detail: map[string]any{"session": targetSession}}
				}
			}
		} else {
			return nil, InvalidField("to_callsign", "대상 콜사인(to_callsign) 또는 세션 ID(to_session)가 필요해요")
		}
		if targetCallsign == l["callsign"] {
			return nil, &HubError{Status: 409, Code: "self_assignment", Message: "오케스트레이터는 자기에게 배정하지 않아요 — 직접 hub_task_claim (Q3)"}
		}
		assignee, _ := task["assignee"].(string)
		if assignee != "" && assignee != targetCallsign {
			return nil, &HubError{Status: 409, Code: "already_claimed", Message: assignee + " 가 맡고 있어요 — 그 콜사인에만 배정해요", Detail: map[string]any{"assignee": assignee}}
		}
		var title string
		if err := tx.QueryRow("SELECT title FROM task WHERE project_id=? AND id=?", p.ProjectID, taskID).Scan(&title); err != nil {
			return nil, err
		}
		fromSess, _ := l["session_id"].(string)
		mid, err := s.EnqueueMessage(tx, ctx, p.ProjectID, "callsign", targetCallsign, "assignment", map[string]any{"task_id": taskID, "title": title, "note": note, "do": "hub_inbox_ack(accept) 로 받고 수행 — 끝나면 hub_report"}, p.Callsign, fromSess, true, taskID, "")
		if err != nil {
			return nil, err
		}
		if _, err := tx.Exec("INSERT INTO assignment(project_id,task_id,session_id,callsign,message_id,state,offered_at) VALUES(?,?,?,?,?,'offered',?)", p.ProjectID, taskID, targetSession, targetCallsign, mid, db.FormatISO(ctx.Now)); err != nil {
			if strings.Contains(strings.ToLower(err.Error()), "unique") {
				return nil, &HubError{Status: 409, Code: "assignment_taken", Message: "이 task 에는 열린 배정이 있어요 — 회수(hub_orch_recall) 뒤 다시", Detail: map[string]any{"task_id": taskID}}
			}
			return nil, err
		}
		if err := s.RecordEvent(tx, ctx, &p.ProjectID, "assignment", taskID, "offer", nil, map[string]any{"callsign": targetCallsign, "session": nullableStr(targetSession), "message_id": mid}, nil); err != nil {
			return nil, err
		}
		return map[string]any{"assignment": map[string]any{"task_id": taskID, "callsign": targetCallsign, "session": nullableStr(targetSession), "state": "offered", "message_id": mid}}, nil
	})
}

func (s *Store) OrchRecall(ctx Ctx, session, taskID, reason string) (map[string]any, error) {
	return s.withWriteTx(func(tx *sql.Tx) (map[string]any, error) {
		p, _, err := s.needOrchestrator(tx, ctx, session)
		if err != nil {
			return nil, err
		}
		var callsign string
		err = tx.QueryRow("SELECT callsign FROM assignment WHERE project_id=? AND task_id=? AND state IN ('offered','accepted')", p.ProjectID, taskID).Scan(&callsign)
		if errors.Is(err, sql.ErrNoRows) {
			return nil, &HubError{Status: 409, Code: "assignment_not_open", Message: "열린 배정이 없어요", Detail: map[string]any{"task_id": taskID}}
		}
		if err != nil {
			return nil, err
		}
		if err := s.returnOfferedAssignment(tx, ctx, p.ProjectID, taskID, "recall: "+reason); err != nil {
			return nil, err
		}
		if _, err := s.EnqueueMessage(tx, ctx, p.ProjectID, "callsign", callsign, "release", map[string]any{"event": "assignment_recalled", "task_id": taskID, "reason": reason, "text": "배정이 회수됐다 — 이 task 의 일을 멈춘다 (맡은 것은 hub_task_release 로 놓는다)"}, p.Callsign, session, true, taskID, ""); err != nil {
			return nil, err
		}
		return map[string]any{"task_id": taskID, "state": "returned"}, nil
	})
}

func (s *Store) OrchMessage(ctx Ctx, session, to, kind string, body any, requestID string) (map[string]any, error) {
	if kind == "" {
		kind = "note"
	}
	if kind != "note" && kind != "release" {
		return nil, InvalidField("kind", "note · release 중 하나 (배정은 hub_orch_assign)")
	}
	var b any
	switch body.(type) {
	case map[string]any, string:
		b = body
	default:
		return nil, InvalidField("body", "문자열 또는 객체")
	}
	return s.Idempotent(ctx, requestID, func(tx *sql.Tx) (map[string]any, error) {
		p, l, err := s.needOrchestrator(tx, ctx, session)
		if err != nil {
			return nil, err
		}
		if l["halted"].(bool) && kind != "release" {
			return nil, &HubError{Status: 423, Code: "halted", Message: "오케스트레이션이 정지돼 있어요 — release 만 보낼 수 있어요"}
		}
		toKind := "callsign"
		if orchestratorSessionID.MatchString(to) {
			if _, err := s.activeSession(tx, p.ProjectID, to); err != nil {
				return nil, err
			}
			toKind = "session"
		} else {
			var n int
			err := tx.QueryRow("SELECT COUNT(*) FROM callsign WHERE project_id=? AND id=? AND revoked_at IS NULL", p.ProjectID, to).Scan(&n)
			if err != nil {
				return nil, err
			}
			if n == 0 {
				return nil, NotFound("세션 · 콜사인이 없어요: " + to)
			}
		}
		mid, err := s.EnqueueMessage(tx, ctx, p.ProjectID, toKind, to, kind, b, p.Callsign, session, true, "", "")
		if err != nil {
			return nil, err
		}
		return map[string]any{"message_id": mid, "to": toKind + ":" + to}, nil
	})
}
