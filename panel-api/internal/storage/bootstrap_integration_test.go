//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"sync"
	"testing"
)

func TestBootstrapConcurrentAndPersistence(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	a := testOpen(t, dir)
	b := testOpen(t, dir)
	start := make(chan struct{})
	results := make(chan error, 2)
	var wg sync.WaitGroup
	for i, s := range []*Store{a, b} {
		wg.Add(1)
		go func(i int, s *Store) {
			defer wg.Done()
			<-start
			_, err := s.CreateInitialAdmin(ctx, []string{"admin-one", "admin-two"}[i], "fixture-only-hash")
			results <- err
		}(i, s)
	}
	close(start)
	wg.Wait()
	close(results)
	success, closed := 0, 0
	for err := range results {
		if err == nil {
			success++
		} else if errors.Is(err, ErrBootstrapClosed) {
			closed++
		} else {
			t.Fatal(err)
		}
	}
	if success != 1 || closed != 1 {
		t.Fatalf("success=%d closed=%d", success, closed)
	}
	if err := a.Close(); err != nil {
		t.Fatal(err)
	}
	if err := b.Close(); err != nil {
		t.Fatal(err)
	}
	c := testOpen(t, dir)
	var n int
	if err := c.db.QueryRowContext(ctx, `SELECT count(*) FROM users WHERE role='admin' AND enabled=1`).Scan(&n); err != nil || n != 1 {
		t.Fatalf("admin count %d: %v", n, err)
	}
	if err := c.db.QueryRowContext(ctx, `SELECT count(*) FROM audit_events a JOIN users u ON a.target_user_id=u.id WHERE a.actor_user_id IS NULL AND a.event_code='auth.bootstrap' AND a.outcome='success'`).Scan(&n); err != nil || n != 1 {
		t.Fatalf("audit count %d: %v", n, err)
	}
	if _, err := c.CreateInitialAdmin(ctx, "another-admin", "fixture-only-hash"); !errors.Is(err, ErrBootstrapClosed) {
		t.Fatalf("repeat: %v", err)
	}
}
func TestBootstrapAuditRollback(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	if _, err := s.db.ExecContext(ctx, `CREATE TRIGGER reject_bootstrap_audit BEFORE INSERT ON audit_events BEGIN SELECT RAISE(ABORT,'fixture'); END`); err != nil {
		t.Fatal(err)
	}
	if _, err := s.CreateInitialAdmin(ctx, "admin", "fixture-only-hash"); err == nil {
		t.Fatal("bootstrap succeeded despite audit failure")
	}
	for _, query := range []string{`SELECT count(*) FROM users`, `SELECT count(*) FROM audit_events`} {
		var n int
		if err := s.db.QueryRowContext(ctx, query).Scan(&n); err != nil || n != 0 {
			t.Fatalf("rollback count %d: %v", n, err)
		}
	}
	if _, err := s.db.ExecContext(ctx, `DROP TRIGGER reject_bootstrap_audit`); err != nil {
		t.Fatal(err)
	}
	if _, err := s.CreateInitialAdmin(ctx, "admin", "fixture-only-hash"); err != nil {
		t.Fatal(err)
	}
}
func TestBootstrapRejectsExistingNonAdmin(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	if _, err := s.db.ExecContext(ctx, `INSERT INTO users(login_name,password_hash,role,created_at,updated_at) VALUES ('ordinary','fixture','user',1,1)`); err != nil {
		t.Fatal(err)
	}
	if _, err := s.CreateInitialAdmin(ctx, "admin", "fixture-only-hash"); !errors.Is(err, ErrBootstrapClosed) {
		t.Fatalf("existing user: %v", err)
	}
}

func TestBootstrapState(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	check := func(users, admins int) {
		t.Helper()
		u, a, err := s.BootstrapState(ctx)
		if err != nil || u != users || a != admins {
			t.Fatalf("bootstrap state: %d %d %v", u, a, err)
		}
	}
	check(0, 0)
	if _, err := s.CreateInitialAdmin(ctx, "admin", "fixture-only-hash"); err != nil {
		t.Fatal(err)
	}
	check(1, 1)
	if _, err := s.db.ExecContext(ctx, `UPDATE users SET enabled=0 WHERE login_name='admin'`); err != nil {
		t.Fatal(err)
	}
	check(1, 0)
}
