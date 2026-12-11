//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"testing"
	"time"
)

func fixtureSession(t *testing.T, s *Store) (Credential, [32]byte, [32]byte, time.Time) {
	t.Helper()
	id, err := s.CreateInitialAdmin(testContext(t), "admin", "fixture-hash")
	if err != nil {
		t.Fatal(err)
	}
	return Credential{id, "fixture-hash"}, [32]byte{1}, [32]byte{2}, time.Unix(2000000000, 0)
}
func TestSessionPersistenceExpiryAndRole(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	c, d, csrf, now := fixtureSession(t, s)
	if err := s.IssueSession(ctx, c, d, csrf, now); err != nil {
		t.Fatal(err)
	}
	if err := s.Close(); err != nil {
		t.Fatal(err)
	}
	s = testOpen(t, dir)
	v, err := s.ResolveSession(ctx, d, now.Add(time.Minute))
	if err != nil || v.CSRF != csrf || v.Role != "admin" || v.IdleExpiresAt != now.Add(31*time.Minute).Unix() {
		t.Fatalf("reopen/idle: %v", err)
	}
	if _, err = s.ResolveSession(ctx, d, now); !errors.Is(err, ErrSessionInvalid) {
		t.Fatal("clock regression not denied")
	}
	if _, err = s.db.ExecContext(ctx, `UPDATE users SET role='user' WHERE id=?`, c.ID); err != nil {
		t.Fatal(err)
	}
	v, err = s.ResolveSession(ctx, d, now.Add(2*time.Minute))
	if err != nil || v.Role != "user" {
		t.Fatal("stale role")
	}
	for at := now.Add(25 * time.Minute); at.Before(now.Add(SessionAbsolute)); at = at.Add(25 * time.Minute) {
		v, err = s.ResolveSession(ctx, d, at)
		if err != nil || v.IdleExpiresAt > now.Add(SessionAbsolute).Unix() {
			t.Fatalf("sliding expiry: %v", err)
		}
	}
	if _, err = s.ResolveSession(ctx, d, now.Add(SessionAbsolute)); !errors.Is(err, ErrSessionInvalid) {
		t.Fatal("absolute boundary")
	}
	d[0] = 3
	if err = s.IssueSession(ctx, c, d, csrf, now); err != nil {
		t.Fatal(err)
	}
	if _, err = s.ResolveSession(ctx, d, now.Add(SessionIdle)); !errors.Is(err, ErrSessionInvalid) {
		t.Fatal("idle boundary")
	}
}
func TestSessionDisableRevokeAndAudit(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, d, csrf, now := fixtureSession(t, s)
	if err := s.IssueSession(ctx, c, d, csrf, now); err != nil {
		t.Fatal(err)
	}
	if _, err := s.db.ExecContext(ctx, `UPDATE users SET enabled=0 WHERE id=?`, c.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.ResolveSession(ctx, d, now); !errors.Is(err, ErrSessionInvalid) {
		t.Fatal("disabled account accepted")
	}
	if err := s.IssueSession(ctx, c, [32]byte{4}, csrf, now); !errors.Is(err, ErrSessionInvalid) {
		t.Fatal("disabled issue accepted")
	}
	if err := s.RevokeSession(ctx, d, now); err != nil {
		t.Fatal(err)
	}
	if err := s.RevokeSession(ctx, d, now); err != nil {
		t.Fatal(err)
	}
	if _, err := s.db.ExecContext(ctx, `UPDATE users SET enabled=1,password_hash='changed' WHERE id=?`, c.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.ResolveSession(ctx, d, now); !errors.Is(err, ErrSessionInvalid) {
		t.Fatal("revoked token accepted")
	}
	if err := s.IssueSession(ctx, c, [32]byte{5}, csrf, now); !errors.Is(err, ErrSessionInvalid) {
		t.Fatal("stale credential accepted")
	}
	var n int
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM audit_events WHERE event_code='auth.logout'`).Scan(&n); err != nil || n != 1 {
		t.Fatal("duplicate logout audit")
	}
}
func TestSessionCapAndAuditRollback(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, _, csrf, now := fixtureSession(t, s)
	if _, err := s.db.ExecContext(ctx, `CREATE TRIGGER reject_login BEFORE INSERT ON audit_events WHEN NEW.event_code='auth.login' BEGIN SELECT RAISE(ABORT,'fixture'); END`); err != nil {
		t.Fatal(err)
	}
	if err := s.IssueSession(ctx, c, [32]byte{99}, csrf, now); err == nil {
		t.Fatal("audit failure allowed login")
	}
	var n int
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM sessions`).Scan(&n); err != nil || n != 0 {
		t.Fatal("issue rollback")
	}
	if _, err := s.db.ExecContext(ctx, `DROP TRIGGER reject_login`); err != nil {
		t.Fatal(err)
	}
	for i := 1; i <= MaxActiveSessions; i++ {
		if err := s.IssueSession(ctx, c, [32]byte{byte(i)}, csrf, now); err != nil {
			t.Fatal(err)
		}
	}
	if err := s.IssueSession(ctx, c, [32]byte{99}, csrf, now); !errors.Is(err, ErrSessionLimit) {
		t.Fatal("cap bypass")
	}
	if _, err := s.db.ExecContext(ctx, `CREATE TRIGGER reject_logout BEFORE INSERT ON audit_events WHEN NEW.event_code='auth.logout' BEGIN SELECT RAISE(ABORT,'fixture'); END`); err != nil {
		t.Fatal(err)
	}
	if err := s.RevokeSession(ctx, [32]byte{1}, now); err == nil {
		t.Fatal("audit failure hidden")
	}
	if _, err := s.ResolveSession(ctx, [32]byte{1}, now); err != nil {
		t.Fatal("revoke rollback")
	}
	if _, err := s.db.ExecContext(ctx, `DROP TRIGGER reject_logout`); err != nil {
		t.Fatal(err)
	}
	if err := s.RevokeSession(ctx, [32]byte{1}, now); err != nil {
		t.Fatal(err)
	}
	if err := s.IssueSession(ctx, c, [32]byte{99}, csrf, now); err != nil {
		t.Fatal("revoked slot not reclaimed")
	}
}
