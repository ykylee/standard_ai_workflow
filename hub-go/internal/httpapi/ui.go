package httpapi

import (
	"bytes"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net/http"
	"net/url"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/ykylee/standard_ai_workflow/hub-go/internal/judge"
	"github.com/ykylee/standard_ai_workflow/hub-go/internal/pytext"
	"github.com/ykylee/standard_ai_workflow/hub-go/internal/store"
	"github.com/ykylee/standard_ai_workflow/hub-go/internal/tools"
)

func (s *Server) handleUIAPI(w http.ResponseWriter, r *http.Request) {
	route := matchScreenAPIRoute(r.URL.Path, r.Method)
	if !route.known {
		if target, ok := screenTrailingSlashTarget(r.URL.Path); ok {
			writeScreenRedirect(w, r, target)
			return
		}
		writeScreenNotFound(w)
		return
	}
	if !route.allowed {
		writeScreenMethodNotAllowed(w, route.allow)
		return
	}
	now := s.cfg.Clock().UTC().Truncate(time.Second)
	for k, v := range screenHeaders {
		w.Header().Set(k, v)
	}
	w.Header().Set("Cache-Control", "no-store")
	s.writeHubHeaders(w)
	if r.Method == http.MethodHead {
		hw := &screenHeadWriter{ResponseWriter: w}
		defer hw.finish()
		w = hw
		r.Method = http.MethodGet
	}
	if route.body {
		if err := prevalidateScreenJSONBody(r); err != nil {
			writeScreenError(w, err)
			return
		}
	}
	if strings.HasPrefix(r.URL.Path, "/api/account/") {
		s.handleAccountAPI(w, r, now)
		return
	}
	if r.Method == http.MethodPost && bearerToken(r.Header) == "" {
		if cookie, cookieErr := r.Cookie("workflow_hub_session"); cookieErr == nil && cookie.Value != "" && !s.screenOrigin(r).ok {
			writeScreenError(w, &store.HubError{Status: http.StatusForbidden, Code: "origin_mismatch", Message: "같은 출처의 브라우저 요청만 허용해요"})
			return
		}
	}
	principal, err := s.screenPrincipal(r, now)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	if route.project {
		s.handleProjectUIAPI(w, r, principal, now)
		return
	}
	pid := ""
	if principal != nil {
		pid = principal.ProjectID
	}
	if pid != "" {
		moved, movedErr := s.cfg.Store.ProjectMoved(pid)
		if movedErr != nil {
			writeScreenError(w, movedErr)
			return
		}
		if moved != "" {
			writeScreenError(w, projectMovedError(pid, moved))
			return
		}
	}
	switch r.URL.Path {
	case "/api/session":
		account, err := s.sessionAccount(r, now)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		payload := map[string]any{"principal": principalSummary(principal), "account": account, "web_token": s.cfg.WebTokenName != ""}
		writeJSONResponse(w, http.StatusOK, payload)
	case "/api/projects":
		account, err := s.sessionAccount(r, now)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if account != nil && principal.Kind == "admin" && principal.AuthMode == "account" {
			projects, listErr := s.screenProjects("")
			if listErr != nil {
				writeScreenError(w, listErr)
				return
			}
			writeJSONResponse(w, http.StatusOK, map[string]any{"projects": projects, "principal": principalSummary(principal), "account": account})
			return
		}
		if account != nil {
			ids, err := s.cfg.Store.AccountProjects(account.ID)
			if err != nil {
				writeScreenError(w, err)
				return
			}
			all := []map[string]any{}
			for _, id := range ids {
				rows, err := s.screenProjects(id)
				if err != nil {
					writeScreenError(w, err)
					return
				}
				all = append(all, rows...)
			}
			writeJSONResponse(w, http.StatusOK, map[string]any{"projects": all, "principal": map[string]any{"kind": "account", "name": account.DisplayName}, "account": account})
			return
		}
		pid := ""
		if principal.Kind == "callsign" {
			pid = principal.ProjectID
		}
		projects, listErr := s.screenProjects(pid)
		if listErr != nil {
			writeScreenError(w, listErr)
			return
		}
		writeJSONResponse(w, http.StatusOK, map[string]any{"projects": projects, "principal": principalSummary(principal)})
	case "/api/accounts":
		if principal.Kind != "admin" {
			writeScreenError(w, store.Forbidden(adminOnlyMessage))
			return
		}
		if r.Method != http.MethodGet {
			writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "GET 만 지원해요", "detail": map[string]any{}})
			return
		}
		list, err := s.cfg.Store.AccountList()
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, map[string]any{"accounts": list})
	case "/api/environments":
		if principal.Kind != "admin" {
			writeScreenError(w, store.Forbidden(adminOnlyMessage))
			return
		}
		if r.Method != http.MethodGet {
			writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "GET 만 지원해요", "detail": map[string]any{}})
			return
		}
		result, err := s.cfg.Store.EnvironmentAdminList(store.Ctx{Now: now, Via: "ui", Principal: principal})
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
	case "/api/harness-reports":
		if principal.Kind != "admin" {
			writeScreenError(w, store.Forbidden(adminOnlyMessage))
			return
		}
		if r.Method != http.MethodGet {
			writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "GET 만 지원해요", "detail": map[string]any{}})
			return
		}
		status := "pending"
		if values, present := r.URL.Query()["status"]; present {
			status = ""
			if len(values) > 0 {
				status = values[0]
			}
		}
		result, err := s.cfg.Store.HarnessReportList(store.Ctx{Now: now, Via: "ui", Principal: principal}, status, true)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
	case "/api/harness-people":
		if principal.Kind != "admin" {
			writeScreenError(w, store.Forbidden(adminOnlyMessage))
			return
		}
		ctx := store.Ctx{Now: now, Via: "ui", Principal: principal}
		if r.Method == http.MethodGet {
			result, err := s.cfg.Store.HarnessPeopleList(ctx)
			if err != nil {
				writeScreenError(w, err)
				return
			}
			writeJSONResponse(w, http.StatusOK, result)
			return
		}
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		name, ok := body["display_name"].(string)
		if !ok {
			writeScreenError(w, store.InvalidField("display_name", "문자열이어야 해요"))
			return
		}
		result, err := s.cfg.Store.HarnessPersonCreate(ctx, name)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	case "/api/harness-registry":
		if principal.Kind != "admin" {
			writeScreenError(w, store.Forbidden(adminOnlyMessage))
			return
		}
		if r.Method != http.MethodGet {
			writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "GET 만 지원해요", "detail": map[string]any{}})
			return
		}
		result, err := s.cfg.Store.HarnessRegistryList(store.Ctx{Now: now, Via: "ui", Principal: principal}, true)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
	default:
		if rest, ok := strings.CutPrefix(r.URL.Path, "/api/environments/"); ok && strings.HasSuffix(rest, "/update") && strings.Count(rest, "/") == 1 {
			s.handleEnvironmentUpdateUIAPI(w, r, principal, strings.TrimSuffix(rest, "/update"), now)
			return
		}
		if rest, ok := strings.CutPrefix(r.URL.Path, "/api/environments/"); ok && strings.HasSuffix(rest, "/delete") && strings.Count(rest, "/") == 1 {
			s.handleEnvironmentDeleteUIAPI(w, r, principal, strings.TrimSuffix(rest, "/delete"), now)
			return
		}
		if rest, ok := strings.CutPrefix(r.URL.Path, "/api/environments/"); ok && strings.HasSuffix(rest, "/decision") && strings.Count(rest, "/") == 1 {
			s.handleEnvironmentDecisionUIAPI(w, r, principal, strings.TrimSuffix(rest, "/decision"), now)
			return
		}
		if rest, ok := strings.CutPrefix(r.URL.Path, "/api/accounts/"); ok && strings.HasSuffix(rest, "/admin") && strings.Count(rest, "/") == 1 {
			s.handleAccountAdminUIAPI(w, r, principal, strings.TrimSuffix(rest, "/admin"), now)
			return
		}
		if strings.HasPrefix(r.URL.Path, "/api/harness-reports/") {
			s.handleHarnessDecisionUIAPI(w, r, principal, now)
			return
		}
		s.handleProjectUIAPI(w, r, principal, now)
	}
}

const adminOnlyMessage = "허브 관리자(admin 토큰 또는 관리자 계정)만 할 수 있어요"

const (
	screenOwnWriteMessage        = "쓰기는 이 프로젝트의 콜사인 토큰으로만 해요 (화면 공용 토큰은 읽기 · 등록만)"
	screenProjectMismatchMessage = "이 토큰의 프로젝트가 아니에요"
)

func requireScreenOwn(principal *store.Principal, pid string) error {
	if principal == nil || principal.Kind != "callsign" || principal.ProjectID != pid {
		return store.Forbidden(screenOwnWriteMessage)
	}
	return nil
}

func (s *Server) screenScopeRows(principal *store.Principal, pid string) ([]map[string]any, error) {
	if principal != nil && principal.Kind == "callsign" && principal.ProjectID != pid {
		return nil, store.Forbidden(screenProjectMismatchMessage)
	}
	rows, err := s.screenProjects(pid)
	if err != nil {
		return nil, err
	}
	if len(rows) == 0 {
		return nil, store.NotFound("프로젝트가 없어요: " + pid)
	}
	return rows, nil
}

func (s *Server) requireScreenScope(principal *store.Principal, pid string) error {
	_, err := s.screenScopeRows(principal, pid)
	return err
}

func projectMovedError(pid, to string) *store.HubError {
	return &store.HubError{
		Status:  http.StatusGone,
		Code:    "project_moved",
		Message: "이 프로젝트는 다른 허브로 옮겨졌어요: " + to + " — 환경의 허브 주소를 바꾸고(토큰은 그대로) 새 허브에서 hub_setup_plan 으로 .workflow-hub/env · .mcp.json 을 다시 써요",
		Detail:  map[string]any{"project_id": pid, "moved_to": to},
	}
}

