//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"testing"
)

func TestManagedAccountsAndRevocation(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, d, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, d, csrf, now); e != nil {
		t.Fatal(e)
	}
	id, e := s.CreateAccount(ctx, d, "operator", "user", "fixture-user-hash", now)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = s.CreateAccount(ctx, d, "operator", "user", "fixture-user-hash", now); !errors.Is(e, ErrAccountConflict) {
		t.Fatal("duplicate account", e)
	}
	user := Credential{id, "fixture-user-hash"}
	ud := [32]byte{22}
	if e = s.IssueSession(ctx, user, ud, csrf, now); e != nil {
		t.Fatal(e)
	}
	if _, e = s.ListAccounts(ctx, ud, 0, now); !errors.Is(e, ErrForbidden) {
		t.Fatal("user listed accounts", e)
	}
	if _, e = s.CreateAccount(ctx, ud, "escalation", "admin", "hash", now); !errors.Is(e, ErrForbidden) {
		t.Fatal("user created admin", e)
	}
	if e = s.ChangeAccount(ctx, d, c.ID, "user", false, "", false, now); !errors.Is(e, ErrForbidden) {
		t.Fatal("self demotion", e)
	}
	if e = s.ChangeAccount(ctx, d, id, "user", false, "", false, now); e != nil {
		t.Fatal(e)
	}
	if _, e = s.ResolveSession(ctx, ud, now); !errors.Is(e, ErrSessionInvalid) {
		t.Fatal("disabled session", e)
	}
	if e = s.ChangeAccount(ctx, d, id, "user", true, "", false, now); e != nil {
		t.Fatal(e)
	}
	if e = s.IssueSession(ctx, user, ud, csrf, now); e != nil {
		t.Fatal(e)
	}
	if e = s.ChangeOwnPassword(ctx, ud, "wrong", "new", now); !errors.Is(e, ErrSessionInvalid) {
		t.Fatal("stale password accepted", e)
	}
	if e = s.ChangeOwnPassword(ctx, ud, user.PasswordHash, "new-hash", now); e != nil {
		t.Fatal(e)
	}
	if _, e = s.ResolveSession(ctx, ud, now); !errors.Is(e, ErrSessionInvalid) {
		t.Fatal("changed password retained session", e)
	}
	v, e := s.ListAccounts(ctx, d, 0, now)
	if e != nil || len(v) != 2 {
		t.Fatal("account listing", e)
	}
	a, e := s.ListAudit(ctx, d, 0, now)
	if e != nil || len(a) < 5 {
		t.Fatal("audit listing", e)
	}
}
