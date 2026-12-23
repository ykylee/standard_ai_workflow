package httpapi

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/ykylee/standard_ai_workflow/hub-go/internal/store"
)

func expectScreenError(t *testing.T, label string, rec *httptest.ResponseRecorder, status int, message string) {
	t.Helper()
	if rec.Code != status {
		t.Fatalf("%s status=%d want %d body=%s", label, rec.Code, status, rec.Body.String())
	}
	var payload map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &payload); err != nil {
		t.Fatalf("%s invalid JSON: %v body=%s", label, err, rec.Body.String())
	}
	if payload["message"] != message {
		t.Fatalf("%s message=%q want %q body=%s", label, payload["message"], message, rec.Body.String())
	}
}

func expectProjectMoved(t *testing.T, label string, rec *httptest.ResponseRecorder, pid, to, message string) {
	t.Helper()
	if rec.Code != http.StatusGone {
		t.Fatalf("%s status=%d want 410 body=%s", label, rec.Code, rec.Body.String())
	}
	var payload map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &payload); err != nil {
		t.Fatalf("%s invalid JSON: %v body=%s", label, err, rec.Body.String())
	}
	if payload["error_code"] != "project_moved" || payload["message"] != message {
		t.Fatalf("%s payload=%#v body=%s", label, payload, rec.Body.String())
	}
	detail, _ := payload["detail"].(map[string]any)
	if detail["project_id"] != pid || detail["moved_to"] != to {
		t.Fatalf("%s detail=%#v want project_id=%q moved_to=%q", label, detail, pid, to)
	}
	if _, legacy := detail["to"]; legacy {
		t.Fatalf("%s unexpectedly returned legacy detail.to: %#v", label, detail)
	}
}