type screenAPIRoute struct {
	pattern string
	method  string
	body    bool
}

var screenAPIRoutes = []screenAPIRoute{
	{"/api/session", http.MethodGet, false},
	{"/api/account/{action}", http.MethodPost, false},
	{"/api/projects", http.MethodGet, false},
	{"/api/accounts", http.MethodGet, false},
	{"/api/accounts/{username}/admin", http.MethodPost, true},
	{"/api/environments", http.MethodGet, false},
	{"/api/environments/{environment_id}/decision", http.MethodPost, true},
	{"/api/environments/{environment_id}/update", http.MethodPost, true},
	{"/api/environments/{environment_id}/delete", http.MethodPost, true},
	{"/api/harness-reports", http.MethodGet, false},
	{"/api/harness-reports/{rid}/decision", http.MethodPost, true},
	{"/api/harness-people", http.MethodGet, false},
	{"/api/harness-people", http.MethodPost, true},
	{"/api/harness-registry", http.MethodGet, false},
	{"/api/projects/{pid}", http.MethodGet, false},
	{"/api/projects/{pid}/tasks", http.MethodGet, false},
	{"/api/projects/{pid}/tasks/{tid}", http.MethodGet, false},
	{"/api/projects/{pid}/events", http.MethodGet, false},
	{"/api/projects/{pid}/guide", http.MethodGet, false},
	{"/api/projects/{pid}/guide", http.MethodPost, true},
	{"/api/projects/{pid}/guide/proposals/{gid}", http.MethodPost, true},
	{"/api/projects/{pid}/wiki", http.MethodGet, false},
	{"/api/projects/{pid}/wiki/page", http.MethodGet, false},
	{"/api/projects/{pid}/knowledge/ref", http.MethodGet, false},
	{"/api/projects/{pid}/dcr", http.MethodGet, false},
	{"/api/projects/{pid}/dcr/{did}", http.MethodGet, false},
	{"/api/projects/{pid}/dcr/{did}/decision", http.MethodPost, true},
	{"/api/projects/{pid}/callsigns", http.MethodGet, false},
	{"/api/projects/{pid}/environment-pairing", http.MethodPost, true},
	{"/api/projects/{pid}/callsigns", http.MethodPost, true},
	{"/api/projects/{pid}/callsigns/{cs}", http.MethodGet, false},
	{"/api/projects/{pid}/callsigns/{cs}/approve", http.MethodPost, true},
	{"/api/projects/{pid}/owner", http.MethodPost, true},
	{"/api/projects/{pid}/callsigns/{cs}/delete", http.MethodPost, true},
	{"/api/projects/{pid}/tasks/{tid}/responses", http.MethodPost, true},
	{"/api/projects/{pid}/roadmap", http.MethodGet, false},
	{"/api/projects/{pid}/orchestration", http.MethodGet, false},
	{"/api/projects/{pid}/ideas", http.MethodGet, false},
	{"/api/projects/{pid}/ideas", http.MethodPost, true},
	{"/api/projects/{pid}/ideas/{iid}", http.MethodGet, false},
	{"/api/projects/{pid}/ideas/{iid}", http.MethodPost, true},
	{"/api/projects/{pid}/confirmations", http.MethodGet, false},
	{"/api/projects/{pid}/confirmations/{rid}", http.MethodPost, true},
	{"/api/projects/{pid}/orchestration/halt", http.MethodPost, true},
	{"/api/projects/{pid}/orchestration/lease", http.MethodPost, true},
	{"/api/projects/{pid}/orchestration/approvals/{rid}", http.MethodPost, true},
	{"/api/projects/{pid}/orchestration/messages/{mid}/close", http.MethodPost, true},
	{"/api/projects/{pid}/orchestration/relays/invite", http.MethodPost, true},
	{"/api/projects/{pid}/orchestration/relays/{hid}/revoke", http.MethodPost, true},
}

type screenRouteMatch struct {
	known   bool
	allowed bool
	allow   string
	body    bool
	project bool
}

func screenPatternMatch(pattern, path string) (map[string]string, bool) {
	patternParts := strings.Split(strings.TrimPrefix(pattern, "/"), "/")
	pathParts := strings.Split(strings.TrimPrefix(path, "/"), "/")
	if len(patternParts) != len(pathParts) {
		return nil, false
	}
	params := map[string]string{}
	for i, part := range patternParts {
		if strings.HasPrefix(part, "{") && strings.HasSuffix(part, "}") {
			if pathParts[i] == "" {
				return nil, false
			}
			params[part[1:len(part)-1]] = pathParts[i]
			continue
		}
		if part != pathParts[i] {
			return nil, false
		}
	}
	return params, true
}

func screenAllowHeader(method string) string {
	if method == http.MethodGet {
		return "GET, HEAD"
	}
	return method
}

func matchScreenAPIRoute(path, method string) screenRouteMatch {
	var partial *screenAPIRoute
	for i := range screenAPIRoutes {
		route := &screenAPIRoutes[i]
		params, ok := screenPatternMatch(route.pattern, path)
		if !ok {
			continue
		}
		allowed := method == route.method
		if route.method == http.MethodGet && method == http.MethodHead {
			allowed = true
		}
		if allowed {
			_, project := params["pid"]
			return screenRouteMatch{known: true, allowed: true, allow: screenAllowHeader(route.method), body: route.body, project: project}
		}
		if partial == nil {
			partial = route
		}
	}
	if partial != nil {
		return screenRouteMatch{known: true, allowed: false, allow: screenAllowHeader(partial.method)}
	}
	return screenRouteMatch{}
}

func writeScreenMethodNotAllowed(w http.ResponseWriter, allow string) {
	w.Header().Set("Allow", allow)
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(http.StatusMethodNotAllowed)
	_, _ = io.WriteString(w, "Method Not Allowed")
}

func writeScreenNotFound(w http.ResponseWriter) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(http.StatusNotFound)
	_, _ = io.WriteString(w, "Not Found")
}

func writeScreenInternalServerError(w http.ResponseWriter) {
	// Python's uncaught ValueError 500 is produced outside the endpoint, without screen/hub headers.
	for k := range w.Header() {
		w.Header().Del(k)
	}
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(http.StatusInternalServerError)
	_, _ = io.WriteString(w, "Internal Server Error")
}

func screenTrailingSlashTarget(path string) (string, bool) {
	if path == "/" || !strings.HasSuffix(path, "/") {
		return "", false
	}
	target := strings.TrimRight(path, "/")
	if target == "" {
		return "", false
	}
	for i := range screenAPIRoutes {
		if _, ok := screenPatternMatch(screenAPIRoutes[i].pattern, target); ok {
			return target, true
		}
	}
	return "", false
}

func writeScreenRedirect(w http.ResponseWriter, r *http.Request, targetPath string) {
	location := requestBaseURL(r) + (&url.URL{Path: targetPath}).EscapedPath()
	if r.URL.RawQuery != "" {
		location += "?" + r.URL.RawQuery
	}
	w.Header().Set("Location", location)
	w.Header().Set("Content-Length", "0")
	w.WriteHeader(http.StatusTemporaryRedirect)
}

type screenHeadWriter struct {
	http.ResponseWriter
	status      int
	wroteHeader bool
	body        bytes.Buffer
}

func (w *screenHeadWriter) WriteHeader(status int) {
	if !w.wroteHeader {
		w.status = status
		w.wroteHeader = true
	}
}

func (w *screenHeadWriter) Write(p []byte) (int, error) {
	if !w.wroteHeader {
		w.WriteHeader(http.StatusOK)
	}
	return w.body.Write(p)
}

func (w *screenHeadWriter) finish() {
	if !w.wroteHeader {
		w.status = http.StatusOK
	}
	w.ResponseWriter.Header().Set("Content-Length", strconv.Itoa(w.body.Len()))
	w.ResponseWriter.WriteHeader(w.status)
}

func (s *Server) handleEnvironmentUpdateUIAPI(w http.ResponseWriter, r *http.Request, principal *store.Principal, environmentID string, now time.Time) {
	if principal.Kind != "admin" {
		writeScreenError(w, store.Forbidden(adminOnlyMessage))
		return
	}
	if r.Method != http.MethodPost {
		writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "POST 만 지원해요", "detail": map[string]any{}})
		return
	}
	body, err := readScreenJSON(r)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	name, nameOK := body["name"].(string)
	host, hostOK := body["host_label"].(string)
	client, clientOK := body["client_label"].(string)
	versionRaw, versionOK := body["expected_version"].(json.Number)
	version, parseErr := versionRaw.Int64()
	if !nameOK || !hostOK || !clientOK || !versionOK || parseErr != nil || version < 1 {
		writeScreenError(w, store.InvalidField("environment", "이름, 호스트, 클라이언트와 현재 버전이 필요해요"))
		return
	}
	result, err := s.cfg.Store.UpdateEnvironmentAdminMetadata(store.Ctx{Now: now, Via: "ui", Principal: principal},
		environmentID, name, host, client, int(version))
	if err != nil {
		writeScreenError(w, err)
		return
	}
	writeJSONResponse(w, http.StatusOK, result)
}

