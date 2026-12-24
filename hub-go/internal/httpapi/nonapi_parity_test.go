package httpapi

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/ykylee/standard_ai_workflow/hub-go/internal/store"
)

func TestHTTPNonAPIRouteAndHeadParity(t *testing.T) {
	srv, _ := newTestServer(t)

	for _, tc := range []struct{ method, path, location string }{
		{http.MethodGet, "/healthz/", "http://example.com/healthz"},
		{http.MethodGet, "/healthz//?a=1", "http://example.com/healthz?a=1"},
		{http.MethodPost, "/healthz/", "http://example.com/healthz"},
		{http.MethodHead, "/healthz/", "http://example.com/healthz"},
		{http.MethodDelete, "/healthz/", "http://example.com/healthz"},
		{http.MethodGet, "/setup.md/", "http://example.com/setup.md"},
		{http.MethodPost, "/setup.md/", "http://example.com/setup.md"},
		{http.MethodGet, "/v1/bootstrap/hub_client.py/", "http://example.com/v1/bootstrap/hub_client.py"},
		{http.MethodPost, "/v1/tools/x/", "http://example.com/v1/tools/x"},
		{http.MethodGet, "/v1/tools/x//?q=1", "http://example.com/v1/tools/x?q=1"},
		{http.MethodPost, "/v1/environments/register/", "http://example.com/v1/environments/register"},
		{http.MethodPost, "/v1/relay/register/", "http://example.com/v1/relay/register"},
		{http.MethodGet, "/.well-known/agent-card.json/", "http://example.com/.well-known/agent-card.json"},
		{http.MethodPost, "/a2a/", "http://example.com/a2a"},
		{http.MethodGet, "/a2a/", "http://example.com/a2a"},
		{http.MethodDelete, "/mcp/", "http://example.com/mcp"},
		{http.MethodGet, "/mcp//", "http://example.com/mcp"},
		{http.MethodGet, "/ui//", "http://example.com/ui"},
		{http.MethodGet, "/ui/hub.js/", "http://example.com/ui/hub.js"},
		{http.MethodGet, "/ui/hub.js//?x=1", "http://example.com/ui/hub.js?x=1"},
		{http.MethodGet, "/ui/nope/", "http://example.com/ui/nope"},
		{http.MethodGet, "/v1/tools/%2e/", "http://example.com/v1/tools/."},
	} {
		rec := doReq(t, srv, tc.method, tc.path, "", nil, nil)
		if rec.Code != http.StatusTemporaryRedirect || rec.Header().Get("Location") != tc.location || rec.Header().Get("Content-Length") != "0" || rec.Body.Len() != 0 {
			t.Fatalf("redirect %s %s status=%d location=%q content-length=%q body=%q", tc.method, tc.path, rec.Code, rec.Header().Get("Location"), rec.Header().Get("Content-Length"), rec.Body.String())
		}
		if rec.Header().Get("Content-Type") != "" || rec.Header().Get("X-Hub-Version") != "" || rec.Header().Get("Allow") != "" {
			t.Fatalf("redirect %s %s carried endpoint headers: %#v", tc.method, tc.path, rec.Header())
		}
	}

	for _, tc := range []struct{ method, path string }{
		{http.MethodGet, "http://example.com//"},
		{http.MethodGet, "http://example.com///"},
		{http.MethodGet, "/ui//hub.js"},
		{http.MethodGet, "/ui/./hub.js"},
		{http.MethodGet, "/healthz/../healthz"},
		{http.MethodGet, "/./healthz"},
		{http.MethodGet, "/a/../healthz"},
		{http.MethodGet, "/nope"},
		{http.MethodGet, "/nope/"},
		{http.MethodPost, "/nope/"},
		{http.MethodHead, "/nope/"},
		{http.MethodGet, "/v1/tools"},
		{http.MethodGet, "/v1/tools/"},
		{http.MethodGet, "/v1/tools/%2F"},
		{http.MethodGet, "/ui/a%2Fb"},
	} {
		rec := doReq(t, srv, tc.method, tc.path, "", nil, nil)
		wantBody := "Not Found"
		if tc.method == http.MethodHead {
			wantBody = ""
		}
		if rec.Code != http.StatusNotFound || rec.Body.String() != wantBody || rec.Header().Get("Content-Length") != "9" || rec.Header().Get("Content-Type") != "text/plain; charset=utf-8" {
			t.Fatalf("not found %s %s status=%d body=%q content-length=%q content-type=%q", tc.method, tc.path, rec.Code, rec.Body.String(), rec.Header().Get("Content-Length"), rec.Header().Get("Content-Type"))
		}
		if rec.Header().Get("Location") != "" || rec.Header().Get("Allow") != "" || rec.Header().Get("X-Hub-Version") != "" {
			t.Fatalf("not found %s %s carried unexpected headers: %#v", tc.method, tc.path, rec.Header())
		}
	}

	for _, path := range []string{"/ui/.", "/ui/..", "/ui/%2e", "/ui/%2e%2e"} {
		rec := doReq(t, srv, http.MethodGet, path, "", nil, nil)
		if rec.Code != http.StatusNotFound || rec.Header().Get("Content-Type") != "application/json" || rec.Header().Get("Location") != "" {
			t.Fatalf("dot UI asset %s status=%d content-type=%q location=%q", path, rec.Code, rec.Header().Get("Content-Type"), rec.Header().Get("Location"))
		}
		var payload map[string]any
		if err := json.Unmarshal(rec.Body.Bytes(), &payload); err != nil {
			t.Fatalf("dot UI asset %s JSON: %v body=%s", path, err, rec.Body.String())
		}
		detail, ok := payload["detail"].(map[string]any)
		if payload["error_code"] != "not_found" || payload["message"] != "없는 자산" || !ok || len(detail) != 0 {
			t.Fatalf("dot UI asset %s payload=%#v", path, payload)
		}
	}

	for _, tc := range []struct{ method, path, allow string }{
		{http.MethodPost, "/healthz", "GET, HEAD"},
		{http.MethodDelete, "/healthz", "GET, HEAD"},
		{http.MethodPost, "/", "GET, HEAD"},
		{http.MethodPost, "/ui", "GET, HEAD"},
		{http.MethodPost, "/ui/.", "GET, HEAD"},
		{http.MethodPost, "/setup.md", "GET, HEAD"},
		{http.MethodGet, "/v1/tools/x", "POST"},
		{http.MethodGet, "/a2a", "POST"},
		{http.MethodHead, "/a2a", "POST"},
		{http.MethodPut, "/mcp", "DELETE, GET, HEAD, POST"},
		{http.MethodOptions, "/mcp", "DELETE, GET, HEAD, POST"},
	} {
		rec := doReq(t, srv, tc.method, tc.path, "", nil, nil)
		wantBody := "Method Not Allowed"
		if tc.method == http.MethodHead {
			wantBody = ""
		}
		if rec.Code != http.StatusMethodNotAllowed || rec.Body.String() != wantBody || rec.Header().Get("Allow") != tc.allow || rec.Header().Get("Content-Length") != "18" || rec.Header().Get("Content-Type") != "text/plain; charset=utf-8" {
			t.Fatalf("method %s %s status=%d body=%q allow=%q content-length=%q content-type=%q", tc.method, tc.path, rec.Code, rec.Body.String(), rec.Header().Get("Allow"), rec.Header().Get("Content-Length"), rec.Header().Get("Content-Type"))
		}
		if rec.Header().Get("X-Hub-Version") != "" {
			t.Fatalf("method %s %s carried hub headers: %#v", tc.method, tc.path, rec.Header())
		}
	}

	for _, path := range []string{"/", "/healthz", "/setup.md", "/v1/bootstrap/hub_client.py", "/.well-known/agent-card.json", "/ui/", "/ui/hub.js", "/ui/nope", "/ui/.", "/ui"} {
		get := doReq(t, srv, http.MethodGet, path, "", nil, nil)
		head := doReq(t, srv, http.MethodHead, path, "", nil, nil)
		if get.Header().Get("Content-Length") == "" {
			t.Fatalf("GET %s missing Content-Length", path)
		}
		if head.Code != get.Code || head.Body.Len() != 0 || head.Header().Get("Content-Length") != get.Header().Get("Content-Length") || head.Header().Get("Location") != get.Header().Get("Location") {
			t.Fatalf("HEAD %s status=%d body=%q content-length=%q location=%q; GET status=%d body-length=%d content-length=%q location=%q",
				path, head.Code, head.Body.String(), head.Header().Get("Content-Length"), head.Header().Get("Location"),
				get.Code, get.Body.Len(), get.Header().Get("Content-Length"), get.Header().Get("Location"))
		}
	}
}