func doCookieReq(t *testing.T, h http.Handler, method, target, tok, body string, cookie *http.Cookie) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(method, target, strings.NewReader(body))
	if tok != "" {
		req.Header.Set("Authorization", "Bearer "+tok)
	}
	if strings.TrimSpace(body) != "" {
		req.Header.Set("Content-Type", "application/json")
	}
	if cookie != nil {
		req.AddCookie(cookie)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

func TestHTTPUIProjectPermissionParity(t *testing.T) {
	srv, st := newTestServer(t)
	now := time.Date(2026, 11, 22, 12, 0, 0, 0, time.UTC)
	jsonHeaders := map[string]string{"Content-Type": "application/json"}
	projectA, err := st.RegisterProject(store.Ctx{Now: now, Via: "test"}, "https://github.com/acme/perm-a", "Perm A", "owner-a", "human", "", "")
	if err != nil {
		t.Fatal(err)
	}
	pidA := projectA["project_id"].(string)
	tokenA := projectA["token"].(string)
	projectB, err := st.RegisterProject(store.Ctx{Now: now, Via: "test"}, "https://github.com/acme/perm-b", "Perm B", "owner-b", "human", "", "")
	if err != nil {
		t.Fatal(err)
	}
	tokenB := projectB["token"].(string)
	agentResp := doReq(t, srv, http.MethodPost, "/v1/tools/hub_callsign_register", tokenA,
		[]byte(fmt.Sprintf(`{"project_id":%q,"callsign":"agent-a","kind":"agent"}`, pidA)), nil)
	if agentResp.Code != http.StatusOK {
		t.Fatalf("agent register status=%d body=%s", agentResp.Code, agentResp.Body.String())
	}
	var agentJSON map[string]any
	if err := json.Unmarshal(agentResp.Body.Bytes(), &agentJSON); err != nil {
		t.Fatal(err)
	}
	agentToken := agentJSON["token"].(string)

	// release requires an approved human owner; the current orchestrator callsign alone is not enough.
	leasePath := "/api/projects/" + pidA + "/orchestration/lease"
	declared := doReq(t, srv, http.MethodPost, leasePath, tokenA, []byte(`{"action":"declare","callsign":"agent-a"}`), jsonHeaders)
	if declared.Code != http.StatusOK {
		t.Fatalf("lease declare status=%d body=%s", declared.Code, declared.Body.String())
	}
	agentRelease := doReq(t, srv, http.MethodPost, leasePath, agentToken, []byte(`{"action":"release"}`), jsonHeaders)
	expectScreenError(t, "agent lease release", agentRelease, http.StatusForbidden,
		"승인된 human 소유자(owner)만 — 오케스트레이터 지정 · 인계 · 정지는 사람이 해요 (요구 R19.1)")
	var leaseCount int
	if err := st.DB().QueryRow("SELECT COUNT(*) FROM orchestrator_lease WHERE project_id=?", pidA).Scan(&leaseCount); err != nil {
		t.Fatal(err)
	}
	if leaseCount != 1 {
		t.Fatalf("lease should remain after agent release, count=%d", leaseCount)
	}
	ownerRelease := doReq(t, srv, http.MethodPost, leasePath, tokenA, []byte(`{"action":"release"}`), jsonHeaders)
	if ownerRelease.Code != http.StatusOK || !strings.Contains(ownerRelease.Body.String(), `"released":true`) {
		t.Fatalf("owner lease release status=%d body=%s", ownerRelease.Code, ownerRelease.Body.String())
	}

	// web screen token keeps read access and callsign registration but loses project write routes.
	webToken, err := st.IssueHubToken("web", "screen", now)
	if err != nil {
		t.Fatal(err)
	}
	webRead := doReq(t, srv, http.MethodGet, "/api/projects/"+pidA, webToken, nil, nil)
	if webRead.Code != http.StatusOK {
		t.Fatalf("web project read status=%d body=%s", webRead.Code, webRead.Body.String())
	}
	webRegister := doReq(t, srv, http.MethodPost, "/api/projects/"+pidA+"/callsigns", webToken,
		[]byte(`{"callsign":"web-agent","kind":"agent","label":"web"}`), jsonHeaders)
	if webRegister.Code != http.StatusOK {
		t.Fatalf("web callsign register status=%d body=%s", webRegister.Code, webRegister.Body.String())
	}
	ownMessage := "쓰기는 이 프로젝트의 콜사인 토큰으로만 해요 (화면 공용 토큰은 읽기 · 등록만)"
	for _, tc := range []struct {
		label string
		path  string
		body  string
		code  int
		msg   string
	}{
		{"web ideas post", "/api/projects/" + pidA + "/ideas", `{"body":"x"}`, http.StatusForbidden, ownMessage},
		{"web ideas act", "/api/projects/" + pidA + "/ideas/I-0001", `{}`, http.StatusForbidden, ownMessage},
		{"web confirmations read", "/api/projects/" + pidA + "/confirmations", "", http.StatusForbidden, ownMessage},
		{"web confirmation decide", "/api/projects/" + pidA + "/confirmations/SR-0001", `{"decision":"approve"}`, http.StatusForbidden, ownMessage},
		{"web guide post", "/api/projects/" + pidA + "/guide", `{"base_version":0,"body":"x"}`, http.StatusForbidden, ownMessage},
		{"web guide decide", "/api/projects/" + pidA + "/guide/proposals/GP-0001", `{"approve":true}`, http.StatusForbidden, ownMessage},
		{"web dcr decide", "/api/projects/" + pidA + "/dcr/D-0001/decision", `{"expected_version":1}`, http.StatusForbidden, ownMessage},
		{"web halt", "/api/projects/" + pidA + "/orchestration/halt", `{"on":true}`, http.StatusForbidden, ownMessage},
		{"web lease", "/api/projects/" + pidA + "/orchestration/lease", `{"action":"release"}`, http.StatusForbidden, ownMessage},
		{"web approval decide", "/api/projects/" + pidA + "/orchestration/approvals/SR-0001", `{"decision":"approve","note":""}`, http.StatusForbidden, ownMessage},
		{"web message close", "/api/projects/" + pidA + "/orchestration/messages/M-0001/close", `{}`, http.StatusForbidden, ownMessage},
		{"web relay invite", "/api/projects/" + pidA + "/orchestration/relays/invite", `{}`, http.StatusForbidden, ownMessage},
		{"web relay revoke", "/api/projects/" + pidA + "/orchestration/relays/H-1/revoke", `{}`, http.StatusForbidden, ownMessage},
		{"web environment pairing", "/api/projects/" + pidA + "/environment-pairing", `{"callsign":"owner-a"}`, http.StatusForbidden, "해당 프로젝트 owner 콜사인으로 연결해야 해요"},
		{"web response", "/api/projects/" + pidA + "/tasks/TASK-ANY/responses", `{}`, http.StatusForbidden, "결정 답은 콜사인 토큰으로만 써요 (화면 공용 토큰은 읽기 · 등록만)"},
		{"web owner", "/api/projects/" + pidA + "/owner", `{"callsign":"owner-a","expected_version":0}`, http.StatusForbidden, "허브 관리자(admin 토큰 또는 관리자 계정)만 할 수 있어요"},
		{"web callsign approve", "/api/projects/" + pidA + "/callsigns/approve-target/approve", `{}`, http.StatusForbidden, "승인은 이 프로젝트의 소유자 콜사인 토큰으로만 해요"},
		{"web callsign delete", "/api/projects/" + pidA + "/callsigns/approve-target/delete", `{"confirm":"approve-target"}`, http.StatusForbidden, "콜사인 삭제는 허브 관리자만 해요"},
	} {
		var rec *httptest.ResponseRecorder
		if tc.body == "" {
			rec = doReq(t, srv, http.MethodGet, tc.path, webToken, nil, nil)
		} else {
			rec = doReq(t, srv, http.MethodPost, tc.path, webToken, []byte(tc.body), jsonHeaders)
		}
		expectScreenError(t, tc.label, rec, tc.code, tc.msg)
	}

	// cross-project callsign tokens get each route's documented permission error.
	for _, tc := range []struct {
		label string
		path  string
		body  string
		code  int
		msg   string
	}{
		{"cross project read", "/api/projects/" + pidA, "", http.StatusForbidden, "이 토큰의 프로젝트가 아니에요"},
		{"cross project tasks", "/api/projects/" + pidA + "/tasks", "", http.StatusForbidden, "이 토큰의 프로젝트가 아니에요"},
		{"cross project callsigns", "/api/projects/" + pidA + "/callsigns", "", http.StatusForbidden, "이 토큰의 프로젝트가 아니에요"},
		{"cross project register", "/api/projects/" + pidA + "/callsigns", `{}`, http.StatusForbidden, "이 토큰의 프로젝트가 아니에요"},
		{"cross project confirmations", "/api/projects/" + pidA + "/confirmations", "", http.StatusForbidden, ownMessage},
		{"cross project idea", "/api/projects/" + pidA + "/ideas", `{"body":"x"}`, http.StatusForbidden, ownMessage},
		{"cross project guide", "/api/projects/" + pidA + "/guide", `{"base_version":0}`, http.StatusForbidden, ownMessage},
		{"cross project lease", "/api/projects/" + pidA + "/orchestration/lease", `{"action":"release"}`, http.StatusForbidden, ownMessage},
		{"cross project environment pairing", "/api/projects/" + pidA + "/environment-pairing", `{"callsign":"owner-a"}`, http.StatusForbidden, "해당 프로젝트 owner 콜사인으로 연결해야 해요"},
		{"cross project approve", "/api/projects/" + pidA + "/callsigns/agent-a/approve", `{}`, http.StatusForbidden, "승인은 이 프로젝트의 소유자 콜사인 토큰으로만 해요"},
		{"cross project delete", "/api/projects/" + pidA + "/callsigns/agent-a/delete", `{"confirm":"agent-a"}`, http.StatusForbidden, "콜사인 삭제는 허브 관리자만 해요"},
		{"cross project owner", "/api/projects/" + pidA + "/owner", `{"callsign":"owner-a","expected_version":0}`, http.StatusForbidden, "허브 관리자(admin 토큰 또는 관리자 계정)만 할 수 있어요"},
		{"cross project response", "/api/projects/" + pidA + "/tasks/TASK-ANY/responses", `{}`, http.StatusForbidden, "이 토큰의 프로젝트가 아니에요"},
	} {
		var rec *httptest.ResponseRecorder
		if tc.body == "" {
			rec = doReq(t, srv, http.MethodGet, tc.path, tokenB, nil, nil)
		} else {
			rec = doReq(t, srv, http.MethodPost, tc.path, tokenB, []byte(tc.body), jsonHeaders)
		}
		expectScreenError(t, tc.label, rec, tc.code, tc.msg)
	}
	missingProject := doReq(t, srv, http.MethodGet, "/api/projects/no-such-project", webToken, nil, nil)
	expectScreenError(t, "missing project scope", missingProject, http.StatusNotFound, "프로젝트가 없어요: no-such-project")

	// project_moved wins over the token project mismatch check, and sealed project tokens get 410 on top-level API routes and tool calls too.
	movedProject, err := st.RegisterProject(store.Ctx{Now: now, Via: "test"}, "https://github.com/acme/perm-moved", "Perm Moved", "owner-m", "human", "", "")
	if err != nil {
		t.Fatal(err)
	}
	pidMoved := movedProject["project_id"].(string)
	tokenMoved := movedProject["token"].(string)
	if _, err := st.DB().Exec("UPDATE project SET settings_json=? WHERE id=?", `{"moved":{"to":"https://new.example/hub"}}`, pidMoved); err != nil {
		t.Fatal(err)
	}
	wantMovedMessage := "이 프로젝트는 다른 허브로 옮겨졌어요: https://new.example/hub — 환경의 허브 주소를 바꾸고(토큰은 그대로) 새 허브에서 hub_setup_plan 으로 .workflow-hub/env · .mcp.json 을 다시 써요"
	movedResp := doReq(t, srv, http.MethodGet, "/api/projects/"+pidMoved, tokenB, nil, nil)
	expectProjectMoved(t, "moved project path", movedResp, pidMoved, "https://new.example/hub", wantMovedMessage)
	for _, endpoint := range []string{"/api/session", "/api/projects", "/api/accounts"} {
		rec := doReq(t, srv, http.MethodGet, endpoint, tokenMoved, nil, nil)
		expectProjectMoved(t, "sealed top-level "+endpoint, rec, pidMoved, "https://new.example/hub", wantMovedMessage)
	}
	toolMoved := doReq(t, srv, http.MethodPost, "/v1/tools/hub_task_list", tokenMoved, []byte(`{}`), jsonHeaders)
	expectProjectMoved(t, "tool project_moved", toolMoved, pidMoved, "https://new.example/hub", wantMovedMessage)
	for _, endpoint := range []string{"/api/no-such-top-route", "/api/projects/" + pidMoved + "/no-such-subroute"} {
		rec := doReq(t, srv, http.MethodGet, endpoint, tokenMoved, nil, nil)
		if rec.Code != http.StatusNotFound || strings.TrimSpace(rec.Body.String()) != "Not Found" || !strings.Contains(rec.Header().Get("Content-Type"), "text/plain") {
			t.Fatalf("sealed unknown route %s status=%d body=%q content-type=%q", endpoint, rec.Code, rec.Body.String(), rec.Header().Get("Content-Type"))
		}
	}

	// an admin account cookie elevates a bearer callsign token even on another project.
	adminSession, _, _, err := st.AccountEnroll(tokenA, "hub.admin", "Hub Admin", "long-test-password-123", now)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := st.AccountSetAdmin("hub.admin", true, now, "test"); err != nil {
		t.Fatal(err)
	}
	adminCookie := &http.Cookie{Name: "workflow_hub_session", Value: adminSession}
	targetResp := doReq(t, srv, http.MethodPost, "/api/projects/"+pidA+"/callsigns", tokenA,
		[]byte(`{"callsign":"approve-target","kind":"human","label":"target"}`), jsonHeaders)
	if targetResp.Code != http.StatusOK {
		t.Fatalf("approve target register status=%d body=%s", targetResp.Code, targetResp.Body.String())
	}
	approveResp := doCookieReq(t, srv, http.MethodPost, "http://127.0.0.1:8770/api/projects/"+pidA+"/callsigns/approve-target/approve", tokenB, `{}`, adminCookie)
	if approveResp.Code != http.StatusOK {
		t.Fatalf("admin cookie approve status=%d body=%s", approveResp.Code, approveResp.Body.String())
	}
	var approved int
	if err := st.DB().QueryRow("SELECT human_approved FROM callsign WHERE project_id=? AND id=?", pidA, "approve-target").Scan(&approved); err != nil {
		t.Fatal(err)
	}
	if approved != 1 {
		t.Fatal("admin cookie approve did not approve the callsign")
	}
	var projectVersion int
	if err := st.DB().QueryRow("SELECT version FROM project WHERE id=?", pidA).Scan(&projectVersion); err != nil {
		t.Fatal(err)
	}
	ownerResp := doCookieReq(t, srv, http.MethodPost, "http://127.0.0.1:8770/api/projects/"+pidA+"/owner", tokenB,
		fmt.Sprintf(`{"callsign":"owner-a","expected_version":%d}`, projectVersion), adminCookie)
	if ownerResp.Code != http.StatusOK {
		t.Fatalf("admin cookie owner status=%d body=%s", ownerResp.Code, ownerResp.Body.String())
	}
	deleteTargetResp := doReq(t, srv, http.MethodPost, "/api/projects/"+pidA+"/callsigns", tokenA,
		[]byte(`{"callsign":"delete-target","kind":"human","label":"delete"}`), jsonHeaders)
	if deleteTargetResp.Code != http.StatusOK {
		t.Fatalf("delete target register status=%d body=%s", deleteTargetResp.Code, deleteTargetResp.Body.String())
	}
	deleteResp := doCookieReq(t, srv, http.MethodPost, "http://127.0.0.1:8770/api/projects/"+pidA+"/callsigns/delete-target/delete", tokenB, `{"confirm":"delete-target"}`, adminCookie)
	if deleteResp.Code != http.StatusOK {
		t.Fatalf("admin cookie delete status=%d body=%s", deleteResp.Code, deleteResp.Body.String())
	}
	var deleted int
	if err := st.DB().QueryRow("SELECT COUNT(*) FROM callsign WHERE project_id=? AND id=?", pidA, "delete-target").Scan(&deleted); err != nil {
		t.Fatal(err)
	}
	if deleted != 0 {
		t.Fatal("admin cookie delete did not delete the callsign")
	}
}

func TestHTTPUIRouteMethodBodyQueryAndUnknownParity(t *testing.T) {
	srv, st := newTestServer(t)
	now := time.Date(2026, 11, 22, 12, 0, 0, 0, time.UTC)
	jsonHeaders := map[string]string{"Content-Type": "application/json"}
	project, err := st.RegisterProject(store.Ctx{Now: now, Via: "test"}, "https://github.com/acme/route-parity", "Route Parity", "owner-a", "human", "", "")
	if err != nil {
		t.Fatal(err)
	}
	pid := project["project_id"].(string)
	token := project["token"].(string)

	for _, tc := range []struct {
		label  string
		method string
		path   string
		allow  string
	}{
		{"post session", http.MethodPost, "/api/session", "GET, HEAD"},
		{"post projects", http.MethodPost, "/api/projects", "GET, HEAD"},
		{"post project tasks", http.MethodPost, "/api/projects/" + pid + "/tasks", "GET, HEAD"},
		{"get guide proposal", http.MethodGet, "/api/projects/" + pid + "/guide/proposals/GP-1", "POST"},
		{"delete session", http.MethodDelete, "/api/session", "GET, HEAD"},
	} {
		rec := doReq(t, srv, tc.method, tc.path, token, nil, nil)
		if rec.Code != http.StatusMethodNotAllowed || strings.TrimSpace(rec.Body.String()) != "Method Not Allowed" || rec.Header().Get("Allow") != tc.allow || !strings.Contains(rec.Header().Get("Content-Type"), "text/plain") {
			t.Fatalf("%s status=%d allow=%q content-type=%q body=%q", tc.label, rec.Code, rec.Header().Get("Allow"), rec.Header().Get("Content-Type"), rec.Body.String())
		}
	}
	head := doReq(t, srv, http.MethodHead, "/api/session", token, nil, nil)
	if head.Code != http.StatusOK || head.Body.Len() != 0 {
		t.Fatalf("head session status=%d body=%q", head.Code, head.Body.String())
	}

	plainNoToken := doReq(t, srv, http.MethodPost, "/api/projects/"+pid+"/guide", "", []byte("x"), map[string]string{"Content-Type": "text/plain"})
	expectScreenError(t, "plain guide body before auth", plainNoToken, http.StatusUnsupportedMediaType, "본문은 application/json 이어야 해요")
	badJSONNoToken := doReq(t, srv, http.MethodPost, "/api/projects/"+pid+"/guide", "", []byte("{bad"), jsonHeaders)
	if badJSONNoToken.Code != http.StatusBadRequest || !strings.Contains(badJSONNoToken.Body.String(), `"error_code":"invalid_json"`) {
		t.Fatalf("bad JSON before auth status=%d body=%s", badJSONNoToken.Code, badJSONNoToken.Body.String())
	}
	wrongMethodNoToken := doReq(t, srv, http.MethodPost, "/api/session", "", []byte("x"), map[string]string{"Content-Type": "text/plain"})
	if wrongMethodNoToken.Code != http.StatusMethodNotAllowed || strings.TrimSpace(wrongMethodNoToken.Body.String()) != "Method Not Allowed" {
		t.Fatalf("wrong method before body status=%d body=%q", wrongMethodNoToken.Code, wrongMethodNoToken.Body.String())
	}

	tasksBadLimit := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/tasks?limit=abc", token, nil, nil)
	expectScreenError(t, "tasks limit parse", tasksBadLimit, http.StatusBadRequest, "limit: limit · offset 는 정수여야 해요")
	tasksBadOffset := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/tasks?offset=xyz", token, nil, nil)
	expectScreenError(t, "tasks offset parse", tasksBadOffset, http.StatusBadRequest, "limit: limit · offset 는 정수여야 해요")
	for _, path := range []string{"/api/projects/" + pid + "/events?limit=abc", "/api/projects/" + pid + "/wiki?q=x&limit=abc"} {
		rec := doReq(t, srv, http.MethodGet, path, token, nil, nil)
		if rec.Code != http.StatusInternalServerError || strings.TrimSpace(rec.Body.String()) != "Internal Server Error" || !strings.Contains(rec.Header().Get("Content-Type"), "text/plain") {
			t.Fatalf("query parse %s status=%d body=%q content-type=%q", path, rec.Code, rec.Body.String(), rec.Header().Get("Content-Type"))
		}
	}

	unknownTop := doReq(t, srv, http.MethodGet, "/api/no-such-route", token, nil, nil)
	if unknownTop.Code != http.StatusNotFound || strings.TrimSpace(unknownTop.Body.String()) != "Not Found" {
		t.Fatalf("unknown top route status=%d body=%q", unknownTop.Code, unknownTop.Body.String())
	}
	unknownSub := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/no-such-subroute", token, nil, nil)
	if unknownSub.Code != http.StatusNotFound || strings.TrimSpace(unknownSub.Body.String()) != "Not Found" {
		t.Fatalf("unknown project route status=%d body=%q", unknownSub.Code, unknownSub.Body.String())
	}
}

func TestHTTPUIRouteEdgeParity(t *testing.T) {
	srv, st := newTestServer(t)
	now := time.Date(2026, 11, 22, 12, 0, 0, 0, time.UTC)
	project, err := st.RegisterProject(store.Ctx{Now: now, Via: "test"}, "https://github.com/acme/edge-parity", "Edge Parity", "owner-a", "human", "", "")
	if err != nil {
		t.Fatal(err)
	}
	pid := project["project_id"].(string)
	token := project["token"].(string)
	jsonHeaders := map[string]string{"Content-Type": "application/json"}

	for _, tc := range []struct {
		method, path, location string
	}{
		{http.MethodGet, "/api/session/", "http://example.com/api/session"},
		{http.MethodPost, "/api/session/", "http://example.com/api/session"},
		{http.MethodHead, "/api/session/", "http://example.com/api/session"},
		{http.MethodGet, "/api/projects/", "http://example.com/api/projects"},
		{http.MethodGet, "/api/projects/" + pid + "/", "http://example.com/api/projects/" + pid},
		{http.MethodGet, "/api/projects/" + pid + "/tasks/?limit=5", "http://example.com/api/projects/" + pid + "/tasks?limit=5"},
		{http.MethodGet, "/api/session//", "http://example.com/api/session"},
		{http.MethodPost, "/api/session//", "http://example.com/api/session"},
		{http.MethodHead, "/api/session///", "http://example.com/api/session"},
		{http.MethodGet, "/api/projects/" + pid + "/tasks//?limit=5", "http://example.com/api/projects/" + pid + "/tasks?limit=5"},
		{http.MethodPost, "/api/account/login/", "http://example.com/api/account/login"},
	} {
		rec := doReq(t, srv, tc.method, tc.path, token, nil, nil)
		if rec.Code != http.StatusTemporaryRedirect || rec.Header().Get("Location") != tc.location || rec.Header().Get("Content-Length") != "0" {
			t.Fatalf("redirect %s %s status=%d location=%q content-length=%q body=%q", tc.method, tc.path, rec.Code, rec.Header().Get("Location"), rec.Header().Get("Content-Length"), rec.Body.String())
		}
		if rec.Header().Get("Content-Security-Policy") != "" || rec.Header().Get("X-Hub-Version") != "" {
			t.Fatalf("routing redirect %s %s carried endpoint headers", tc.method, tc.path)
		}
	}
	for _, method := range []string{http.MethodGet, http.MethodPost} {
		for _, path := range []string{"/api", "/api/", "/api//", "/api//session", "/api//projects/" + pid + "/tasks"} {
			rec := doReq(t, srv, method, path, token, nil, nil)
			if rec.Code != http.StatusNotFound || strings.TrimSpace(rec.Body.String()) != "Not Found" || rec.Header().Get("Location") != "" || !strings.Contains(rec.Header().Get("Content-Type"), "text/plain") {
				t.Fatalf("%s %s status=%d body=%q location=%q content-type=%q", method, path, rec.Code, rec.Body.String(), rec.Header().Get("Location"), rec.Header().Get("Content-Type"))
			}
		}
	}
	for _, path := range []string{"/api/session", "/api/projects", "/api/projects/" + pid + "/tasks", "/api/projects/" + pid + "/guide"} {
		get := doReq(t, srv, http.MethodGet, path, token, nil, nil)
		head := doReq(t, srv, http.MethodHead, path, token, nil, nil)
		if head.Code != get.Code || head.Body.Len() != 0 || head.Header().Get("Content-Length") != strconv.Itoa(get.Body.Len()) {
			t.Fatalf("HEAD %s status=%d body=%q content-length=%q; GET status=%d length=%d", path, head.Code, head.Body.String(), head.Header().Get("Content-Length"), get.Code, get.Body.Len())
		}
	}

	for _, tc := range []struct {
		query         string
		limit, offset int
	}{
		{"limit=1_0", 10, 0},
		{"limit=%2B2&offset=%D9%A1", 2, 1},
		{"limit=%EF%BC%92", 2, 0},
		{"limit=%203%20", 3, 0},
		{"limit=0_1&offset=1_0", 1, 10},
	} {
		rec := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/tasks?"+tc.query, token, nil, nil)
		if rec.Code != http.StatusOK {
			t.Fatalf("tasks query %s status=%d body=%s", tc.query, rec.Code, rec.Body.String())
		}
		var out struct {
			Limit  int `json:"limit"`
			Offset int `json:"offset"`
		}
		if err := json.Unmarshal(rec.Body.Bytes(), &out); err != nil {
			t.Fatalf("tasks query %s JSON: %v", tc.query, err)
		}
		if out.Limit != tc.limit || out.Offset != tc.offset {
			t.Fatalf("tasks query %s limit=%d offset=%d want %d/%d", tc.query, out.Limit, out.Offset, tc.limit, tc.offset)
		}
	}
	for _, query := range []string{"limit=1__0", "limit=_1", "limit=1_", "limit=%1C2"} {
		rec := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/tasks?"+query, token, nil, nil)
		expectScreenError(t, "tasks invalid int "+query, rec, http.StatusBadRequest, "limit: limit · offset 는 정수여야 해요")
	}
	expectScreenError(t, "tasks huge limit", doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/tasks?limit=999999999999999999999999999999", token, nil, nil), http.StatusBadRequest, "limit: 1~100")
	expectScreenError(t, "tasks huge offset", doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/tasks?offset=999999999999999999999999999999", token, nil, nil), http.StatusBadRequest, "offset: 0~1000000")
	expectScreenError(t, "tasks negative limit", doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/tasks?limit=-1", token, nil, nil), http.StatusBadRequest, "limit: 1~100")

	for _, query := range []string{"after_seq=1_0&limit=1_0", "after_seq=%D9%A1", "after_seq=%203%20"} {
		rec := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/events?"+query, token, nil, nil)
		if rec.Code != http.StatusOK {
			t.Fatalf("events query %s status=%d body=%s", query, rec.Code, rec.Body.String())
		}
	}
	for _, query := range []string{"after_seq=abc", "after_seq=1__0", "after_seq=%1C2", "after_seq=999999999999999999999999999999"} {
		rec := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/events?"+query, token, nil, nil)
		if rec.Code != http.StatusInternalServerError || strings.TrimSpace(rec.Body.String()) != "Internal Server Error" || !strings.Contains(rec.Header().Get("Content-Type"), "text/plain") {
			t.Fatalf("events invalid %s status=%d body=%q content-type=%q", query, rec.Code, rec.Body.String(), rec.Header().Get("Content-Type"))
		}
		if rec.Header().Get("Content-Security-Policy") != "" || rec.Header().Get("X-Hub-Version") != "" {
			t.Fatalf("events invalid %s carried endpoint headers: %#v", query, rec.Header())
		}
	}
	for _, query := range []string{"limit=0", "limit=1001", "limit=999999999999999999999999999999", "limit=999999999999999999999999999999&after_seq=999999999999999999999999999999"} {
		expectScreenError(t, "events limit range "+query, doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/events?"+query, token, nil, nil), http.StatusBadRequest, "limit: 1~1000")
	}
	for _, query := range []string{"q=x&limit=1_0", "q=x&limit=%D9%A1", "q=x&limit=%EF%BC%92", "q=x&limit=999999999999999999999999999999"} {
		rec := doReq(t, srv, http.MethodGet, "/api/projects/"+pid+"/wiki?"+query, token, nil, nil)
		if rec.Code != http.StatusOK {
			t.Fatalf("wiki query %s status=%d body=%s", query, rec.Code, rec.Body.String())
		}
	}

	emptyCookieReq := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8770/api/projects/"+pid+"/guide", strings.NewReader("{}"))
	emptyCookieReq.Header.Set("Content-Type", "application/json")
	emptyCookieReq.Header.Set("Origin", "https://evil.example")
	emptyCookieReq.AddCookie(&http.Cookie{Name: "workflow_hub_session", Value: ""})
	emptyCookieRec := httptest.NewRecorder()
	srv.ServeHTTP(emptyCookieRec, emptyCookieReq)
	expectScreenError(t, "empty session cookie skips origin check", emptyCookieRec, http.StatusUnauthorized, "토큰이 없어요 — 화면 공용 토큰이 꺼져 있어요. 콜사인 토큰을 넣어요")
	fakeCookieReq := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8770/api/projects/"+pid+"/guide", strings.NewReader("{}"))
	fakeCookieReq.Header.Set("Content-Type", "application/json")
	fakeCookieReq.Header.Set("Origin", "https://evil.example")
	fakeCookieReq.AddCookie(&http.Cookie{Name: "workflow_hub_session", Value: "bogus"})
	fakeCookieRec := httptest.NewRecorder()
	srv.ServeHTTP(fakeCookieRec, fakeCookieReq)
	expectScreenError(t, "non-empty session cookie checks origin", fakeCookieRec, http.StatusForbidden, "같은 출처의 브라우저 요청만 허용해요")

	noOriginReq := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8770/api/account/login", strings.NewReader("{}"))
	noOriginReq.Header.Set("Content-Type", "application/json")
	noOriginRec := httptest.NewRecorder()
	srv.ServeHTTP(noOriginRec, noOriginReq)
	expectScreenError(t, "account login missing origin", noOriginRec, http.StatusForbidden, "같은 출처의 브라우저 요청만 허용해요")
	var originPayload map[string]any
	if err := json.Unmarshal(noOriginRec.Body.Bytes(), &originPayload); err != nil {
		t.Fatalf("account origin payload: %v", err)
	}
	if detail, ok := originPayload["detail"].(map[string]any); !ok || len(detail) != 0 {
		t.Fatalf("account origin detail=%#v want empty object", originPayload["detail"])
	}
	for _, tc := range []struct{ body, message string }{
		{"{bad", "본문이 올바른 JSON이 아니에요"},
		{"[]", "본문은 JSON 객체예요"},
	} {
		req := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8770/api/account/login", strings.NewReader(tc.body))
		req.Header.Set("Origin", "http://127.0.0.1:8770")
		req.Header.Set("Content-Type", "application/json")
		rec := httptest.NewRecorder()
		srv.ServeHTTP(rec, req)
		expectScreenError(t, "account JSON "+tc.body, rec, http.StatusBadRequest, tc.message)
	}
	for _, tc := range []struct{ body, message string }{
		{"{bad", "본문이 JSON 이 아니에요"},
		{"[]", "본문은 JSON 객체예요"},
	} {
		rec := doReq(t, srv, http.MethodPost, "/api/projects/"+pid+"/guide", token, []byte(tc.body), jsonHeaders)
		expectScreenError(t, "project JSON "+tc.body, rec, http.StatusBadRequest, tc.message)
	}
	for _, tc := range []struct{ path, message string }{
		{"/api/account/link", "허브 계정에 로그인해야 콜사인을 연결할 수 있어요"},
		{"/api/account/join", "허브 계정에 로그인해야 프로젝트에 참여할 수 있어요"},
	} {
		req := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8770"+tc.path, strings.NewReader("{}"))
		req.Header.Set("Origin", "http://127.0.0.1:8770")
		req.Header.Set("Content-Type", "application/json")
		req.AddCookie(&http.Cookie{Name: "workflow_hub_session", Value: ""})
		rec := httptest.NewRecorder()
		srv.ServeHTTP(rec, req)
		expectScreenError(t, "account empty cookie "+tc.path, rec, http.StatusUnauthorized, tc.message)
	}

	owner, err := st.Authenticate(token, &now, "test")
	if err != nil {
		t.Fatal(err)
	}
	reportBody := func(id string) map[string]any {
		return map[string]any{
			"harness_id": id, "display_name": id,
			"mcp_transports": []any{"streamable-http"}, "config_formats": []any{"mcp-http-json-v1"},
			"entry_file_candidates": []any{"AGENTS.md"}, "mcp_config_candidates": []any{"review-mcp.json"},
		}
	}
	pendingReport, err := st.HarnessReportSubmit(store.Ctx{Now: now, Via: "mcp", Principal: owner}, reportBody("edge-pending"))
	if err != nil {
		t.Fatal(err)
	}
	approvedReport, err := st.HarnessReportSubmit(store.Ctx{Now: now, Via: "mcp", Principal: owner}, reportBody("edge-approved"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := st.DB().Exec("UPDATE harness_report SET status='approved' WHERE id=?", approvedReport["report_id"].(string)); err != nil {
		t.Fatal(err)
	}
	adminToken, err := st.IssueHubToken("admin", "edge-admin", now)
	if err != nil {
		t.Fatal(err)
	}
	queue := doReq(t, srv, http.MethodGet, "/api/harness-reports", adminToken, nil, nil)
	if queue.Code != http.StatusOK {
		t.Fatalf("harness-reports default status=%d body=%s", queue.Code, queue.Body.String())
	}
	var queueBody struct {
		Reports []map[string]any `json:"reports"`
	}
	if err := json.Unmarshal(queue.Body.Bytes(), &queueBody); err != nil {
		t.Fatalf("harness-reports JSON: %v", err)
	}
	if len(queueBody.Reports) != 1 || queueBody.Reports[0]["id"] != pendingReport["report_id"] || queueBody.Reports[0]["status"] != "pending" {
		t.Fatalf("harness-reports default should be pending only: %#v", queueBody.Reports)
	}
	allQueue := doReq(t, srv, http.MethodGet, "/api/harness-reports?status=", adminToken, nil, nil)
	var allBody struct {
		Reports []map[string]any `json:"reports"`
	}
	if err := json.Unmarshal(allQueue.Body.Bytes(), &allBody); err != nil {
		t.Fatalf("harness-reports all JSON: %v", err)
	}
	if len(allBody.Reports) != 2 {
		t.Fatalf("harness-reports explicit empty status should return all: %#v", allBody.Reports)
	}
}
