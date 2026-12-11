package api

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"testing/fstest"

	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
)

type testIdentity struct {
	tokens   map[string]storage.Session
	loginErr error
	role     string
	calls    int
}

func (s *testIdentity) Login(_ context.Context, login string, pw []byte) (string, error) {
	s.calls++
	if s.loginErr != nil {
		return "", s.loginErr
	}
	if login != "admin" || string(pw) != "fixture" {
		return "", auth.ErrLoginDenied
	}
	token, _, err := auth.NewSessionToken()
	if err != nil {
		return "", err
	}
	v := storage.Session{UserID: 1, Login: login, Role: s.role, AbsoluteExpiresAt: 100, IdleExpiresAt: 50}
	v.CSRF[0] = 42
	s.tokens[token] = v
	return token, nil
}
func (s *testIdentity) Resolve(_ context.Context, t string) (storage.Session, error) {
	v, ok := s.tokens[t]
	if !ok {
		return v, storage.ErrSessionInvalid
	}
	return v, nil
}
func (s *testIdentity) Logout(_ context.Context, t string) error { delete(s.tokens, t); return nil }

type testAuthPinger struct{ calls int }

func (p *testAuthPinger) Ping(context.Context) (map[string]any, error) {
	p.calls++
	return map[string]any{"status": "ok", "agent_version": "0.2.0"}, nil
}
func authFixture(i Identity) (http.Handler, *testAuthPinger) {
	p := &testAuthPinger{}
	return NewAuthenticated(p, fstest.MapFS{"index.html": {Data: []byte("<html>dashboard shell</html>")}}, log.New(io.Discard, "", 0), i), p
}
func authRequest(h http.Handler, method, path, body, token, origin, csrf, site, ctype string) *httptest.ResponseRecorder {
	r := httptest.NewRequest(method, "https://localhost:8443"+path, strings.NewReader(body))
	if token != "" {
		r.AddCookie(&http.Cookie{Name: sessionCookie, Value: token})
	}
	if origin != "" {
		r.Header.Set("Origin", origin)
	}
	if csrf != "" {
		r.Header.Set("X-CSRF-Token", csrf)
	}
	if site != "" {
		r.Header.Set("Sec-Fetch-Site", site)
	}
	if ctype != "" {
		r.Header.Set("Content-Type", ctype)
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}

const origin = "https://localhost:8443"
const loginPath = "/api/v1/auth/login"
const sessionPath = "/api/v1/auth/session"
const logoutPath = "/api/v1/auth/logout"
const loginBody = `{"login":"admin","password":"fixture"}`

func mustCode(t *testing.T, w *httptest.ResponseRecorder, want int) {
	t.Helper()
	if w.Code != want {
		t.Fatalf("status %d want %d: %s", w.Code, want, w.Body.String())
	}
}
func TestAuthHTTPBoundaries(t *testing.T) {
	i := &testIdentity{tokens: map[string]storage.Session{}, role: "admin"}
	h, p := authFixture(i)
	for _, tc := range []struct {
		method, path, body, origin, site, ctype string
		want                                    int
	}{
		{"GET", "/api/v1/health", "", "", "", "", 200}, {"GET", "/api/v1/agent/ping", "", "", "", "", 401}, {"GET", "/api/v1/unknown", "", "", "", "", 401},
		{"GET", sessionPath, "", "", "", "", 401}, {"GET", loginPath, "", "", "", "", 405},
		{"POST", loginPath, loginBody, "", "", "application/json", 403}, {"POST", loginPath, loginBody, "https://evil.example", "", "application/json", 403},
		{"POST", loginPath, loginBody, origin, "cross-site", "application/json", 403}, {"POST", loginPath, loginBody, origin, "same-site", "application/json", 403},
		{"POST", loginPath, loginBody, origin, "same-origin", "text/plain", 415}, {"POST", loginPath, loginBody + "{}", origin, "same-origin", "application/json", 400},
		{"POST", loginPath, `{"login":"admin","password":"fixture","role":"admin"}`, origin, "same-origin", "application/json", 400},
		{"POST", loginPath, `{"login":"` + strings.Repeat("a", 5000) + `"}`, origin, "same-origin", "application/json", 413},
		{"POST", loginPath, `null`, origin, "same-origin", "application/json", 400},
	} {
		t.Run(tc.method+tc.path+tc.site+tc.ctype+tc.origin, func(t *testing.T) {
			mustCode(t, authRequest(h, tc.method, tc.path, tc.body, "", tc.origin, "", tc.site, tc.ctype), tc.want)
		})
	}
	if p.calls != 0 || i.calls != 0 {
		t.Fatal("rejected requests reached backend")
	}
	for _, url := range []string{"http://localhost:8443/api/v1/health", "https://evil.example/api/v1/health"} {
		r := httptest.NewRequest("GET", url, nil)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		mustCode(t, w, 403)
	}
	r := httptest.NewRequest("GET", origin+"/", nil)
	r.Header.Set("Sec-Fetch-Site", "cross-site")
	r.Header.Set("Sec-Fetch-Mode", "navigate")
	r.Header.Set("Sec-Fetch-Dest", "document")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	mustCode(t, w, 200)
}
func TestAuthHTTPSessionLifecycle(t *testing.T) {
	i := &testIdentity{tokens: map[string]storage.Session{}, role: "admin"}
	h, p := authFixture(i)
	login := func(old string) *http.Cookie {
		w := authRequest(h, "POST", loginPath, loginBody, old, origin, "", "same-origin", "application/json")
		mustCode(t, w, 200)
		cookies := w.Result().Cookies()
		if len(cookies) != 1 {
			t.Fatal("expected one session cookie")
		}
		c := cookies[0]
		if c.Name != sessionCookie || !c.Secure || !c.HttpOnly || c.SameSite != http.SameSiteLaxMode || c.Path != "/" || c.Domain != "" || c.MaxAge != 43200 || strings.Contains(w.Body.String(), c.Value) {
			t.Fatal("unsafe session cookie")
		}
		return c
	}
	first := login("")
	second := login(first.Value)
	if first.Value == second.Value {
		t.Fatal("session not rotated")
	}
	mustCode(t, authRequest(h, "GET", sessionPath, "", first.Value, "", "", "", ""), 401)
	w := authRequest(h, "GET", sessionPath, "", second.Value, "", "", "same-origin", "")
	mustCode(t, w, 200)
	if w.Header().Get("Cache-Control") != "no-store" {
		t.Fatal("session cache enabled")
	}
	var obj map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &obj); err != nil {
		t.Fatal(err)
	}
	if len(obj) != 6 || obj["role"] != "admin" || obj["login"] != "admin" {
		t.Fatal("unexpected session response")
	}
	csrf := obj["csrf_token"].(string)
	if b, err := base64.RawURLEncoding.DecodeString(csrf); err != nil || len(b) != 32 {
		t.Fatal("bad CSRF token")
	}
	mustCode(t, authRequest(h, "GET", "/api/v1/agent/ping", "", second.Value, "", "", "same-origin", ""), 200)
	if p.calls != 1 {
		t.Fatal("agent not invoked")
	}
	mustCode(t, authRequest(h, "POST", logoutPath, `{}`, second.Value, origin, "wrong", "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", logoutPath, `{}`, second.Value, "https://other.example", csrf, "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "GET", sessionPath, "", second.Value, "", "", "cross-site", ""), 403)
	w = authRequest(h, "POST", logoutPath, `{}`, second.Value, origin, csrf, "same-origin", "application/json")
	mustCode(t, w, 200)
	c := w.Result().Cookies()[0]
	if c.MaxAge >= 0 || !c.Secure || !c.HttpOnly {
		t.Fatal("cookie not removed")
	}
	mustCode(t, authRequest(h, "GET", sessionPath, "", second.Value, "", "", "", ""), 401)
	i.role = "user"
	third := login("")
	mustCode(t, authRequest(h, "GET", "/api/v1/agent/ping", "", third.Value, "", "", "", ""), 403)
	if p.calls != 1 {
		t.Fatal("nonadmin reached agent")
	}
	i.loginErr = auth.ErrLoginThrottled
	w = authRequest(h, "POST", loginPath, loginBody, "", origin, "", "same-origin", "application/json")
	mustCode(t, w, 429)
	if w.Header().Get("Retry-After") == "" {
		t.Fatal("retry header absent")
	}
}
