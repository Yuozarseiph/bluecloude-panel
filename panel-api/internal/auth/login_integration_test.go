//go:build linux && phase1_auth

package auth

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"hosting-panel/panel-api/internal/storage"
)

func TestLoginLifecycle(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	s, err := storage.Open(ctx, dir)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	password := []byte("a long test-only passphrase")
	if _, err := BootstrapAdmin(ctx, s, "admin", password); err != nil {
		t.Fatal(err)
	}
	a := NewLoginService(s)
	if _, err := a.Login(ctx, "admin", []byte("wrong password")); !errors.Is(err, ErrLoginDenied) {
		t.Fatalf("wrong password: %v", err)
	}
	if _, err := a.Login(ctx, "missing", []byte("identity fixture password")); !errors.Is(err, ErrLoginDenied) {
		t.Fatalf("dummy match: %v", err)
	}
	token, err := a.Login(ctx, "ADMIN", password)
	if err != nil {
		t.Fatal(err)
	}
	second, err := a.Login(ctx, "admin", password)
	if err != nil || second == token {
		t.Fatalf("rotation: %v", err)
	}
	one, err := a.Resolve(ctx, token)
	if err != nil || one.Role != "admin" || one.Login != "admin" {
		t.Fatalf("resolve: %v", err)
	}
	two, err := a.Resolve(ctx, second)
	if err != nil || two.CSRF == one.CSRF {
		t.Fatal("CSRF not unique")
	}
	// Query the actual SQLite record: only the digest is stored.
	db, err := sql.Open("sqlite", filepath.Join(dir, "panel.sqlite3"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	d, err := SessionDigest(token)
	if err != nil {
		t.Fatal(err)
	}
	var n int
	if err = db.QueryRow(`SELECT count(*) FROM sessions WHERE token_digest=?`, d[:]).Scan(&n); err != nil || n != 1 {
		t.Fatal("digest not stored")
	}
	if err = db.QueryRow(`SELECT count(*) FROM sessions WHERE token_digest=?`, []byte(token)).Scan(&n); err != nil || n != 0 {
		t.Fatal("raw bearer stored")
	}
	if err = a.Logout(ctx, token); err != nil {
		t.Fatal(err)
	}
	if _, err = a.Resolve(ctx, token); !errors.Is(err, storage.ErrSessionInvalid) {
		t.Fatal("revoked bearer accepted")
	}
	if _, err = a.Resolve(ctx, second); err != nil {
		t.Fatal("unrelated session revoked")
	}
	for i := 0; i < 2; i++ {
		_, err = a.Login(ctx, "admin", []byte("wrong password"))
		if !errors.Is(err, ErrLoginDenied) {
			t.Fatalf("admitted attempt: %v", err)
		}
	}
	if _, err = a.Login(ctx, "admin", password); !errors.Is(err, ErrLoginThrottled) {
		t.Fatal("account limit not enforced")
	}
	if err = db.QueryRow(`SELECT count(*) FROM audit_events WHERE event_code='auth.login' AND outcome='failure'`).Scan(&n); err != nil || n != 4 {
		t.Fatalf("failed audit count: %d %v", n, err)
	}
}
