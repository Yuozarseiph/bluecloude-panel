//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"testing"
	"time"
)

func TestManagedDomainLifecycle(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, admin, csrf, now := fixtureSession(t, s)
	check := func(e, want error) {
		t.Helper()
		if !errors.Is(e, want) {
			t.Fatalf("got %v, want %v", e, want)
		}
	}
	check(s.IssueSession(ctx, c, admin, csrf, now), nil)
	a, e := s.CreateAccount(ctx, admin, "native-one", "user", "hash", now)
	check(e, nil)
	b, e := s.CreateAccount(ctx, admin, "native-two", "user", "hash", now)
	check(e, nil)
	ad, bd := [32]byte{41}, [32]byte{42}
	check(s.IssueSession(ctx, Credential{a, "hash"}, ad, csrf, now), nil)
	check(s.IssueSession(ctx, Credential{b, "hash"}, bd, csrf, now), nil)
	check(s.PutHostingAccount(ctx, admin, "native-one", 2, now), nil)
	check(s.PutHostingAccount(ctx, admin, "native-two", 2, now), nil)
	first := ManagedDomain{Domain: "native.test", UserID: a, RelativeRoot: "public_html", Primary: true, Mode: "static"}
	v, e := s.BeginManagedDomain(ctx, ad, false, "create", first, now)
	check(e, nil)
	if v.State != "pending" || v.Generation != 1 {
		t.Fatal(v)
	}
	_, e = s.BeginManagedDomain(ctx, bd, false, "retry", v, now)
	check(e, ErrForbidden)
	_, e = s.BeginManagedDomain(ctx, ad, false, "create", first, now)
	check(e, ErrAccountConflict)
	check(s.FinishManagedDomain(ctx, v, false, now), nil)
	v, e = s.BeginManagedDomain(ctx, ad, false, "retry", v, now)
	check(e, nil)
	check(s.FinishManagedDomain(ctx, v, true, now), nil)
	other := ManagedDomain{Domain: "sub.native.test", UserID: a, RelativeRoot: "public_html/sub", Mode: "php"}
	_, e = s.BeginManagedDomain(ctx, ad, false, "create", other, now)
	check(e, ErrAccountConflict)
	other.RelativeRoot = "sub.native.test"
	other.Primary = true
	_, e = s.BeginManagedDomain(ctx, ad, false, "create", other, now)
	check(e, ErrAccountConflict)
	other.Primary = false
	second, e := s.BeginManagedDomain(ctx, ad, false, "create", other, now)
	check(e, nil)
	check(s.FinishManagedDomain(ctx, second, true, now), nil)
	_, e = s.BeginManagedDomain(ctx, ad, false, "create", ManagedDomain{Domain: "third.test", RelativeRoot: "third.test", Mode: "static"}, now)
	check(e, ErrHostingQuota)
	peer, e := s.ListManagedDomains(ctx, bd, false, now)
	check(e, nil)
	if len(peer) != 0 {
		t.Fatal(peer)
	}
	_, e = s.ListManagedDomains(ctx, bd, true, now)
	check(e, ErrForbidden)
	check(s.AssignHostingSite(ctx, admin, "native.test", b, now), ErrAccountConflict)
	_, e = s.AuthorizeStaticBundle(ctx, bd, "read", "native.test", false, now)
	check(e, ErrForbidden)
	_, e = s.AuthorizeStaticBundle(ctx, ad, "read", "native.test", false, now)
	check(e, ErrAccountConflict)
	v, e = s.BeginManagedDomain(ctx, ad, false, "suspend", v, now)
	check(e, nil)
	if !v.Suspended || v.Generation != 2 {
		t.Fatal(v)
	}
	check(s.FinishManagedDomain(ctx, v, true, now), nil)
	stale := v
	stale.Generation--
	_, e = s.BeginManagedDomain(ctx, ad, false, "delete", stale, now)
	check(e, ErrAccountConflict)
	v, e = s.BeginManagedDomain(ctx, ad, false, "delete", v, now)
	check(e, nil)
	check(s.FinishManagedDomain(ctx, v, true, now), nil)
	exists, e := s.IsManagedDomain(ctx, "native.test")
	check(e, nil)
	if exists {
		t.Fatal("deleted reservation survived")
	}
	domains, e := s.ListManagedDomains(ctx, ad, false, now)
	check(e, nil)
	if len(domains) != 1 || domains[0].Domain != other.Domain {
		t.Fatal(domains)
	}
}

