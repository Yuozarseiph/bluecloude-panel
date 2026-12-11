package api

import (
	"hosting-panel/panel-api/internal/storage"
	"io"
	"log"
	"net/http/httptest"
	"strings"
	"testing"
	"testing/fstest"
)

func TestPanelHostAndReservation(t *testing.T) {
	p := PanelHost{Domain: "panel.bluecloude.test", Port: 8443}
	for _, host := range []string{"localhost:8443", "127.0.0.1:8443", "panel.bluecloude.test:8443"} {
		if !p.Allows(host) {
			t.Fatal(host)
		}
	}
	for _, host := range []string{"bluecloude.test:8443", "x.panel.bluecloude.test:8443", "panel.bluecloude.test:8444", "panel.bluecloude.test", "localhost:8080", "evil.test:8443", "panel.bluecloude.test:8443@evil.test"} {
		if p.Allows(host) {
			t.Fatal(host)
		}
	}
	for _, domain := range []string{"panel.bluecloude.test", "sub.panel.bluecloude.test"} {
		if !ReservedPanelDomain(domain, p.Domain) {
			t.Fatal(domain)
		}
	}
	for _, domain := range []string{"bluecloude.test", "other.bluecloude.test", "notpanel.bluecloude.test"} {
		if ReservedPanelDomain(domain, p.Domain) {
			t.Fatal(domain)
		}
	}
	for _, domain := range []string{"panel.test", "panel.bluecloude.test"} {
		if !ValidPanelDomain(domain) {
			t.Fatal(domain)
		}
	}
	for _, domain := range []string{"test", ".test", "panel.example.com", "panel..test", "UPPER.test", "x.test\n", "-x.test"} {
		if ValidPanelDomain(domain) {
			t.Fatal(domain)
		}
	}
}

func TestNamedPanelAuthenticationBoundary(t *testing.T) {
	identity := &testIdentity{tokens: map[string]storage.Session{}, role: "admin"}
	h := NewAuthenticatedForHost(fakePing{}, fstest.MapFS{"index.html": {Data: []byte("<html>panel</html>")}}, log.New(io.Discard, "", 0), identity, PanelHost{Domain: "panel.bluecloude.test", Port: 8443})
	for _, tc := range []struct {
		host, path, site string
		code             int
	}{
		{"panel.bluecloude.test:8443", "/", "", 200},
		{"panel.bluecloude.test:8443", "/api/v1/health", "same-origin", 200},
		{"panel.bluecloude.test:8443", "/api/v1/auth/session", "", 401},
		{"bluecloude.test:8443", "/", "", 403},
		{"panel.bluecloude.test:8443", "/api/v1/health", "same-site", 403},
		{"localhost:8443", "/api/v1/health", "", 200},
	} {
		r := httptest.NewRequest("GET", "https://"+tc.host+tc.path, nil)
		r.Header.Set("Sec-Fetch-Site", tc.site)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != tc.code {
			t.Fatalf("%s %s got %d want %d", tc.host, tc.path, w.Code, tc.code)
		}
	}
}

func TestNamedPanelLoginOrigin(t *testing.T) {
	identity := &testIdentity{tokens: map[string]storage.Session{}, role: "admin"}
	h := NewAuthenticatedForHost(fakePing{}, fstest.MapFS{}, log.New(io.Discard, "", 0), identity, PanelHost{Domain: "panel.bluecloude.test", Port: 8443})
	for _, tc := range []struct {
		origin string
		code   int
	}{{"https://bluecloude.test:8443", 403}, {"https://localhost:8443", 403}, {"https://panel.bluecloude.test:8443", 200}} {
		r := httptest.NewRequest("POST", "https://panel.bluecloude.test:8443/api/v1/auth/login", strings.NewReader(`{"login":"admin","password":"fixture"}`))
		r.Header.Set("Origin", tc.origin)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != tc.code {
			t.Fatalf("origin %s got %d want %d", tc.origin, w.Code, tc.code)
		}
	}
	if identity.calls != 1 {
		t.Fatal("foreign origin reached identity service")
	}
}
