//go:build linux && phase1_auth && sqlite_integration

package api

import (
	"context"
	"encoding/json"
	"io"
	"log"
	"os"
	"testing"
	"testing/fstest"

	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	_ "modernc.org/sqlite"
)

func TestRealManagementHTTP(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	if e := os.Chmod(dir, 0700); e != nil {
		t.Fatal(e)
	}
	s, e := storage.Open(ctx, dir)
	if e != nil {
		t.Fatal(e)
	}
	defer s.Close()
	if _, e = auth.BootstrapAdmin(ctx, s, "admin", []byte("independent admin fixture passphrase")); e != nil {
		t.Fatal(e)
	}
	h := NewAuthenticated(&testAuthPinger{}, fstest.MapFS{"index.html": {Data: []byte("shell")}}, log.New(io.Discard, "", 0), auth.NewLoginService(s), NewManager(s, dir))
	login := func(body string) (string, string) {
		t.Helper()
		r := authRequest(h, "POST", loginPath, body, "", origin, "", "same-origin", "application/json")
		mustCode(t, r, 200)
		token := r.Result().Cookies()[0].Value
		r = authRequest(h, "GET", sessionPath, "", token, "", "", "same-origin", "")
		mustCode(t, r, 200)
		var v map[string]any
		if e := json.Unmarshal(r.Body.Bytes(), &v); e != nil {
			t.Fatal(e)
		}
		return token, v["csrf_token"].(string)
	}
	admin, csrf := login(`{"login":"admin","password":"independent admin fixture passphrase"}`)
	path := "/api/v1/admin/users/create"
	body := `{"login":"operator","password":"independent user fixture passphrase","role":"user"}`
	mustCode(t, authRequest(h, "POST", path, body, admin, origin, "", "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", path, body, admin, "https://foreign.example", csrf, "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", path, body, admin, origin, csrf, "same-origin", "application/json"), 201)
	user, ucsrf := login(`{"login":"operator","password":"independent user fixture passphrase"}`)
	for _, path := range []string{"/api/v1/admin/users", "/api/v1/admin/audit", "/api/v1/admin/metrics", "/api/v1/agent/ping"} {
		mustCode(t, authRequest(h, "GET", path, "", user, "", "", "same-origin", ""), 403)
	}
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/users/update", `{"id":2,"role":"admin","enabled":true}`, user, origin, ucsrf, "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/users/update", `{"id":1,"role":"user","enabled":false}`, admin, origin, csrf, "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/users/update", `{"id":2,"role":"user","enabled":false}`, admin, origin, csrf, "same-origin", "application/json"), 200)
	mustCode(t, authRequest(h, "GET", sessionPath, "", user, "", "", "same-origin", ""), 401)
	mustCode(t, authRequest(h, "GET", "/api/v1/admin/users", "", admin, "", "", "same-origin", ""), 200)
	mustCode(t, authRequest(h, "GET", "/api/v1/admin/audit", "", admin, "", "", "same-origin", ""), 200)
	mustCode(t, authRequest(h, "GET", "/api/v1/admin/metrics", "", admin, "", "", "same-origin", ""), 200)
	role := `{"name":"support","metrics":true,"domains":true,"audit":false}`
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/roles/create", role, admin, origin, "", "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/roles/create", role, admin, origin, csrf, "same-origin", "application/json"), 200)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/users/update", `{"id":2,"role":"custom:support","enabled":true}`, admin, origin, csrf, "same-origin", "application/json"), 200)
	custom, customCSRF := login(`{"login":"operator","password":"independent user fixture passphrase"}`)
	mustCode(t, authRequest(h, "GET", "/api/v1/admin/metrics", "", custom, "", "", "same-origin", ""), 200)
	mustCode(t, authRequest(h, "GET", "/api/v1/admin/audit", "", custom, "", "", "same-origin", ""), 403)
	mustCode(t, authRequest(h, "GET", "/api/v1/admin/users", "", custom, "", "", "same-origin", ""), 403)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/roles/update", role, custom, origin, customCSRF, "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/preview-sites/create", `{"domain":"denied.test"}`, custom, origin, customCSRF, "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/preview-sites/create", `{"domain":"invalid.com"}`, admin, origin, csrf, "same-origin", "application/json"), 400)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/preview-sites/create", `{"domain":"denied.test"}`, admin, origin, "", "same-origin", "application/json"), 403)
	mustCode(t, authRequest(h, "POST", "/api/v1/admin/roles/update", `{"name":"support","metrics":false,"domains":false,"audit":true}`, admin, origin, csrf, "same-origin", "application/json"), 200)
	mustCode(t, authRequest(h, "GET", sessionPath, "", custom, "", "", "same-origin", ""), 401)
}