func checkLogoutSessionCookie(t *testing.T, got, path string, secure bool, now time.Time) {
	t.Helper()
	prefix := `workflow_hub_session=""; expires=`
	suffix := "; HttpOnly; Max-Age=0; Path=" + path + "; SameSite=strict"
	if secure {
		suffix += "; Secure"
	}
	if !strings.HasPrefix(got, prefix) || !strings.HasSuffix(got, suffix) {
		t.Fatalf("logout Set-Cookie=%q want prefix=%q suffix=%q", got, prefix, suffix)
	}
	rawExpires := strings.TrimSuffix(strings.TrimPrefix(got, prefix), suffix)
	parsed, err := http.ParseTime(rawExpires)
	if err != nil {
		t.Fatalf("logout Set-Cookie expires %q: %v", rawExpires, err)
	}
	if delta := parsed.Sub(now); delta < -5*time.Second || delta > 5*time.Second {
		t.Fatalf("logout Set-Cookie expires=%s is not near now=%s", parsed, now)
	}
}

func TestHTTPSessionCookieHeaderParity(t *testing.T) {
	srv, st := newTestServer(t)
	now := time.Date(2026, 11, 22, 12, 0, 0, 0, time.UTC)
	project, err := st.RegisterProject(store.Ctx{Now: now, Via: "test"}, "https://github.com/acme/cookie-parity", "Cookie Parity", "owner-a", "human", "", "")
	if err != nil {
		t.Fatal(err)
	}
	pid := project["project_id"].(string)
	token := project["token"].(string)
	postJSON := func(h http.Handler, target, body string, headers map[string]string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(http.MethodPost, target, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		for k, v := range headers {
			req.Header.Set(k, v)
		}
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, req)
		return rec
	}

	enroll := postJSON(srv, "http://127.0.0.1:8770/api/account/enroll",
		`{"username":"cookie-user","display_name":"Cookie User","password":"long-test-password-123"}`,
		map[string]string{"Authorization": "Bearer " + token, "Origin": "http://127.0.0.1:8770"})
	if enroll.Code != http.StatusOK {
		t.Fatalf("enroll status=%d body=%s", enroll.Code, enroll.Body.String())
	}
	enrollCookie := enroll.Header().Get("Set-Cookie")
	if !strings.HasPrefix(enrollCookie, "workflow_hub_session=wfh_") || !strings.HasSuffix(enrollCookie, "; HttpOnly; Max-Age=2592000; Path=/; SameSite=strict") {
		t.Fatalf("enroll Set-Cookie=%q", enrollCookie)
	}
	sessionPart := enrollCookie[:strings.Index(enrollCookie, ";")]
	if strings.Contains(sessionPart, `"`) {
		t.Fatalf("enroll cookie token should stay unquoted: %q", sessionPart)
	}
	session := strings.TrimPrefix(sessionPart, "workflow_hub_session=")
	var enrollBody struct {
		Account map[string]any `json:"account"`
	}
	if err := json.Unmarshal(enroll.Body.Bytes(), &enrollBody); err != nil {
		t.Fatalf("enroll JSON: %v body=%s", err, enroll.Body.String())
	}
	if len(enrollBody.Account) != 5 || enrollBody.Account["username"] != "cookie-user" || enrollBody.Account["display_name"] != "Cookie User" ||
		enrollBody.Account["callsign"] != "owner-a" || enrollBody.Account["project_id"] != pid {
		t.Fatalf("enroll account payload=%#v", enrollBody.Account)
	}
	if _, has := enrollBody.Account["is_admin"]; has {
		t.Fatalf("enroll account payload must not include is_admin: %#v", enrollBody.Account)
	}

	login := postJSON(srv, "http://127.0.0.1:8770/api/account/login",
		`{"username":"cookie-user","password":"long-test-password-123"}`,
		map[string]string{"Origin": "http://127.0.0.1:8770"})
	if login.Code != http.StatusOK {
		t.Fatalf("login status=%d body=%s", login.Code, login.Body.String())
	}
	loginCookie := login.Header().Get("Set-Cookie")
	if !strings.HasPrefix(loginCookie, "workflow_hub_session=wfh_") || !strings.HasSuffix(loginCookie, "; HttpOnly; Max-Age=2592000; Path=/; SameSite=strict") {
		t.Fatalf("login Set-Cookie=%q", loginCookie)
	}
	var loginBody struct {
		Account map[string]any `json:"account"`
	}
	if err := json.Unmarshal(login.Body.Bytes(), &loginBody); err != nil {
		t.Fatalf("login JSON: %v body=%s", err, login.Body.String())
	}
	if len(loginBody.Account) != 3 || loginBody.Account["username"] != "cookie-user" || loginBody.Account["display_name"] != "Cookie User" {
		t.Fatalf("login account payload=%#v", loginBody.Account)
	}

	logout := postJSON(srv, "http://127.0.0.1:8770/api/account/logout", `{}`,
		map[string]string{"Origin": "http://127.0.0.1:8770", "Cookie": "workflow_hub_session=" + session})
	if logout.Code != http.StatusOK || logout.Body.String() != `{"account":null}` || logout.Header().Get("Content-Length") != "16" {
		t.Fatalf("logout status=%d body=%q content-length=%q", logout.Code, logout.Body.String(), logout.Header().Get("Content-Length"))
	}
	checkLogoutSessionCookie(t, logout.Header().Get("Set-Cookie"), "/", false, time.Now())

	secureSrv := New(Config{
		Store: st, HubVersion: "3.2.0", PublicURL: "https://home.example/workflow", Exposure: "loopback",
		Clock: func() time.Time { return now },
	})
	secureLogin := postJSON(secureSrv, "http://127.0.0.1:8770/api/account/login",
		`{"username":"cookie-user","password":"long-test-password-123"}`,
		map[string]string{"Origin": "https://home.example"})
	if secureLogin.Code != http.StatusOK {
		t.Fatalf("secure login status=%d body=%s", secureLogin.Code, secureLogin.Body.String())
	}
	secureCookie := secureLogin.Header().Get("Set-Cookie")
	if !strings.HasPrefix(secureCookie, "workflow_hub_session=wfh_") || !strings.HasSuffix(secureCookie, "; HttpOnly; Max-Age=2592000; Path=/workflow; SameSite=strict; Secure") {
		t.Fatalf("secure login Set-Cookie=%q", secureCookie)
	}
	secureSession := strings.TrimPrefix(secureCookie[:strings.Index(secureCookie, ";")], "workflow_hub_session=")
	secureLogout := postJSON(secureSrv, "http://127.0.0.1:8770/api/account/logout", `{}`,
		map[string]string{"Origin": "https://home.example", "Cookie": "workflow_hub_session=" + secureSession})
	if secureLogout.Code != http.StatusOK {
		t.Fatalf("secure logout status=%d body=%s", secureLogout.Code, secureLogout.Body.String())
	}
	checkLogoutSessionCookie(t, secureLogout.Header().Get("Set-Cookie"), "/workflow", true, time.Now())
}