func (s *Server) handleEnvironmentDeleteUIAPI(w http.ResponseWriter, r *http.Request, principal *store.Principal, environmentID string, now time.Time) {
	if principal.Kind != "admin" {
		writeScreenError(w, store.Forbidden(adminOnlyMessage))
		return
	}
	if r.Method != http.MethodPost {
		writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "POST 만 지원해요", "detail": map[string]any{}})
		return
	}
	body, err := readScreenJSON(r)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	confirm, confirmOK := body["confirm"].(string)
	versionRaw, versionOK := body["expected_version"].(json.Number)
	version, parseErr := versionRaw.Int64()
	if !confirmOK || confirm != environmentID || !versionOK || parseErr != nil || version < 1 {
		writeScreenError(w, store.InvalidField("confirm", "환경 ID 확인과 현재 버전이 필요해요"))
		return
	}
	result, err := s.cfg.Store.DeleteEnvironmentAdmin(store.Ctx{Now: now, Via: "ui", Principal: principal}, environmentID, int(version))
	if err != nil {
		writeScreenError(w, err)
		return
	}
	writeJSONResponse(w, http.StatusOK, result)
}

func (s *Server) handleEnvironmentDecisionUIAPI(w http.ResponseWriter, r *http.Request, principal *store.Principal, environmentID string, now time.Time) {
	if principal.Kind != "admin" {
		writeScreenError(w, store.Forbidden(adminOnlyMessage))
		return
	}
	if r.Method != http.MethodPost {
		writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "POST 만 지원해요", "detail": map[string]any{}})
		return
	}
	body, err := readScreenJSON(r)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	decision, ok := body["decision"].(string)
	if !ok {
		writeScreenError(w, store.InvalidField("decision", "approve"))
		return
	}
	result, err := s.cfg.Store.DecideEnvironmentApproval(store.Ctx{Now: now, Via: "ui", Principal: principal}, environmentID, decision)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	writeJSONResponse(w, http.StatusOK, result)
}

// sessionAccount is the logged-in account behind the browser's session cookie (nil when there is none).
func (s *Server) sessionAccount(r *http.Request, now time.Time) (*store.HubAccount, error) {
	cookie, err := r.Cookie("workflow_hub_session")
	if err != nil {
		return nil, nil
	}
	return s.cfg.Store.AccountBySession(cookie.Value, now)
}

func (s *Server) systemAdminPrincipal(r *http.Request, now time.Time, principal *store.Principal) (*store.Principal, error) {
	if principal != nil && principal.Kind == "admin" {
		return principal, nil
	}
	account, err := s.sessionAccount(r, now)
	if err != nil || account == nil || !account.IsAdmin {
		return nil, err
	}
	return &store.Principal{Kind: "admin", Name: account.DisplayName, AuthMode: "account",
		AccountName: account.Username, AccountLabel: account.DisplayName}, nil
}

func (s *Server) handleAccountAdminUIAPI(w http.ResponseWriter, r *http.Request, principal *store.Principal, username string, now time.Time) {
	if principal.Kind != "admin" {
		writeScreenError(w, store.Forbidden(adminOnlyMessage))
		return
	}
	if r.Method != http.MethodPost {
		writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "POST 만 지원해요", "detail": map[string]any{}})
		return
	}
	body, err := readScreenJSON(r)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	admin, ok := body["admin"].(bool)
	if !ok {
		writeScreenError(w, store.InvalidField("admin", "true · false"))
		return
	}
	actor := "admin:" + principal.Name
	if principal.AuthMode == "account" {
		actor = "account:" + principal.AccountName
	}
	if decoded, err := url.PathUnescape(username); err == nil {
		username = decoded
	}
	result, err := s.cfg.Store.AccountSetAdmin(username, admin, now, actor)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	writeJSONResponse(w, http.StatusOK, result)
}

func (s *Server) handleHarnessDecisionUIAPI(w http.ResponseWriter, r *http.Request, principal *store.Principal, now time.Time) {
	if principal.Kind != "admin" {
		writeScreenError(w, store.Forbidden(adminOnlyMessage))
		return
	}
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/api/harness-reports/"), "/")
	if len(parts) != 2 || parts[0] == "" || parts[1] != "decision" || r.Method != http.MethodPost {
		writeJSONResponse(w, http.StatusNotFound, map[string]any{"error_code": "not_found", "message": "없는 하네스 화면 API", "detail": map[string]any{}})
		return
	}
	reportID, err := url.PathUnescape(parts[0])
	if err != nil || reportID == "" {
		writeScreenError(w, store.InvalidField("report_id", "경로 인코딩"))
		return
	}
	body, err := readScreenJSON(r)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	decision, ok := body["decision"].(string)
	if !ok {
		writeScreenError(w, store.InvalidField("decision", "문자열이어야 해요"))
		return
	}
	note, _ := body["note"].(string)
	ownerIDs := []string{}
	if raw, exists := body["owner_ids"]; exists {
		values, ok := raw.([]any)
		if !ok {
			writeScreenError(w, store.InvalidField("owner_ids", "문자열 목록이어야 해요"))
			return
		}
		for _, value := range values {
			id, ok := value.(string)
			if !ok {
				writeScreenError(w, store.InvalidField("owner_ids", "문자열 목록이어야 해요"))
				return
			}
			ownerIDs = append(ownerIDs, id)
		}
	}
	result, err := s.cfg.Store.HarnessReportDecide(store.Ctx{Now: now, Via: "ui", Principal: principal}, reportID, decision, note, ownerIDs, body["setup_profile"])
	if err != nil {
		writeScreenError(w, err)
		return
	}
	writeJSONResponse(w, http.StatusOK, result)
}