func TestManagedDomainRecoveryClaim(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, admin, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, admin, csrf, now); e != nil {
		t.Fatal(e)
	}
	a, e := s.CreateAccount(ctx, admin, "recovery-user", "user", "hash", now)
	if e != nil {
		t.Fatal(e)
	}
	if e = s.PutHostingAccount(ctx, admin, "recovery-user", 4, now); e != nil {
		t.Fatal(e)
	}
	b, e := s.CreateAccount(ctx, admin, "recovery-other", "user", "hash", now)
	if e != nil {
		t.Fatal(e)
	}
	if e = s.PutHostingAccount(ctx, admin, "recovery-other", 4, now); e != nil {
		t.Fatal(e)
	}
	create := func(owner int64, domain string) ManagedDomain {
		t.Helper()
		v, e := s.BeginManagedDomain(ctx, admin, true, "create", ManagedDomain{Domain: domain, UserID: owner, RelativeRoot: domain, Mode: "static"}, now)
		if e != nil {
			t.Fatal(e)
		}
		return v
	}
	active := create(a, "active.test")
	if e = s.FinishManagedDomain(ctx, active, true, now); e != nil {
		t.Fatal(e)
	}
	failed := create(b, "failed.test")
	if e = s.FinishManagedDomain(ctx, failed, false, now); e != nil {
		t.Fatal(e)
	}
	pending := create(a, "pending.test")
	claim := func(at time.Time, want bool) ManagedDomain {
		t.Helper()
		v, found, e := s.ClaimStaleManagedDomain(ctx, at)
		if e != nil || found != want {
			t.Fatalf("claim: %+v %v %v", v, found, e)
		}
		return v
	}
	if _, e = s.BeginManagedDomain(ctx, admin, true, "retry", pending, now.Add(119*time.Second)); !errors.Is(e, ErrManagedDomainPending) {
		t.Fatalf("early manual retry: %v", e)
	}
	claim(now.Add(119*time.Second), false)
	recovered := claim(now.Add(120*time.Second), true)
	if recovered != pending {
		t.Fatalf("changed intent: %+v vs %+v", recovered, pending)
	}
	claim(now.Add(121*time.Second), false)
	recovered = claim(now.Add(240*time.Second), true)
	if recovered != pending {
		t.Fatal(recovered)
	}
	stale := recovered
	stale.Generation++
	if e = s.FinishManagedDomain(ctx, stale, true, now.Add(241*time.Second)); !errors.Is(e, ErrAccountConflict) {
		t.Fatal(e)
	}
	if e = s.FinishManagedDomain(ctx, recovered, false, now.Add(241*time.Second)); e != nil {
		t.Fatal(e)
	}
	claim(now.Add(10*time.Minute), false)
	var requests, failures int
	if e = s.db.QueryRowContext(ctx, `SELECT count(*) FROM audit_events WHERE event_code='hosting.domain.recovery.requested' AND actor_user_id IS NULL AND target_user_id=?`, a).Scan(&requests); e != nil || requests != 2 {
		t.Fatalf("claims: %d %v", requests, e)
	}
	if e = s.db.QueryRowContext(ctx, `SELECT count(*) FROM audit_events WHERE event_code='hosting.domain.apply.completed' AND outcome='failure' AND actor_user_id IS NULL AND target_user_id=?`, a).Scan(&failures); e != nil || failures != 1 {
		t.Fatalf("failures: %d %v", failures, e)
	}
}
