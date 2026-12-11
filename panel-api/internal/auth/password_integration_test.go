//go:build linux && phase1_auth

package auth

import (
	"context"
	"database/sql"
	"encoding/base64"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"hosting-panel/panel-api/internal/storage"
	_ "modernc.org/sqlite"
)

func TestArgon2KnownVector(t *testing.T) {
	salt := []byte{0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}
	// Independently generated Argon2id v19 fixture (argon2-cffi).
	encoded := phcPrefix + base64.RawStdEncoding.EncodeToString(salt) + "$LhXvu8l8QsJzLCeW7GIAQydlmydOi1EvQFEJnhVj7Wo"
	ok, err := VerifyPassword(context.Background(), []byte("identity fixture password"), encoded)
	if err != nil || !ok {
		t.Fatalf("known vector: %v %v", ok, err)
	}
}
func TestPasswordHashAndVerify(t *testing.T) {
	ctx := context.Background()
	password := []byte("a long test-only passphrase")
	start := time.Now()
	a, err := HashPassword(ctx, "admin", password)
	if err != nil {
		t.Fatal(err)
	}
	t.Logf("Argon2id hash elapsed: %s", time.Since(start))
	b, err := HashPassword(ctx, "admin", password)
	if err != nil {
		t.Fatal(err)
	}
	if a == b || strings.Contains(a, string(password)) {
		t.Fatal("salt or plaintext protection failed")
	}
	for _, fixture := range []struct {
		p    []byte
		want bool
	}{{password, true}, {[]byte("a long wrong passphrase"), false}, {[]byte(strings.Repeat("x", 257)), false}} {
		ok, err := VerifyPassword(ctx, fixture.p, a)
		if err != nil || ok != fixture.want {
			t.Fatalf("verify: %v %v", ok, err)
		}
	}
	if _, err := VerifyPassword(ctx, password, strings.Replace(a, "65536", "9999999", 1)); !errors.Is(err, ErrInvalidHash) {
		t.Fatalf("malformed profile: %v", err)
	}
	if _, err := HashPassword(ctx, "admin", []byte("short")); !errors.Is(err, ErrWeakPassword) {
		t.Fatalf("weak password: %v", err)
	}
}
func TestHashLimiterAndCancellation(t *testing.T) {
	ctx := context.Background()
	for i := 0; i < MaxConcurrentHashes; i++ {
		if err := acquire(ctx); err != nil {
			t.Fatal(err)
		}
		defer release()
	}
	if _, err := HashPassword(ctx, "admin", []byte("a long test-only passphrase")); !errors.Is(err, ErrHashBusy) {
		t.Fatalf("capacity: %v", err)
	}
	canceled, cancel := context.WithCancel(ctx)
	cancel()
	if err := acquire(canceled); !errors.Is(err, context.Canceled) {
		t.Fatalf("cancellation: %v", err)
	}
}
func TestBootstrapStoresOnlyHash(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	s, err := storage.Open(ctx, dir)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	password := []byte("a unique test-only passphrase")
	id, err := BootstrapAdmin(ctx, s, "AdMin", password)
	if err != nil || id <= 0 {
		t.Fatalf("bootstrap: %d %v", id, err)
	}
	if _, err := BootstrapAdmin(ctx, s, "second-admin", password); !errors.Is(err, storage.ErrBootstrapClosed) {
		t.Fatalf("repeat: %v", err)
	}
	// Read-only independent connection for the test; no public hash endpoint.
	u := url.URL{Scheme: "file", Path: filepath.Join(dir, "panel.sqlite3"), RawQuery: "mode=ro"}
	db, err := sql.Open("sqlite", u.String())
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var login, hash, role string
	var enabled int
	if err := db.QueryRowContext(ctx, `SELECT login_name,password_hash,role,enabled FROM users WHERE id=?`, id).Scan(&login, &hash, &role, &enabled); err != nil {
		t.Fatal(err)
	}
	if login != "admin" || role != "admin" || enabled != 1 || strings.Contains(hash, string(password)) {
		t.Fatal("invalid stored administrator")
	}
	if ok, err := VerifyPassword(ctx, password, hash); err != nil || !ok {
		t.Fatalf("stored hash verification: %v %v", ok, err)
	}
}
