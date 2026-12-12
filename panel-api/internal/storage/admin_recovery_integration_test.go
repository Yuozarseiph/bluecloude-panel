//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestLocalAdminRecovery(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, d, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, d, csrf, now); e != nil {
		t.Fatal(e)
	}
	if _, e := s.CreateAccount(ctx, d, "operator", "user", "old-user-hash", now); e != nil {
		t.Fatal(e)
	}
	for _, login := range []string{"operator", "nonexistent"} {
		if _, e := s.RecoverAdministrator(ctx, login, "new-hash", now); !errors.Is(e, ErrAccountNotFound) {
			t.Fatalf("recovered non-admin: %v", e)
		}
	}
	var name string
	if e := s.db.QueryRowContext(ctx, `SELECT login_name FROM users WHERE id=?`, c.ID).Scan(&name); e != nil {
		t.Fatal(e)
	}
	// Audit failure must roll back both the password and session revocation.
	if _, e := s.db.ExecContext(ctx, `CREATE TRIGGER reject_local_recovery BEFORE INSERT ON audit_events WHEN NEW.event_code='auth.local_admin_recovery' BEGIN SELECT RAISE(ABORT,'test'); END`); e != nil {
		t.Fatal(e)
	}
	if _, e := s.RecoverAdministrator(ctx, name, "new-hash", now); e == nil {
		t.Fatal("audit failure ignored")
	}
	if _, e := s.ResolveSession(ctx, d, now); e != nil {
		t.Fatal("session revoked after rollback", e)
	}
	if _, e := s.db.ExecContext(ctx, `DROP TRIGGER reject_local_recovery`); e != nil {
		t.Fatal(e)
	}
	id, e := s.RecoverAdministrator(ctx, name, "new-hash", now)
	if e != nil || id != c.ID {
		t.Fatal(id, e)
	}
	if _, e := s.ResolveSession(ctx, d, now); !errors.Is(e, ErrSessionInvalid) {
		t.Fatal("old session survived", e)
	}
	var hash string
	if e := s.db.QueryRowContext(ctx, `SELECT password_hash FROM users WHERE id=?`, id).Scan(&hash); e != nil || hash != "new-hash" {
		t.Fatal("new password missing", e)
	}
	var count int
	if e := s.db.QueryRowContext(ctx, `SELECT COUNT(*) FROM audit_events WHERE event_code='auth.local_admin_recovery' AND actor_user_id IS NULL AND target_user_id=?`, id).Scan(&count); e != nil || count != 1 {
		t.Fatal("missing recovery audit", e)
	}
	if _, e := s.db.ExecContext(ctx, `UPDATE users SET enabled=0 WHERE id=?`, id); e != nil {
		t.Fatal(e)
	}
	if _, e := s.RecoverAdministrator(ctx, name, "third-hash", now); !errors.Is(e, ErrAccountNotFound) {
		t.Fatal("disabled account recovered", e)
	}
}

func TestRecoveryOpenNeverCreatesOrMigrates(t *testing.T) {
	ctx := testContext(t)
	empty := privateTempDir(t)
	if s, e := OpenCurrent(ctx, empty); e == nil {
		s.Close()
		t.Fatal("created database")
	}
	if _, e := os.Lstat(filepath.Join(empty, databaseName)); !os.IsNotExist(e) {
		t.Fatal("database unexpectedly created", e)
	}
	old := privateTempDir(t)
	s := testOpenHistorical(t, old, 10)
	if opened, e := OpenCurrent(ctx, old); e == nil {
		opened.Close()
		t.Fatal("old schema accepted")
	}
	if n, e := s.SchemaVersion(ctx); e != nil || n != 10 {
		t.Fatal("old schema changed", n, e)
	}
	current := privateTempDir(t)
	active := testOpen(t, current)
	opened, e := OpenCurrent(ctx, current)
	if e != nil {
		t.Fatal(e)
	}
	opened.Close()
	if _, e := active.db.ExecContext(ctx, `UPDATE schema_migrations SET checksum=? WHERE version=11`, strings.Repeat("0", 64)); e != nil {
		t.Fatal(e)
	}
	if opened, e := OpenCurrent(ctx, current); e == nil {
		opened.Close()
		t.Fatal("changed ledger accepted")
	}
}
