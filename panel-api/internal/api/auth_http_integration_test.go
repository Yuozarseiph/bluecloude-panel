//go:build linux && phase1_auth && sqlite_integration

package api

import (
	"context"
	"encoding/json"
	"os"
	"testing"

	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	_ "modernc.org/sqlite"
)

func TestRealAuthHTTP(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	s, err := storage.Open(ctx, dir)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if s != nil {
			_ = s.Close()
		}
	}()
	if _, err = auth.BootstrapAdmin(ctx, s, "admin", []byte("independent HTTP fixture passphrase")); err != nil {
		t.Fatal(err)
	}
	h, _ := authFixture(auth.NewLoginService(s))
	mustCode(t, authRequest(h, "POST", loginPath, loginBody, "", origin, "", "same-origin", "application/json"), 401)
	body := `{"login":"admin","password":"independent HTTP fixture passphrase"}`
	w := authRequest(h, "POST", loginPath, body, "", origin, "", "same-origin", "application/json")
	mustCode(t, w, 200)
	token := w.Result().Cookies()[0].Value
	if err = s.Close(); err != nil {
		t.Fatal(err)
	}
	s = nil
	s, err = storage.Open(ctx, dir)
	if err != nil {
		t.Fatal(err)
	}
	h, _ = authFixture(auth.NewLoginService(s))
	w = authRequest(h, "GET", sessionPath, "", token, "", "", "same-origin", "")
	mustCode(t, w, 200)
	var v map[string]any
	if err = json.Unmarshal(w.Body.Bytes(), &v); err != nil {
		t.Fatal(err)
	}
	mustCode(t, authRequest(h, "POST", logoutPath, `{}`, token, origin, v["csrf_token"].(string), "same-origin", "application/json"), 200)
	mustCode(t, authRequest(h, "GET", sessionPath, "", token, "", "", "same-origin", ""), 401)
}