func (s *Server) handleProjectUIAPI(w http.ResponseWriter, r *http.Request, principal *store.Principal, now time.Time) {
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/api/"), "/")
	if len(parts) < 2 || parts[0] != "projects" || parts[1] == "" {
		writeJSONResponse(w, http.StatusNotFound, map[string]any{"error_code": "not_found", "message": "없는 화면 API", "detail": map[string]any{}})
		return
	}
	pid, err := url.PathUnescape(parts[1])
	if err != nil || pid == "" {
		writeScreenError(w, store.InvalidField("project_id", "경로 인코딩"))
		return
	}
	moved, err := s.cfg.Store.ProjectMoved(pid)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	if moved != "" {
		writeScreenError(w, projectMovedError(pid, moved))
		return
	}
	viewer := &store.Principal{Kind: "viewer", ProjectID: pid, Callsign: principal.Callsign, CallsignKind: principal.CallsignKind, HumanApproved: principal.HumanApproved, Role: principal.Role, Name: principal.Name}
	ctx := store.Ctx{Now: now, Via: "ui", Principal: viewer, PublicURL: s.cfg.PublicURL}
	requireRead := func() bool {
		if scopeErr := s.requireScreenScope(principal, pid); scopeErr != nil {
			writeScreenError(w, scopeErr)
			return false
		}
		return true
	}
	if len(parts) == 3 && parts[2] == "environment-pairing" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if principal.Kind != "callsign" || principal.ProjectID != pid {
			writeScreenError(w, store.Forbidden("해당 프로젝트 owner 콜사인으로 연결해야 해요"))
			return
		}
		callsign, ok := body["callsign"].(string)
		if !ok || callsign == "" {
			writeScreenError(w, store.InvalidField("callsign", "콜사인이 필요해요"))
			return
		}
		ttl := 900
		if raw, present := body["ttl_s"]; present {
			n, isNumber := raw.(json.Number)
			value, parseErr := strconv.Atoi(n.String())
			if !isNumber || parseErr != nil {
				writeScreenError(w, store.InvalidField("ttl_s", "정수여야 해요"))
				return
			}
			ttl = value
		}
		result, err := s.cfg.Store.CreateEnvironmentPairing(store.Ctx{Now: now, Via: "ui", Principal: principal}, callsign, ttl)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if (len(parts) == 3 || len(parts) == 4) && parts[2] == "ideas" {
		if r.Method == http.MethodGet && !requireRead() {
			return
		}
		result, err := s.screenIdeas(r, parts, ctx, store.Ctx{Now: now, Via: "ui", Principal: principal})
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "confirmations" && r.Method == http.MethodGet {
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.cfg.Store.ConfirmationList(store.Ctx{Now: now, Via: "ui", Principal: principal, PublicURL: s.cfg.PublicURL})
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "confirmations" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		note, _ := body["note"].(string)
		if _, present := body["note"]; present {
			if _, ok := body["note"].(string); !ok {
				writeScreenError(w, store.InvalidField("note", "문자열"))
				return
			}
		}
		decision, ok := body["decision"].(string)
		if !ok {
			writeScreenError(w, store.InvalidField("decision", "approve · reject"))
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.cfg.Store.ConfirmationDecide(store.Ctx{Now: now, Via: "ui", Principal: principal, PublicURL: s.cfg.PublicURL}, parts[3], decision, note)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 2 && r.Method == http.MethodGet {
		projectRows, err := s.screenScopeRows(principal, pid)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		account, err := s.sessionAccount(r, now)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.screenProjectSummary(pid, projectRows[0], ctx, principal, account)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "tasks" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		limitBig, parseErr := queryBigIntValue(r, "limit", 25)
		if parseErr != nil {
			writeScreenError(w, store.InvalidField("limit", "limit · offset 는 정수여야 해요"))
			return
		}
		offsetBig, parseErr := queryBigIntValue(r, "offset", 0)
		if parseErr != nil {
			writeScreenError(w, store.InvalidField("limit", "limit · offset 는 정수여야 해요"))
			return
		}
		limit, limitOK := screenBoundedInt(limitBig, 1, 100)
		if !limitOK {
			writeScreenError(w, store.InvalidField("limit", "1~100"))
			return
		}
		offset, offsetOK := screenBoundedInt(offsetBig, 0, 1_000_000)
		if !offsetOK {
			writeScreenError(w, store.InvalidField("offset", "0~1000000"))
			return
		}
		filters := map[string]string{}
		for _, key := range []string{"status", "roadmap", "milestone", "wbs", "category_level_1", "category_level_2", "category_level_3"} {
			filters[key] = r.URL.Query().Get(key)
		}
		result, err := s.cfg.Store.TaskListPage(ctx, filters, limit, offset)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "tasks" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := s.screenTask(pid, parts[3], ctx)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 5 && parts[2] == "tasks" && parts[4] == "responses" && r.Method == http.MethodPost {
		if principal.Kind != "callsign" {
			writeScreenError(w, store.Forbidden("결정 답은 콜사인 토큰으로만 써요 (화면 공용 토큰은 읽기 · 등록만)"))
			return
		}
		if principal.ProjectID != pid {
			writeScreenError(w, store.Forbidden("이 토큰의 프로젝트가 아니에요"))
			return
		}
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.screenPlanResponse(pid, parts[3], body, principal, now)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "callsigns" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := s.screenCallsignBoard(pid)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "callsigns" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := s.screenCallsign(pid, parts[3], ctx)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "owner" && r.Method == http.MethodPost {
		adminPrincipal, err := s.systemAdminPrincipal(r, now, principal)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if adminPrincipal == nil {
			writeScreenError(w, store.Forbidden(adminOnlyMessage))
			return
		}
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		callsign, ok := body["callsign"].(string)
		if !ok || callsign == "" {
			writeScreenError(w, store.InvalidField("callsign", "콜사인이 필요해요"))
			return
		}
		versionRaw, ok := body["expected_version"].(json.Number)
		version64, parseErr := versionRaw.Int64()
		if !ok || parseErr != nil || version64 < 0 {
			writeScreenError(w, store.InvalidField("expected_version", "0 이상의 정수여야 해요"))
			return
		}
		result, err := s.cfg.Store.TransferProjectOwner(store.Ctx{Now: now, Via: "ui", Principal: adminPrincipal}, pid, callsign, int(version64))
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "callsigns" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if err := s.requireScreenScope(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		callsign, ok1 := body["callsign"].(string)
		kind, ok2 := body["kind"].(string)
		label, ok3 := body["label"].(string)
		if _, exists := body["callsign"]; exists && !ok1 {
			writeScreenError(w, store.InvalidField("callsign", "문자열이어야 해요"))
			return
		}
		if _, exists := body["kind"]; exists && !ok2 {
			writeScreenError(w, store.InvalidField("kind", "문자열이어야 해요"))
			return
		}
		if _, exists := body["label"]; exists && !ok3 {
			writeScreenError(w, store.InvalidField("label", "문자열이어야 해요"))
			return
		}
		ctxWrite := store.Ctx{Now: now, Via: "ui", Principal: principal, PublicURL: s.cfg.PublicURL}
		result, err := s.cfg.Store.RegisterCallsign(ctxWrite, pid, callsign, kind, label, "browser")
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 5 && parts[2] == "callsigns" && parts[4] == "delete" && r.Method == http.MethodPost {
		adminPrincipal, err := s.systemAdminPrincipal(r, now, principal)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if adminPrincipal == nil {
			writeScreenError(w, store.Forbidden("콜사인 삭제는 허브 관리자만 해요"))
			return
		}
		if err := s.requireScreenScope(adminPrincipal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		confirm, _ := body["confirm"].(string)
		result, err := s.cfg.Store.DeleteCallsign(store.Ctx{Now: now, Via: "ui", Principal: adminPrincipal}, pid, parts[3], confirm)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 5 && parts[2] == "callsigns" && parts[4] == "approve" && r.Method == http.MethodPost {
		adminPrincipal, err := s.systemAdminPrincipal(r, now, principal)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if adminPrincipal == nil && (principal.Kind != "callsign" || principal.ProjectID != pid) {
			writeScreenError(w, store.Forbidden("승인은 이 프로젝트의 소유자 콜사인 토큰으로만 해요"))
			return
		}
		if _, err := readScreenJSON(r); err != nil {
			writeScreenError(w, err)
			return
		}
		ctxWrite := store.Ctx{Now: now, Via: "ui", Principal: principal}
		var result map[string]any
		if adminPrincipal != nil {
			ctxWrite.Principal = adminPrincipal
			result, err = s.cfg.Store.AdminApproveCallsign(ctxWrite, pid, parts[3])
		} else {
			result, err = s.cfg.Store.ApproveCallsign(ctxWrite, parts[3])
		}
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "events" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		afterSeqBig, parseErr := queryBigIntValue(r, "after_seq", 0)
		if parseErr != nil {
			writeScreenInternalServerError(w)
			return
		}
		limitBig, parseErr := queryBigIntValue(r, "limit", 200)
		if parseErr != nil {
			writeScreenInternalServerError(w)
			return
		}
		limit, limitOK := screenBoundedInt(limitBig, 1, 1000)
		if !limitOK {
			writeScreenError(w, store.InvalidField("limit", "1~1000"))
			return
		}
		afterSeq, ok := screenPlatformInt(afterSeqBig)
		if !ok {
			writeScreenInternalServerError(w)
			return
		}
		args := map[string]any{"limit": limit, "after_seq": afterSeq}
		for _, key := range []string{"target_kind", "target_id"} {
			if value := r.URL.Query().Get(key); value != "" {
				args[key] = value
			}
		}
		result, err := s.cfg.Store.Events(ctx, stringArg(args, "target_kind"), stringArg(args, "target_id"), args["after_seq"].(int), args["limit"].(int))
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "guide" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := s.screenGuide(pid, principal)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "guide" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		baseValue, ok := body["base_version"].(json.Number)
		base, parseErr := strconv.Atoi(baseValue.String())
		if !ok || parseErr != nil {
			writeScreenError(w, store.InvalidField("base_version", "정수"))
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		text := ""
		if value, present := body["body"]; present {
			var valid bool
			text, valid = value.(string)
			if !valid {
				writeScreenError(w, store.InvalidField("body", "문자열"))
				return
			}
		}
		note := ""
		if value, present := body["note"]; present {
			var valid bool
			note, valid = value.(string)
			if !valid {
				writeScreenError(w, store.InvalidField("note", "문자열"))
				return
			}
		}
		result, err := s.cfg.Store.GuidePropose(store.Ctx{Now: now, Via: "ui", Principal: principal}, base, text, note)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 5 && parts[2] == "guide" && parts[3] == "proposals" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		approve, ok := body["approve"].(bool)
		if !ok {
			writeScreenError(w, store.InvalidField("approve", "true · false"))
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.cfg.Store.GuideDecide(store.Ctx{Now: now, Via: "ui", Principal: principal}, parts[4], approve)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "roadmap" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := (&tools.JudgeBridge{Store: s.cfg.Store}).RoadmapState(ctx)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if result["roadmap_state"] == nil && result["reason"] == nil {
			result["reason"] = "로드맵이 없다 (index.md 없음)"
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "orchestration" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := s.screenOrchestration(pid, principal, now, r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "orchestration" && parts[3] == "halt" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		on, ok := body["on"].(bool)
		if !ok {
			writeScreenError(w, store.InvalidField("on", "true · false"))
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.cfg.Store.OrchHalt(store.Ctx{Now: now, Via: "ui", Principal: principal}, on)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "orchestration" && parts[3] == "lease" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		action, _ := body["action"].(string)
		session, _ := body["session"].(string)
		callsign, _ := body["callsign"].(string)
		ctxWrite := store.Ctx{Now: now, Via: "ui", Principal: principal}
		var result map[string]any
		switch action {
		case "declare":
			result, err = s.cfg.Store.OrchDeclare(ctxWrite, session, callsign)
		case "transfer":
			result, err = s.cfg.Store.OrchTransfer(ctxWrite, session, callsign)
		case "release":
			if _, err = store.NeedOwner(ctxWrite); err == nil {
				result, err = s.cfg.Store.OrchRelease(ctxWrite, "")
			}
		default:
			err = store.InvalidField("action", "declare · transfer · release 중 하나")
		}
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 5 && parts[2] == "orchestration" && parts[3] == "approvals" && r.Method == http.MethodPost {
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		decision, _ := body["decision"].(string)
		note, _ := body["note"].(string)
		if _, present := body["note"]; present {
			if _, ok := body["note"].(string); !ok {
				writeScreenError(w, store.InvalidField("note", "문자열"))
				return
			}
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.cfg.Store.ApprovalDecide(store.Ctx{Now: now, Via: "ui", Principal: principal}, parts[4], decision, note)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 6 && parts[2] == "orchestration" && parts[3] == "messages" && parts[5] == "close" && r.Method == http.MethodPost {
		if _, err := readScreenJSON(r); err != nil {
			writeScreenError(w, err)
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.cfg.Store.CloseMessage(store.Ctx{Now: now, Via: "ui", Principal: principal}, parts[4])
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 5 && parts[2] == "orchestration" && parts[3] == "relays" && parts[4] == "invite" && r.Method == http.MethodPost {
		if _, err := readScreenJSON(r); err != nil {
			writeScreenError(w, err)
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		ctxWrite := store.Ctx{Now: now, Via: "ui", Principal: principal, PublicURL: requestBaseURL(r)}
		result, err := s.cfg.Store.RelayInvite(ctxWrite)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 6 && parts[2] == "orchestration" && parts[3] == "relays" && parts[5] == "revoke" && r.Method == http.MethodPost {
		if _, err := readScreenJSON(r); err != nil {
			writeScreenError(w, err)
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		result, err := s.cfg.Store.RelayRevoke(store.Ctx{Now: now, Via: "ui", Principal: principal}, parts[4])
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "wiki" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		query := r.URL.Query()
		if rawQ := query.Get("q"); pytext.Strip(rawQ) != "" {
			limitBig, parseErr := queryBigIntValue(r, "limit", 50)
			if parseErr != nil {
				writeScreenInternalServerError(w)
				return
			}
			limit := screenClampedInt(limitBig, 1, 100)
			result, err := s.cfg.Store.KnowledgeSearch(ctx, rawQ, limit, nil, nil, nil, nil)
			if err != nil {
				writeScreenError(w, err)
				return
			}
			writeJSONResponse(w, http.StatusOK, result)
			return
		}
		result, err := s.cfg.Store.WikiListOf(pid, query.Get("prefix"))
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "knowledge" && parts[3] == "ref" && r.Method == http.MethodGet {
		ref := r.URL.Query().Get("ref")
		if ref == "" {
			writeScreenError(w, store.InvalidField("ref", "필수"))
			return
		}
		if !requireRead() {
			return
		}
		result, err := s.cfg.Store.KnowledgeGet(ctx, ref)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 3 && parts[2] == "dcr" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := s.cfg.Store.DCRList(ctx, r.URL.Query().Get("status"))
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 5 && parts[2] == "dcr" && parts[4] == "decision" && r.Method == http.MethodPost {
		// DCR 승인 · 거절 — hub_dcr_decide 와 같은 함수 (소유자만, 판단 근거 필수, 낡은 판 409).
		body, err := readScreenJSON(r)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		expectedValue, ok := body["expected_version"].(json.Number)
		expected, parseErr := strconv.Atoi(expectedValue.String())
		if !ok || parseErr != nil {
			writeScreenError(w, store.InvalidField("expected_version", "정수"))
			return
		}
		if err := requireScreenOwn(principal, pid); err != nil {
			writeScreenError(w, err)
			return
		}
		decision, _ := body["decision"].(string)
		rationale, _ := body["rationale"].(string)
		result, err := s.cfg.Store.DCRDecide(store.Ctx{Now: now, Via: "ui", Principal: principal}, parts[3], expected, decision, rationale, "")
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "dcr" && r.Method == http.MethodGet {
		if !requireRead() {
			return
		}
		result, err := s.cfg.Store.DCRGet(ctx, parts[3])
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	if len(parts) == 4 && parts[2] == "wiki" && parts[3] == "page" && r.Method == http.MethodGet {
		path := r.URL.Query().Get("path")
		if path == "" {
			writeScreenError(w, store.InvalidField("path", "필수"))
			return
		}
		if !requireRead() {
			return
		}
		result, err := s.screenWikiPage(pid, path)
		if err != nil {
			writeScreenError(w, err)
			return
		}
		writeJSONResponse(w, http.StatusOK, result)
		return
	}
	writeJSONResponse(w, http.StatusNotFound, map[string]any{"error_code": "not_found", "message": "없는 화면 API", "detail": map[string]any{}})
}

func (s *Server) screenPlanResponse(pid, taskID string, body map[string]any, principal *store.Principal, now time.Time) (map[string]any, error) {
	ctx := store.Ctx{Now: now, Via: "ui", Principal: principal, ClientVersion: "hub-ui"}
	taskResult, err := s.cfg.Store.TaskGet(store.Ctx{Now: now, Via: "ui", Principal: &store.Principal{Kind: "viewer", ProjectID: pid}}, taskID)
	if err != nil {
		return nil, err
	}
	task := taskResult["task"].(map[string]any)
	fields, _ := task["fields"].(map[string]any)
	lines, _ := tools.TaskLines(stringArg(task, "plan_md"), fields)
	plan := judge.ParsePlan(lines)
	if body["plan_digest"] != judge.PlanDigest(plan) {
		return nil, &store.HubError{Status: 409, Code: "version_conflict", Message: "계획이 바뀌었어요 — 다시 열어라", Detail: map[string]any{"current_digest": judge.PlanDigest(plan)}}
	}
	values, valuesOK := body["values"].(map[string]any)
	opened, openedOK := body["opened"].(map[string]any)
	comments, commentsOK := body["comments"].(map[string]any)
	for key, ok := range map[string]bool{"values": valuesOK, "opened": openedOK, "comments": commentsOK} {
		if _, present := body[key]; present && !ok {
			return nil, store.InvalidField(key, "객체여야 해요")
		}
	}
	if values == nil {
		values = map[string]any{}
	}
	if opened == nil {
		opened = map[string]any{}
	}
	if comments == nil {
		comments = map[string]any{}
	}
	status, err := (&tools.JudgeBridge{Store: s.cfg.Store}).PlanStatus(store.Ctx{Now: now, Via: "ui", Principal: &store.Principal{Kind: "viewer", ProjectID: pid}}, taskID)
	if err != nil {
		return nil, err
	}
	openSet := map[string]bool{}
	for _, id := range status["open_decisions"].([]string) {
		openSet[id] = true
	}
	var out strings.Builder
	out.WriteString("---\nformat: workflow-kit-plan-response/1\ntask: " + taskID + "\nplan_digest: " + judge.PlanDigest(plan) + "\nresponder: " + principal.Callsign + "\nrole: approver\nreceived_at: " + now.UTC().Format("2006-01-02T15:04:05-07:00") + "\nclient: hub-ui\n---\n\n## Decisions\n\n")
	for _, d := range plan.Decisions {
		value := d.Default
		flag := "no"
		if openSet[d.ID] {
			v, ok := values[d.ID].(string)
			valid := false
			for _, opt := range d.Options {
				if len(opt) > 0 && opt[0] == v {
					valid = true
				}
			}
			if !ok || !valid {
				return nil, store.InvalidField("values."+d.ID, "선택지 가운데 하나")
			}
			value = v
			if opened[d.ID] == true {
				flag = "yes"
			}
		}
		out.WriteString("- " + d.ID + " [" + d.ClaimID + "] value: " + value + " | default: " + d.Default + " | opened: " + flag + "\n")
	}
	allowed := map[string]bool{"-": true}
	for _, c := range plan.Claims {
		allowed[c.ID] = true
	}
	for _, d := range plan.Decisions {
		allowed[d.ID] = true
	}
	keys := make([]string, 0, len(comments))
	for k := range comments {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	validComments := []string{}
	for _, key := range keys {
		txt, ok := comments[key].(string)
		if !ok {
			return nil, store.InvalidField("comments."+key, "문자열")
		}
		txt = strings.ReplaceAll(strings.ReplaceAll(txt, "\r\n", "\n"), "\r", "\n")
		if pytext.Strip(txt) == "" {
			continue
		}
		if !allowed[key] {
			return nil, store.InvalidField("comments."+key, "계획에 없는 대상")
		}
		for _, r := range txt {
			if (r < 0x20 && r != '\n' && r != '\t') || r == 0x7f {
				return nil, store.InvalidField("comments."+key, "제어 문자")
			}
		}
		validComments = append(validComments, key+"\x00"+txt)
	}
	if len(validComments) > 20 {
		return nil, store.InvalidField("comments", "최대 20개")
	}
	if len(validComments) > 0 {
		out.WriteString("\n## Comments\n\n")
		for _, item := range validComments {
			p := strings.SplitN(item, "\x00", 2)
			out.WriteString("- [" + p[0] + "]\n")
			for _, line := range strings.Split(p[1], "\n") {
				out.WriteString("  > " + line + "\n")
			}
		}
	}
	return (&tools.JudgeBridge{Store: s.cfg.Store}).PlanRespond(ctx, taskID, out.String())
}

func (s *Server) screenCallsign(pid, callsign string, ctx store.Ctx) (map[string]any, error) {
	board, err := s.screenCallsignBoard(pid)
	if err != nil {
		return nil, err
	}
	for _, item := range board["callsigns"].([]map[string]any) {
		if item["id"] == callsign {
			handoff := any(nil)
			version := 0
			var sections string
			var updated string
			var revoked sql.NullString
			if e := s.cfg.Store.DB().QueryRow("SELECT revoked_at FROM callsign WHERE project_id=? AND id=?", pid, callsign).Scan(&revoked); e == sql.ErrNoRows {
				return nil, store.NotFound("콜사인이 없어요: " + callsign)
			} else if e != nil {
				return nil, e
			}
			err := s.cfg.Store.DB().QueryRow("SELECT sections_json,version,updated_at FROM handoff WHERE project_id=? AND callsign=?", pid, callsign).Scan(&sections, &version, &updated)
			if err != nil && err != sql.ErrNoRows {
				return nil, err
			}
			if err == nil {
				var parsed map[string]any
				if e := json.Unmarshal([]byte(sections), &parsed); e != nil {
					return nil, e
				}
				handoff = map[string]any{"callsign": callsign, "handoff": parsed, "version": version, "updated_at": updated, "archived": revoked.Valid}
			} else {
				handoff = map[string]any{"callsign": callsign, "handoff": nil, "version": 0, "archived": revoked.Valid}
			}
			return map[string]any{"guide_current": board["guide_current"], "callsign": item, "handoff": handoff}, nil
		}
	}
	return nil, store.NotFound("콜사인이 없어요: " + callsign)
}

func (s *Server) screenGuide(pid string, principal *store.Principal) (map[string]any, error) {
	db := s.cfg.Store.DB()
	var version int
	var body string
	if err := db.QueryRow("SELECT version,body_md FROM guide WHERE project_id=? ORDER BY version DESC LIMIT 1", pid).Scan(&version, &body); err != nil && err != sql.ErrNoRows {
		return nil, err
	}
	history := []map[string]any{}
	rows, err := db.Query("SELECT version,updated_by,updated_at,length(body_md) FROM guide WHERE project_id=? ORDER BY version DESC", pid)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var v, size int
		var by, at string
		if err := rows.Scan(&v, &by, &at, &size); err != nil {
			rows.Close()
			return nil, err
		}
		history = append(history, map[string]any{"version": v, "updated_by": by, "updated_at": at, "size": size})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	bodies := map[int]string{}
	gr, err := db.Query("SELECT version,body_md FROM guide WHERE project_id=?", pid)
	if err != nil {
		return nil, err
	}
	defer gr.Close()
	for gr.Next() {
		var v int
		var text string
		if err := gr.Scan(&v, &text); err != nil {
			return nil, err
		}
		bodies[v] = text
	}
	if err := gr.Err(); err != nil {
		return nil, err
	}
	proposals := []map[string]any{}
	pr, err := db.Query("SELECT id,base_version,body_md,note,proposed_by,proposed_at,status,decided_by,decided_at,applied_version FROM guide_proposal WHERE project_id=? ORDER BY proposed_at DESC,id DESC LIMIT 100", pid)
	if err != nil {
		return nil, err
	}
	for pr.Next() {
		var id, proposalBody, note, by, at, status string
		var base int
		var decided, decidedAt sql.NullString
		var applied sql.NullInt64
		if err := pr.Scan(&id, &base, &proposalBody, &note, &by, &at, &status, &decided, &decidedAt, &applied); err != nil {
			pr.Close()
			return nil, err
		}
		item := map[string]any{"id": id, "base_version": base, "body_md": proposalBody, "note": note, "proposed_by": by, "proposed_at": at, "status": status, "decided_by": nil, "decided_at": nil, "applied_version": nil, "diff": tools.UnifiedDiff(bodies[base], proposalBody, "v"+strconv.Itoa(base), id), "stale": status == "open" && base != version}
		if decided.Valid {
			item["decided_by"] = decided.String
		}
		if decidedAt.Valid {
			item["decided_at"] = decidedAt.String
		}
		if applied.Valid {
			item["applied_version"] = applied.Int64
		}
		proposals = append(proposals, item)
	}
	if err := pr.Err(); err != nil {
		pr.Close()
		return nil, err
	}
	pr.Close()
	guideVersion := tools.KitVersion + "+p" + strconv.Itoa(version)
	canAnswer := principal.Kind == "callsign" && principal.CallsignKind == "human" && principal.HumanApproved && principal.ProjectID == pid
	return map[string]any{"version": version, "guide_version": guideVersion, "body": body, "history": history, "proposals": proposals, "can_decide": canAnswer, "can_propose": principal.Kind == "callsign" && principal.ProjectID == pid}, nil
}

func (s *Server) screenWikiPage(pid, p string) (map[string]any, error) {
	if p == "" {
		return nil, store.InvalidField("path", "필수")
	}
	return s.cfg.Store.WikiPageOf(pid, p)
}

func readScreenJSONRaw(r *http.Request) ([]byte, error) {
	contentType := strings.ToLower(pytext.Strip(strings.Split(r.Header.Get("Content-Type"), ";")[0]))
	if contentType != "application/json" {
		return nil, &store.HubError{Status: http.StatusUnsupportedMediaType, Code: "unsupported_media_type", Message: "본문은 application/json 이어야 해요"}
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, MaxBody+1))
	if err != nil {
		return nil, err
	}
	if len(raw) > MaxBody {
		return nil, &store.HubError{Status: http.StatusRequestEntityTooLarge, Code: "payload_too_large", Message: fmt.Sprintf("본문 상한 %d 바이트", MaxBody)}
	}
	return raw, nil
}

// decodeScreenJSON reports the parsed object, or whether the body was invalid JSON syntax
// (as opposed to valid JSON that is not an object, which callers report with a different message).
func decodeScreenJSON(raw []byte) (map[string]any, bool, bool) {
	if !utf8.Valid(raw) {
		return nil, false, true
	}
	if len(pytext.Strip(string(raw))) == 0 {
		return map[string]any{}, true, false
	}
	var decoded any
	dec := json.NewDecoder(strings.NewReader(string(raw)))
	dec.UseNumber()
	if err := dec.Decode(&decoded); err != nil {
		return nil, false, true
	}
	var extra any
	if err := dec.Decode(&extra); err != io.EOF {
		return nil, false, true
	}
	body, ok := decoded.(map[string]any)
	if !ok {
		return nil, false, false
	}
	return body, true, false
}

func parseScreenJSON(raw []byte) (map[string]any, error) {
	body, ok, syntax := decodeScreenJSON(raw)
	if ok {
		return body, nil
	}
	if syntax {
		return nil, &store.HubError{Status: http.StatusBadRequest, Code: "invalid_json", Message: "본문이 올바른 JSON이 아니에요"}
	}
	return nil, &store.HubError{Status: http.StatusBadRequest, Code: "invalid_json", Message: "본문은 JSON 객체예요"}
}

func prevalidateScreenJSONBody(r *http.Request) error {
	raw, err := readScreenJSONRaw(r)
	if err != nil {
		return err
	}
	r.Body = io.NopCloser(bytes.NewReader(raw))
	_, ok, syntax := decodeScreenJSON(raw)
	if ok {
		return nil
	}
	if syntax {
		return &store.HubError{Status: http.StatusBadRequest, Code: "invalid_json", Message: "본문이 JSON 이 아니에요"}
	}
	return &store.HubError{Status: http.StatusBadRequest, Code: "invalid_json", Message: "본문은 JSON 객체예요"}
}

func readScreenJSON(r *http.Request) (map[string]any, error) {
	raw, err := readScreenJSONRaw(r)
	if err != nil {
		return nil, err
	}
	return parseScreenJSON(raw)
}

func (s *Server) screenTask(projectID, taskID string, ctx store.Ctx) (map[string]any, error) {
	ctx.Principal = &store.Principal{Kind: "viewer", ProjectID: projectID}
	taskResult, err := s.cfg.Store.TaskGet(ctx, taskID)
	if err != nil {
		return nil, err
	}
	task, ok := taskResult["task"].(map[string]any)
	if !ok {
		return nil, store.NotFound("task 가 없어요: " + taskID)
	}
	planMD, _ := task["plan_md"].(string)
	fields, _ := task["fields"].(map[string]any)
	lines, _ := tools.TaskLines(planMD, fields)
	plan := judge.ParsePlan(lines)
	status, err := (&tools.JudgeBridge{Store: s.cfg.Store}).PlanStatus(ctx, taskID)
	if err != nil {
		return nil, err
	}
	states, _ := status["states"].(map[string]string)
	if states == nil {
		states = map[string]string{}
	}
	claims := make([]map[string]any, 0, len(plan.Claims))
	for _, c := range plan.Claims {
		claims = append(claims, map[string]any{"id": c.ID, "text": c.Text})
	}
	decisions := make([]map[string]any, 0, len(plan.Decisions))
	for _, d := range plan.Decisions {
		options := make([][]string, 0, len(d.Options))
		for _, o := range d.Options {
			options = append(options, []string{o[0], o[1]})
		}
		state := states[d.ID]
		if state == "" {
			state = d.State
		}
		decisions = append(decisions, map[string]any{"id": d.ID, "claim_id": d.ClaimID, "question": d.Question, "default": d.Default, "options": options, "state": state, "problems": d.Problems})
	}
	issues := judge.LintPlan(plan, nil, nil)
	lint := make([]map[string]any, 0, len(issues))
	for _, issue := range issues {
		lint = append(lint, map[string]any{"rule": issue.Rule, "severity": issue.Severity, "message": issue.Message, "ref": issue.Ref})
	}
	events, err := s.cfg.Store.Events(ctx, "task", taskID, 0, 1000)
	if err != nil {
		return nil, err
	}
	return map[string]any{"task": task, "plan": map[string]any{"digest": status["plan_digest"], "claims": claims, "decisions": decisions, "open_decisions": status["open_decisions"], "responses": status["responses"], "has_errors": judge.HasErrorRules(plan), "lint": lint}, "events": events["events"]}, nil
}

func (s *Server) screenProjectSummary(pid string, project map[string]any, ctx store.Ctx, principal *store.Principal, account *store.HubAccount) (map[string]any, error) {
	sessionList, err := s.cfg.Store.SessionList(ctx, "", "")
	if err != nil {
		return nil, err
	}
	var pendingApprovals, unacknowledged, openAssignments, ideasUnread int
	for _, q := range []struct {
		sql string
		to  *int
	}{
		{"SELECT COUNT(*) FROM session_request WHERE project_id=? AND state='pending_approval'", &pendingApprovals},
		{"SELECT COUNT(*) FROM inbox_message WHERE project_id=? AND state='unacknowledged'", &unacknowledged},
		{"SELECT COUNT(*) FROM assignment WHERE project_id=? AND state IN ('offered','accepted')", &openAssignments},
		// 사람이 아직 안 본 아이디어 회신 (I2a)
		{"SELECT COUNT(*) FROM idea_entry e JOIN idea i ON i.project_id=e.project_id AND i.id=e.idea_id WHERE e.project_id=? AND e.kind='reply' AND e.seq>i.seen_seq", &ideasUnread},
	} {
		if err := s.cfg.Store.DB().QueryRow(q.sql, pid).Scan(q.to); err != nil {
			return nil, err
		}
	}
	planRows, err := s.cfg.Store.DB().Query("SELECT id FROM task WHERE project_id=? AND status!='done' AND plan_md!='' ORDER BY id", pid)
	if err != nil {
		return nil, err
	}
	planTaskIDs := []string{}
	for planRows.Next() {
		var id string
		if err := planRows.Scan(&id); err != nil {
			planRows.Close()
			return nil, err
		}
		planTaskIDs = append(planTaskIDs, id)
	}
	if err := planRows.Err(); err != nil {
		planRows.Close()
		return nil, err
	}
	if err := planRows.Close(); err != nil {
		return nil, err
	}
	judgeBridge := tools.JudgeBridge{Store: s.cfg.Store}
	// 화면이 '사람이 결정할 일' 에서 그 task 로 바로 보낸다 — 수만 주면 어느 task 인지 다시 찾아야 한다.
	openDecisionTaskIDs := []string{}
	for _, taskID := range planTaskIDs {
		status, err := judgeBridge.PlanStatus(ctx, taskID)
		if err != nil {
			return nil, err
		}
		if len(status["open_decisions"].([]string)) > 0 {
			openDecisionTaskIDs = append(openDecisionTaskIDs, taskID)
		}
	}
	me := principalSummary(principal)
	if principal.ProjectID != pid {
		me["can_answer"] = false
		me["can_manage"] = false
	}
	if account != nil {
		me["auth_mode"] = "account"
		me["account"] = account
	}
	return map[string]any{
		"project": project, "principal": me,
		"summary": map[string]any{
			"open_decision_tasks": len(openDecisionTaskIDs), "open_decision_task_ids": openDecisionTaskIDs, "pending_approvals": pendingApprovals, "unacknowledged": unacknowledged,
			"open_assignments": openAssignments, "ideas_unread": ideasUnread, "session_counts": sessionList["counts"],
			"unknown_sessions": sessionList["unknown"], "sessions_total": len(sessionList["sessions"].([]map[string]any)),
			"orchestrator": sessionList["orchestrator"],
		},
	}, nil
}

func (s *Server) screenCallsignBoard(projectID string) (map[string]any, error) {
	var version int
	if err := s.cfg.Store.DB().QueryRow("SELECT COALESCE(MAX(version),0) FROM guide WHERE project_id=?", projectID).Scan(&version); err != nil {
		return nil, err
	}
	currentGuide := fmt.Sprintf("%s+p%d", tools.KitVersion, version)
	rows, err := s.cfg.Store.DB().Query("SELECT id,kind,human_approved,role,label,host,created_at,last_seen_at,revoked_at,guide_version_seen,client_version_seen,setup_complete FROM callsign WHERE project_id=? ORDER BY revoked_at IS NOT NULL,COALESCE(last_seen_at,created_at) DESC,id", projectID)
	if err != nil {
		return nil, err
	}
	type row struct {
		id, kind, role, label, host, created     string
		approved, setup                          int
		lastSeen, revoked, guideSeen, clientSeen sql.NullString
	}
	items := []row{}
	for rows.Next() {
		var item row
		if err := rows.Scan(&item.id, &item.kind, &item.approved, &item.role, &item.label, &item.host, &item.created, &item.lastSeen, &item.revoked, &item.guideSeen, &item.clientSeen, &item.setup); err != nil {
			rows.Close()
			return nil, err
		}
		items = append(items, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	if err := rows.Close(); err != nil {
		return nil, err
	}
	callsigns := make([]map[string]any, 0, len(items))
	for _, item := range items {
		var seen, last, revoked, client any
		if item.guideSeen.Valid {
			seen = item.guideSeen.String
		}
		if item.lastSeen.Valid {
			last = item.lastSeen.String
		}
		if item.revoked.Valid {
			revoked = item.revoked.String
		}
		if item.clientSeen.Valid {
			client = item.clientSeen.String
		}
		state := "never"
		if item.guideSeen.Valid {
			state = "stale"
			if item.guideSeen.String == currentGuide {
				state = "current"
			}
		}
		tasks, err := s.cfg.Store.DB().Query("SELECT id,title,status,progress_note,progress_at,updated_at FROM task WHERE project_id=? AND assignee=? AND status!='done' ORDER BY updated_at DESC,id", projectID, item.id)
		if err != nil {
			return nil, err
		}
		openTasks := []map[string]any{}
		for tasks.Next() {
			var id, title, status, note, updated string
			var progress sql.NullString
			if err := tasks.Scan(&id, &title, &status, &note, &progress, &updated); err != nil {
				tasks.Close()
				return nil, err
			}
			var progressAt any
			if progress.Valid {
				progressAt = progress.String
			}
			openTasks = append(openTasks, map[string]any{"id": id, "title": title, "status": status, "progress_note": note, "progress_at": progressAt, "updated_at": updated})
		}
		if err := tasks.Err(); err != nil {
			tasks.Close()
			return nil, err
		}
		tasks.Close()
		var handoff sql.NullString
		err = s.cfg.Store.DB().QueryRow("SELECT updated_at FROM handoff WHERE project_id=? AND callsign=?", projectID, item.id).Scan(&handoff)
		if err != nil && !errors.Is(err, sql.ErrNoRows) {
			return nil, err
		}
		var handoffAt any
		if handoff.Valid {
			handoffAt = handoff.String
		}
		callsigns = append(callsigns, map[string]any{"id": item.id, "kind": item.kind, "human_approved": item.approved != 0, "role": item.role, "label": item.label, "host": item.host, "created_at": item.created, "last_seen_at": last, "revoked_at": revoked, "guide_version_seen": seen, "client_version_seen": client, "setup_complete": item.setup != 0, "guide_state": state, "archived": item.revoked.Valid, "handoff_updated_at": handoffAt, "open_tasks": openTasks})
	}
	return map[string]any{"guide_current": currentGuide, "callsigns": callsigns}, nil
}

func queryBigIntValue(r *http.Request, key string, fallback int) (*big.Int, error) {
	value := r.URL.Query().Get(key)
	if value == "" {
		return big.NewInt(int64(fallback)), nil
	}
	return pytext.ParseInt(value)
}

func screenBoundedInt(n *big.Int, lo, hi int) (int, bool) {
	if n.Cmp(big.NewInt(int64(lo))) < 0 || n.Cmp(big.NewInt(int64(hi))) > 0 {
		return 0, false
	}
	return screenPlatformInt(n)
}

func screenClampedInt(n *big.Int, lo, hi int) int {
	if n.Cmp(big.NewInt(int64(lo))) < 0 {
		return lo
	}
	if n.Cmp(big.NewInt(int64(hi))) > 0 {
		return hi
	}
	v, _ := screenPlatformInt(n)
	return v
}

func screenPlatformInt(n *big.Int) (int, bool) {
	if !n.IsInt64() {
		return 0, false
	}
	v := n.Int64()
	if int64(int(v)) != v {
		return 0, false
	}
	return int(v), true
}

func stringArg(m map[string]any, key string) string {
	v, _ := m[key].(string)
	return v
}

func (s *Server) screenPrincipal(r *http.Request, now time.Time) (*store.Principal, error) {
	token := bearerToken(r.Header)
	if token != "" {
		principal, err := s.cfg.Store.Authenticate(token, &now, "")
		if err != nil {
			return nil, err
		}
		if principal == nil {
			return nil, store.Unauthorized("토큰이 틀렸거나 거둔 토큰이에요 — 이 브라우저에서 지운 뒤 다시 등록해요")
		}
		return principal, nil
	}
	if cookie, err := r.Cookie("workflow_hub_session"); err == nil {
		account, accountErr := s.cfg.Store.AccountBySession(cookie.Value, now)
		if accountErr != nil {
			return nil, accountErr
		}
		if account != nil {
			// 관리자 계정 = admin 토큰과 같은 권한. 프로젝트 화면은 연결된 사람 콜사인을 먼저 쓴다 (승인 · 응답은 콜사인의 일).
			var admin *store.Principal
			if account.IsAdmin {
				admin = &store.Principal{Kind: "admin", Name: account.DisplayName, AuthMode: "account", AccountName: account.Username, AccountLabel: account.DisplayName}
			}
			parts := strings.Split(strings.Trim(r.URL.Path, "/"), "/")
			if len(parts) >= 3 && parts[0] == "api" && parts[1] == "projects" {
				principal, err := s.cfg.Store.AccountCallsign(account.ID, parts[2])
				if err != nil {
					return nil, err
				}
				if principal != nil {
					return principal, nil
				}
				if admin != nil {
					return admin, nil
				}
				return nil, store.Forbidden("이 허브 계정에 해당 프로젝트의 사람 콜사인이 연결되어 있지 않아요")
			}
			if admin != nil {
				return admin, nil
			}
			return &store.Principal{Kind: "account", Name: account.DisplayName, AccountName: account.Username, AccountLabel: account.DisplayName}, nil
		}
	}
	if s.cfg.WebTokenName != "" {
		principal, err := s.cfg.Store.WebPrincipal(s.cfg.WebTokenName)
		if err != nil {
			return nil, err
		}
		if principal != nil {
			return principal, nil
		}
	}
	return nil, store.Unauthorized("토큰이 없어요 — 화면 공용 토큰이 꺼져 있어요. 콜사인 토큰을 넣어요")
}

func (s *Server) handleAccountAPI(w http.ResponseWriter, r *http.Request, now time.Time) {
	if r.Method != http.MethodPost {
		writeJSONResponse(w, http.StatusMethodNotAllowed, map[string]any{"error_code": "method_not_allowed", "message": "POST 만 지원해요", "detail": map[string]any{}})
		return
	}
	origin := s.screenOrigin(r)
	if !origin.ok {
		writeJSONResponse(w, http.StatusForbidden, map[string]any{"error_code": "origin_mismatch", "message": "같은 출처의 브라우저 요청만 허용해요", "detail": map[string]any{}})
		return
	}
	body, err := readScreenJSON(r)
	if err != nil {
		writeScreenError(w, err)
		return
	}
	action := strings.TrimPrefix(r.URL.Path, "/api/account/")
	var session string
	var account store.HubAccount
	var details map[string]any
	switch action {
	case "login":
		username, _ := body["username"].(string)
		password, _ := body["password"].(string)
		session, account, err = s.cfg.Store.AccountLogin(username, password, now)
	case "enroll":
		username, _ := body["username"].(string)
		display, _ := body["display_name"].(string)
		password, _ := body["password"].(string)
		session, account, details, err = s.cfg.Store.AccountEnroll(bearerToken(r.Header), username, display, password, now)
	case "link":
		cookie, cookieErr := r.Cookie("workflow_hub_session")
		if cookieErr != nil {
			writeScreenError(w, store.Unauthorized("허브 계정에 로그인해야 콜사인을 연결할 수 있어요"))
			return
		}
		accountPtr, accountErr := s.cfg.Store.AccountBySession(cookie.Value, now)
		if accountErr != nil {
			writeScreenError(w, accountErr)
			return
		}
		if accountPtr == nil {
			writeScreenError(w, store.Unauthorized("허브 계정에 로그인해야 콜사인을 연결할 수 있어요"))
			return
		}
		linked, linkErr := s.cfg.Store.AccountLink(accountPtr.ID, bearerToken(r.Header), now)
		if linkErr != nil {
			writeScreenError(w, linkErr)
			return
		}
		writeJSONResponse(w, http.StatusOK, map[string]any{"account": accountPtr, "linked": linked})
		return
	case "join":
		cookie, cookieErr := r.Cookie("workflow_hub_session")
		if cookieErr != nil {
			writeScreenError(w, store.Unauthorized("허브 계정에 로그인해야 프로젝트에 참여할 수 있어요"))
			return
		}
		joiner, joinErr := s.cfg.Store.AccountBySession(cookie.Value, now)
		if joinErr == nil && joiner == nil {
			joinErr = store.Unauthorized("허브 계정에 로그인해야 프로젝트에 참여할 수 있어요")
		}
		if joinErr != nil {
			writeScreenError(w, joinErr)
			return
		}
		joined, joinErr := s.cfg.Store.AccountJoin(joiner.ID, stringArg(body, "project"), stringArg(body, "callsign"), now)
		if joinErr != nil {
			writeScreenError(w, joinErr)
			return
		}
		writeJSONResponse(w, http.StatusOK, map[string]any{"account": joiner, "joined": joined})
		return
	case "logout":
		if c, e := r.Cookie("workflow_hub_session"); e == nil {
			err = s.cfg.Store.AccountLogout(c.Value, now)
		}
	default:
		writeJSONResponse(w, http.StatusNotFound, map[string]any{"error_code": "not_found", "message": "계정 API 경로가 없어요", "detail": map[string]any{}})
		return
	}
	if err != nil {
		writeScreenError(w, err)
		return
	}
	if action == "logout" {
		writeSessionCookie(w, "", origin.path, origin.secure, true)
	} else {
		writeSessionCookie(w, session, origin.path, origin.secure, false)
	}
	var output any
	switch action {
	case "login":
		output = map[string]any{"id": account.ID, "username": account.Username, "display_name": account.DisplayName}
	case "enroll":
		output = map[string]any{
			"id": account.ID, "username": account.Username, "display_name": account.DisplayName,
			"callsign": details["callsign"], "project_id": details["project_id"],
		}
	}
	writeJSONResponse(w, http.StatusOK, map[string]any{"account": output})
}

const (
	sessionCookieName   = "workflow_hub_session"
	sessionCookieMaxAge = 30 * 24 * 3600
)

// writeSessionCookie reproduces Python Starlette's Response.set_cookie/delete_cookie header as
// serialized by http.cookies.SimpleCookie: Morsel attributes are emitted in sorted key order,
// the empty delete value is quoted, expires uses the current GMT time, and samesite stays lowercase.
func writeSessionCookie(w http.ResponseWriter, value, path string, secure, remove bool) {
	parts := []string{sessionCookieName + "=" + pyCookieQuote(value)}
	if remove {
		parts = append(parts, "expires="+time.Now().UTC().Format(http.TimeFormat))
	}
	parts = append(parts, "HttpOnly")
	if remove {
		parts = append(parts, "Max-Age=0")
	} else {
		parts = append(parts, "Max-Age="+strconv.Itoa(sessionCookieMaxAge))
	}
	parts = append(parts, "Path="+path, "SameSite=strict")
	if secure {
		parts = append(parts, "Secure")
	}
	w.Header().Add("Set-Cookie", strings.Join(parts, "; "))
}

func isPythonCookieLegal(b byte) bool {
	if b >= 'a' && b <= 'z' || b >= 'A' && b <= 'Z' || b >= '0' && b <= '9' {
		return true
	}
	switch b {
	case '!', '#', '$', '%', '&', '\'', '*', '+', '-', '.', '^', '_', '`', '|', '~', ':':
		return true
	}
	return false
}

// pyCookieQuote mirrors http.cookies._quote: empty strings and values with illegal characters are
// double-quoted (with Python-style escapes), legal token values stay bare.
func pyCookieQuote(value string) string {
	if value == "" {
		return "\"\""
	}
	legal := true
	for i := 0; i < len(value); i++ {
		if !isPythonCookieLegal(value[i]) {
			legal = false
			break
		}
	}
	if legal {
		return value
	}
	var b strings.Builder
	b.WriteByte('"')
	for i := 0; i < len(value); i++ {
		c := value[i]
		switch {
		case c == '"' || c == '\\':
			b.WriteByte('\\')
			b.WriteByte(c)
		case c < 0x20 || c >= 0x7f:
			fmt.Fprintf(&b, "\\%03o", c)
		default:
			b.WriteByte(c)
		}
	}
	b.WriteByte('"')
	return b.String()
}

// screenOrigin is what a browser request's Origin allows and how its session cookie is scoped.
type screenOrigin struct {
	ok, secure bool
	path       string
}

// screenOrigin accepts the configured public address or the host the request came to. A reverse proxy may
// rewrite Host and drop X-Forwarded-Proto, so the public address is compared from configuration, not headers.
// Some proxies rewrite the scheme of their own Origin (https -> http); that is accepted only together with
// Sec-Fetch-Site: same-origin, which the browser sets and a page cannot forge.
// Behind a sub-path the cookie is limited to that path: other apps on the same host must not receive it.
func (s *Server) screenOrigin(r *http.Request) screenOrigin {
	origin := strings.TrimRight(r.Header.Get("Origin"), "/")
	if origin == "" {
		return screenOrigin{}
	}
	if u, err := url.Parse(s.cfg.PublicURL); err == nil && u.Host != "" && (strings.EqualFold(origin, u.Scheme+"://"+u.Host) ||
		(u.Scheme == "https" && strings.EqualFold(origin, "http://"+u.Host) && r.Header.Get("Sec-Fetch-Site") == "same-origin")) {
		path := strings.TrimRight(u.Path, "/")
		if path == "" {
			path = "/"
		}
		return screenOrigin{ok: true, secure: u.Scheme == "https", path: path}
	}
	scheme := pytext.Strip(strings.Split(r.Header.Get("X-Forwarded-Proto"), ",")[0])
	if scheme == "" {
		if scheme = "http"; r.TLS != nil {
			scheme = "https"
		}
	}
	return screenOrigin{ok: origin == scheme+"://"+r.Host, secure: scheme == "https", path: "/"}
}

// requestBaseURL matches Starlette request.base_url for the relay invite command hint.
func requestBaseURL(r *http.Request) string {
	scheme := pytext.Strip(strings.Split(r.Header.Get("X-Forwarded-Proto"), ",")[0])
	if scheme == "" {
		if scheme = "http"; r.TLS != nil {
			scheme = "https"
		}
	}
	return scheme + "://" + r.Host
}

func principalSummary(p *store.Principal) map[string]any {
	isOwner := p.Kind == "callsign" && p.CallsignKind == "human" && p.HumanApproved && p.Role == "owner"
	return map[string]any{
		"kind": p.Kind, "project_id": nullableString(p.ProjectID), "callsign": nullableString(p.Callsign),
		"callsign_kind": nullableString(p.CallsignKind), "human_approved": p.HumanApproved,
		"role": nullableString(p.Role), "name": nullableString(p.Name),
		"can_answer": p.Kind == "callsign" && p.CallsignKind == "human" && p.HumanApproved,
		"can_manage": isOwner,
	}
}

func nullableString(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func (s *Server) screenProjects(projectID string) ([]map[string]any, error) {
	query := "SELECT id, display_name, owner_callsign, created_at, version FROM project"
	args := []any{}
	if projectID != "" {
		query += " WHERE id = ?"
		args = append(args, projectID)
	}
	query += " ORDER BY created_at, id"
	rows, err := s.cfg.Store.DB().Query(query, args...)
	if err != nil {
		return nil, err
	}
	type projectRow struct {
		id, name, owner, created string
		version                  int
	}
	projectRows := []projectRow{}
	for rows.Next() {
		var id, name, owner, created string
		var version int
		if err := rows.Scan(&id, &name, &owner, &created, &version); err != nil {
			rows.Close()
			return nil, err
		}
		projectRows = append(projectRows, projectRow{id: id, name: name, owner: owner, created: created, version: version})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	if err := rows.Close(); err != nil {
		return nil, err
	}
	projects := make([]map[string]any, 0, len(projectRows))
	for _, project := range projectRows {
		counts := map[string]int{}
		countRows, err := s.cfg.Store.DB().Query("SELECT status, COUNT(*) FROM task WHERE project_id = ? GROUP BY status", project.id)
		if err != nil {
			return nil, err
		}
		for countRows.Next() {
			var status string
			var count int
			if err := countRows.Scan(&status, &count); err != nil {
				countRows.Close()
				return nil, err
			}
			counts[status] = count
		}
		if err := countRows.Err(); err != nil {
			countRows.Close()
			return nil, err
		}
		countRows.Close()
		projects = append(projects, map[string]any{"id": project.id, "display_name": project.name, "owner_callsign": project.owner, "created_at": project.created, "version": project.version, "task_counts": counts})
	}
	return projects, nil
}

func writeScreenError(w http.ResponseWriter, err error) {
	if hubErr, ok := store.AsHubError(err); ok {
		writeJSONResponse(w, hubErr.Status, hubErr.Payload())
		return
	}
	status := http.StatusInternalServerError
	if errors.Is(err, sql.ErrNoRows) {
		status = http.StatusNotFound
	}
	writeJSONResponse(w, status, map[string]any{"error_code": "internal_error", "message": err.Error(), "detail": map[string]any{}})
}
