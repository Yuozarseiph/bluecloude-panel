//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"testing"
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
