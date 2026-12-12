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

func TestAtomicPrimaryDesignation(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, admin, csrf, now := fixtureSession(t, s)
	check := func(err, want error) {
		t.Helper()
		if !errors.Is(err, want) {
			t.Fatalf("got %v, want %v", err, want)
		}
	}
	check(s.IssueSession(ctx, c, admin, csrf, now), nil)
	a, err := s.CreateAccount(ctx, admin, "primary-owner", "user", "hash", now)
	check(err, nil)
	b, err := s.CreateAccount(ctx, admin, "primary-peer", "user", "hash", now)
	check(err, nil)
	ad, bd := [32]byte{51}, [32]byte{52}
	check(s.IssueSession(ctx, Credential{a, "hash"}, ad, csrf, now), nil)
	check(s.IssueSession(ctx, Credential{b, "hash"}, bd, csrf, now), nil)
	check(s.PutHostingAccount(ctx, admin, "primary-owner", 4, now), nil)
	check(s.PutHostingAccount(ctx, admin, "primary-peer", 2, now), nil)
	create := func(domain, root string, primary bool) ManagedDomain {
		t.Helper()
		v, err := s.BeginManagedDomain(ctx, ad, false, "create", ManagedDomain{Domain: domain, RelativeRoot: root, Mode: "static", Primary: primary}, now)
		check(err, nil)
		check(s.FinishManagedDomain(ctx, v, true, now), nil)
		v.State = "active"
		return v
	}
	one := create("primary-one.test", "public_html", true)
	two := create("primary-two.test", "secondary", false)
	three := create("primary-three.test", "third", false)
	promote := func(d [32]byte, admin bool, target, old ManagedDomain) error {
		return s.PromoteManagedDomain(ctx, d, admin, target, old.Domain, old.Generation, now)
	}
	check(promote(bd, false, two, one), ErrForbidden)
	check(promote(ad, true, two, one), ErrForbidden)
	stale := one
	stale.Generation++
	check(promote(ad, false, two, stale), ErrAccountConflict)
	stale = two
	stale.Generation++
	check(promote(ad, false, stale, one), ErrAccountConflict)
	pending, err := s.BeginManagedDomain(ctx, ad, false, "suspend", three, now)
	check(err, nil)
	check(promote(ad, false, two, one), ErrAccountConflict)
	check(s.FinishManagedDomain(ctx, pending, true, now), nil)
	check(promote(ad, false, pending, one), ErrAccountConflict) // suspended target
	// Force failure after demotion, proving transaction rollback of the old primary.
	_, err = s.db.ExecContext(ctx, `CREATE TRIGGER test_fail_promote BEFORE UPDATE OF is_primary ON hosting_managed_domains WHEN NEW.is_primary=1 BEGIN SELECT RAISE(ABORT,'test failure'); END`)
	check(err, nil)
	if err = promote(ad, false, two, one); err == nil {
		t.Fatal("injected failure accepted")
	}
	var name string
	check(s.db.QueryRowContext(ctx, `SELECT domain FROM hosting_managed_domains WHERE user_id=? AND is_primary=1`, a).Scan(&name), nil)
	if name != one.Domain {
		t.Fatal("old primary lost", name)
	}
	_, err = s.db.ExecContext(ctx, `DROP TRIGGER test_fail_promote`)
	check(err, nil)
	check(promote(ad, false, two, one), nil)
	// Resume the third route and reject a stale previous primary even when
	// the proposed replacement is otherwise eligible.
	third, err := s.BeginManagedDomain(ctx, ad, false, "resume", pending, now)
	check(err, nil)
	check(s.FinishManagedDomain(ctx, third, true, now), nil)
	check(promote(ad, false, third, one), ErrAccountConflict)
	list, err := s.ListManagedDomains(ctx, ad, false, now)
	check(err, nil)
	one.Primary = false
	two.Primary = true
	if len(list) != 3 {
		t.Fatal(list)
	}
	for _, v := range list {
		if v.Domain == one.Domain && v != one || v.Domain == two.Domain && v != two {
			t.Fatal("serving state changed", v)
		}
	}
	// Two concurrent requests expecting the same current primary: only one
	// can change the designation. The store serializes SQLite transactions.
	results := make(chan error, 2)
	go func() { results <- promote(ad, false, one, two) }()
	go func() { results <- promote(ad, false, third, two) }()
	r1, r2 := <-results, <-results
	if !((r1 == nil && errors.Is(r2, ErrAccountConflict)) || (r2 == nil && errors.Is(r1, ErrAccountConflict))) {
		t.Fatalf("unexpected concurrent promotion results: %v, %v", r1, r2)
	}
	check(s.db.QueryRowContext(ctx, `SELECT domain FROM hosting_managed_domains WHERE user_id=? AND is_primary=1`, a).Scan(&name), nil)
	winner := one
	if name == third.Domain {
		winner = third
	} else if name != one.Domain {
		t.Fatal(name)
	}
	check(promote(admin, true, two, winner), nil)

	// The normal root worker must still receive the immediately next generation.
	changed, err := s.BeginManagedDomain(ctx, ad, false, "suspend", two, now)
	check(err, nil)
	if changed.Generation != two.Generation+1 || !changed.Primary {
		t.Fatal(changed)
	}
	check(s.FinishManagedDomain(ctx, changed, true, now), nil)
	// Prevent configure from bypassing the atomic promotion action.
	one.Primary = true
	_, err = s.BeginManagedDomain(ctx, ad, false, "configure", one, now)
	check(err, ErrAccountConflict)
}
