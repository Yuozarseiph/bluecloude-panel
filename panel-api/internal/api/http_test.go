package api

import (
	"context"
	"errors"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"testing"
	"testing/fstest"
)

type fakePing struct{ fail bool }

func (p fakePing) Ping(context.Context) (map[string]any, error) {
	if p.fail {
		return nil, errors.New("offline")
	}
	return map[string]any{"status": "ok", "agent_version": "0.2.0"}, nil
}
func TestRoutes(t *testing.T) {
	assets := fstest.MapFS{"index.html": {Data: []byte("<div id=\"root\"></div>")}, "assets/app.js": {Data: []byte("console.log(1)")}}
	for _, c := range []struct {
		method, path, host, site string
		status                   int
		fail                     bool
	}{
		{"GET", "/", "localhost:8443", "", 200, false},
		{"GET", "/assets/app.js", "localhost:8443", "", 200, false},
		{"GET", "/api/v1/health", "127.0.0.1:8443", "", 200, false},
		{"GET", "/api/v1/agent/ping", "localhost:8443", "", 200, false},
		{"GET", "/api/v1/agent/ping", "localhost:8443", "", 503, true},
		{"GET", "/api/unknown", "localhost:8443", "", 404, false},
		{"GET", "/.env", "localhost:8443", "", 404, false},
		{"GET", "/index.php", "localhost:8443", "", 404, false},
		{"GET", "/", "evil.example", "", 403, false},
		{"GET", "/api/v1/agent/ping", "localhost:8443", "cross-site", 403, false},
		{"POST", "/api/v1/agent/ping", "localhost:8443", "", 405, false},
	} {
		t.Run(c.method+c.path+c.host+c.site, func(t *testing.T) {
			r := httptest.NewRequest(c.method, "http://"+c.host+c.path, nil)
			r.Header.Set("Sec-Fetch-Site", c.site)
			w := httptest.NewRecorder()
			New(fakePing{c.fail}, assets, log.New(io.Discard, "", 0)).ServeHTTP(w, r)
			if w.Code != c.status {
				t.Fatalf("status %d want %d: %s", w.Code, c.status, w.Body.String())
			}
			if w.Header().Get("X-Content-Type-Options") != "nosniff" {
				t.Fatal("missing security header")
			}
		})
	}
}

var _ http.Handler = New(fakePing{}, fstest.MapFS{}, log.New(io.Discard, "", 0))

func TestCrossSiteNavigation(t *testing.T) {
	assets := fstest.MapFS{"index.html": {Data: []byte("<div id=\"root\"></div>")}, "assets/app.js": {Data: []byte("console.log(1)")}}
	for _, c := range []struct {
		method, path, host, site, mode, dest string
		want                                 int
	}{
		{"GET", "/", "localhost:8443", "cross-site", "navigate", "document", 200},
		{"GET", "/", "127.0.0.1:8443", "cross-site", "navigate", "document", 200},
		{"GET", "/", "localhost:8443", "cross-site", "navigate", "iframe", 403},
		{"GET", "/", "localhost:8443", "cross-site", "cors", "empty", 403},
		{"GET", "/", "localhost:8443", "cross-site", "", "", 403},
		{"POST", "/", "localhost:8443", "cross-site", "navigate", "document", 403},
		{"GET", "/api/v1/health", "localhost:8443", "cross-site", "navigate", "document", 403},
		{"GET", "/api/v1/agent/ping", "localhost:8443", "cross-site", "navigate", "document", 403},
		{"GET", "/assets/app.js", "localhost:8443", "cross-site", "no-cors", "script", 403},
		{"GET", "/", "evil.example", "cross-site", "navigate", "document", 403},
		{"GET", "/api/v1/health", "localhost:8443", "same-origin", "cors", "empty", 200},
		{"GET", "/", "localhost:8443", "none", "navigate", "document", 200},
	} {
		t.Run(c.method+"/"+c.path+"/"+c.host+"/"+c.site+"/"+c.mode+"/"+c.dest, func(t *testing.T) {
			r := httptest.NewRequest(c.method, "https://"+c.host+c.path, nil)
			r.Header.Set("Sec-Fetch-Site", c.site)
			r.Header.Set("Sec-Fetch-Mode", c.mode)
			r.Header.Set("Sec-Fetch-Dest", c.dest)
			w := httptest.NewRecorder()
			New(fakePing{}, assets, log.New(io.Discard, "", 0)).ServeHTTP(w, r)
			if w.Code != c.want {
				t.Fatalf("status %d want %d: %s", w.Code, c.want, w.Body.String())
			}
			if w.Header().Get("X-Frame-Options") != "DENY" {
				t.Fatal("missing framing protection")
			}
		})
	}
}
