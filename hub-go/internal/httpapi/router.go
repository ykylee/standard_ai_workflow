package httpapi

import (
	"io"
	"net/http"
	"strconv"
	"strings"
)

// publicRoute mirrors one Starlette Route for the non-API surface. Methods are sorted the way
// Python's set iteration serializes Allow in practice, and GET routes also admit HEAD.
type publicRoute struct {
	pattern    string
	methods    []string
	handle     func(*Server, http.ResponseWriter, *http.Request)
	bufferHead bool
}

var (
	getHeadMethods = []string{http.MethodGet, http.MethodHead}
	postMethods    = []string{http.MethodPost}
	mcpMethods     = []string{http.MethodDelete, http.MethodGet, http.MethodHead, http.MethodPost}
)

// publicRoutes matches the route table in workflow-source/workflow_kit/hub/app.py and ui.py.
var publicRoutes = []publicRoute{
	{pattern: "/ui", methods: getHeadMethods, handle: (*Server).handleUIRedirect, bufferHead: true},
	{pattern: "/ui/", methods: getHeadMethods, handle: (*Server).handleUIStatic, bufferHead: true},
	{pattern: "/ui/{name}", methods: getHeadMethods, handle: (*Server).handleUIStatic, bufferHead: true},
	{pattern: "/", methods: getHeadMethods, handle: (*Server).handleGuidePage, bufferHead: true},
	{pattern: "/healthz", methods: getHeadMethods, handle: (*Server).handleHealthz, bufferHead: true},
	{pattern: "/setup.md", methods: getHeadMethods, handle: (*Server).handleSetupMarkdown, bufferHead: true},
	{pattern: "/v1/bootstrap/hub_client.py", methods: getHeadMethods, handle: (*Server).handleHubClientPy, bufferHead: true},
	{pattern: "/v1/environments/register", methods: postMethods, handle: (*Server).handleEnvironmentRegister},
	{pattern: "/v1/environments/pairing", methods: postMethods, handle: (*Server).handleEnvironmentPairingCreate},
	{pattern: "/v1/environments/pair", methods: postMethods, handle: (*Server).handleEnvironmentPair},
	{pattern: "/v1/tools/{name}", methods: postMethods, handle: (*Server).handleToolHTTP},
	{pattern: "/v1/relay/register", methods: postMethods, handle: (*Server).handleRelayRegister},
	{pattern: "/v1/relay/poll", methods: postMethods, handle: (*Server).handleRelayPoll},
	{pattern: "/v1/relay/result", methods: postMethods, handle: (*Server).handleRelayResult},
	{pattern: "/.well-known/agent-card.json", methods: getHeadMethods, handle: (*Server).handleA2ACard, bufferHead: true},
	{pattern: "/a2a", methods: postMethods, handle: (*Server).handleA2A},
	{pattern: "/mcp", methods: mcpMethods, handle: (*Server).handleMCP},
}

func (route *publicRoute) allows(method string) bool {
	for _, allowed := range route.methods {
		if allowed == method {
			return true
		}
	}
	return false
}

func (route *publicRoute) allowHeader() string {
	return strings.Join(route.methods, ", ")
}

func matchPublicRoute(path string) (*publicRoute, map[string]string) {
	for i := range publicRoutes {
		if params, ok := screenPatternMatch(publicRoutes[i].pattern, path); ok {
			return &publicRoutes[i], params
		}
	}
	return nil, nil
}

// servePublic reproduces Starlette's Router.app for the non-/api routes: exact matches handle by
// method, path matches with a disallowed method become plain 405, and unmatched paths first try
// Starlette's trailing-slash redirect (any route match including partial) before plain 404.
// ServeMux path cleaning is intentionally bypassed so // and dot segments stay unmatched.
func (s *Server) servePublic(w http.ResponseWriter, r *http.Request) {
	path := r.URL.Path
	if route, params := matchPublicRoute(path); route != nil {
		if !route.allows(r.Method) {
			writePublicPlain(w, r, http.StatusMethodNotAllowed, "Method Not Allowed", route.allowHeader())
			return
		}
		for name, value := range params {
			r.SetPathValue(name, value)
		}
		if r.Method == http.MethodHead && route.bufferHead {
			hw := &screenHeadWriter{ResponseWriter: w}
			route.handle(s, hw, r)
			hw.finish()
			return
		}
		route.handle(s, w, r)
		return
	}
	if path != "/" {
		target := path + "/"
		if strings.HasSuffix(path, "/") {
			target = strings.TrimRight(path, "/")
		}
		if target != "" {
			if route, _ := matchPublicRoute(target); route != nil {
				writeScreenRedirect(w, r, target)
				return
			}
		}
	}
	writePublicPlain(w, r, http.StatusNotFound, "Not Found", "")
}

func writePublicPlain(w http.ResponseWriter, r *http.Request, status int, body, allow string) {
	if allow != "" {
		w.Header().Set("Allow", allow)
	}
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Content-Length", strconv.Itoa(len(body)))
	w.WriteHeader(status)
	if r.Method != http.MethodHead {
		_, _ = io.WriteString(w, body)
	}
}

func (s *Server) handleMCP(w http.ResponseWriter, r *http.Request) {
	s.mcp.ServeHTTP(w, r)
}
