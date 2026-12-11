//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"testing"
)

func TestHostingOwnershipAndQuota(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	c, d, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, d, csrf, now); e != nil {
		t.Fatal(e)
	}
	a, e := s.CreateAccount(ctx, d, "tenant-one", "user", "hash", now)
	if e != nil {
		t.Fatal(e)
	}
	b, e := s.CreateAccount(ctx, d, "tenant-two", "user", "hash", now)
	if e != nil {
		t.Fatal(e)
	}
	ad, bd := [32]byte{11}, [32]byte{12}
	for _, u := range []struct {
		id     int64
		digest [32]byte
	}{{a, ad}, {b, bd}} {
		if e = s.IssueSession(ctx, Credential{u.id, "hash"}, u.digest, csrf, now); e != nil {
			t.Fatal(e)
		}
	}
	check := func(e error, want error) {
		t.Helper()
		if !errors.Is(e, want) {
			t.Fatalf("got %v, want %v", e, want)
		}
	}
	check(s.PutHostingAccount(ctx, ad, "tenant-one", 1, now), ErrForbidden)
	check(s.PutHostingAccount(ctx, d, "tenant-one", 1, now), nil)
	check(s.PutHostingAccount(ctx, d, "tenant-two", 2, now), nil)
	check(s.AssignHostingSite(ctx, d, "one.test", a, now), nil)
	check(s.AssignHostingSite(ctx, d, "two.test", a, now), ErrHostingQuota)
	check(s.AssignHostingSite(ctx, d, "two.test", b, now), nil)
	check(s.AssignHostingSite(ctx, ad, "two.test", a, now), ErrForbidden)
	check(s.PutHostingAccount(ctx, d, "tenant-one", 0, now), ErrHostingQuota)
	_, e = s.HostingInventory(ctx, ad, true, now)
	check(e, ErrForbidden)
	v, e := s.HostingInventory(ctx, ad, false, now)
	check(e, nil)
	if len(v.Accounts) != 1 || v.Accounts[0].UserID != a || v.Accounts[0].UsedSites != 1 || len(v.Owners) != 1 || v.Owners[0].Domain != "one.test" {
		t.Fatal(v)
	}
	for _, op := range []string{"list", "read", "edit", "publish"} {
		_, e = s.AuthorizeStaticBundle(ctx, ad, op, "one.test", false, now)
		check(e, nil)
		_, e = s.AuthorizeStaticBundle(ctx, ad, op, "two.test", false, now)
		check(e, ErrForbidden)
		_, e = s.AuthorizeStaticBundle(ctx, bd, op, "one.test", false, now)
		check(e, ErrForbidden)
	}
	_, e = s.AuthorizeStaticBundle(ctx, ad, "restore", "one.test", false, now)
	check(e, ErrForbidden)
	_, e = s.AuthorizeStaticBundle(ctx, ad, "read", "one.test", true, now)
	check(e, ErrForbidden)
	checkPlanDomains := func(digest [32]byte, id int64, want string, wantErr error) {
		t.Helper()
		domains, err := s.HostingDomainsForPlan(ctx, digest, id, now)
		check(err, wantErr)
		if wantErr == nil && (len(domains) != 1 || domains[0] != want) {
			t.Fatalf("unexpected planning domains: %v", domains)
		}
	}
	checkPlanDomains(d, a, "one.test", nil)
	checkPlanDomains(d, b, "two.test", nil)
	checkPlanDomains(ad, b, "", ErrForbidden)
	checkPlanDomains(d, 99999, "", ErrAccountNotFound)
	check(s.AssignHostingSite(ctx, d, "one.test", b, now), nil)
	_, e = s.AuthorizeStaticBundle(ctx, ad, "edit", "one.test", false, now)
	check(e, ErrForbidden)
	_, e = s.AuthorizeStaticBundle(ctx, bd, "read", "one.test", false, now)
	check(e, nil)
	v, e = s.HostingInventory(ctx, ad, false, now)
	check(e, nil)
	if len(v.Owners) != 0 || v.Accounts[0].UsedSites != 0 {
		t.Fatal(v)
	}
	check(s.PutHostingAccount(ctx, d, "tenant-one", 0, now), nil)
	check(s.Close(), nil)
	s = testOpen(t, dir)
	v, e = s.HostingInventory(ctx, bd, false, now)
	check(e, nil)
	if len(v.Owners) != 2 || v.Accounts[0].UsedSites != 2 {
		t.Fatal(v)
	}
	check(s.ChangeAccount(ctx, d, b, "user", false, "", false, now), nil)
	_, e = s.HostingInventory(ctx, bd, false, now)
	check(e, ErrSessionInvalid)
	check(s.AssignHostingSite(ctx, d, "three.test", b, now), ErrAccountConflict)
	check(s.AssignHostingSite(ctx, d, "one.test", 0, now), nil)
	check(s.AssignHostingSite(ctx, d, "two.test", 0, now), nil)
	check(s.PutHostingAccount(ctx, d, "tenant-two", 0, now), nil)
}

func TestHostingMigrationRetainsRoleAndSession(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	c, d, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, d, csrf, now); e != nil {
		t.Fatal(e)
	}
	if e := s.PutRole(ctx, d, Role{Name: "support", Permissions: Permissions{Domains: true}}, false, now); e != nil {
		t.Fatal(e)
	}
	if _, e := s.db.ExecContext(ctx, `DROP TABLE hosting_site_owners; DROP TABLE hosting_accounts; DROP TABLE hosting_packages; DELETE FROM schema_migrations WHERE version=3`); e != nil {
		t.Fatal(e)
	}
	if e := s.Close(); e != nil {
		t.Fatal(e)
	}
	s = testOpen(t, dir)
	if v, e := s.SchemaVersion(ctx); e != nil || v != 3 {
		t.Fatal(v, e)
	}
	if v, e := s.ResolveSession(ctx, d, now); e != nil || v.UserID != c.ID {
		t.Fatal(v, e)
	}
	if v, e := s.ListRoles(ctx, d, now); e != nil || len(v) != 1 || !v[0].Domains {
		t.Fatal(v, e)
	}
}

func TestHostingPackages(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, d, csrf, now := fixtureSession(t, s)
	check := func(e, want error) {
		t.Helper()
		if !errors.Is(e, want) {
			t.Fatalf("got %v want %v", e, want)
		}
	}
	check(s.IssueSession(ctx, c, d, csrf, now), nil)
	a, e := s.CreateAccount(ctx, d, "package-tenant", "user", "hash", now)
	check(e, nil)
	ud := [32]byte{22}
	check(s.IssueSession(ctx, Credential{a, "hash"}, ud, csrf, now), nil)
	check(s.PutHostingPackage(ctx, ud, "starter", 2, false, now), ErrForbidden)
	check(s.PutHostingPackage(ctx, d, "starter", 2, false, now), nil)
	check(s.PutHostingAccountPackage(ctx, d, "package-tenant", 0, "starter", now), nil)
	check(s.AssignHostingSite(ctx, d, "one.test", a, now), nil)
	check(s.AssignHostingSite(ctx, d, "two.test", a, now), nil)
	check(s.PutHostingPackage(ctx, d, "starter", 1, false, now), ErrHostingQuota)
	check(s.PutHostingPackage(ctx, d, "starter", 0, true, now), ErrHostingPackageInUse)
	check(s.PutHostingPackage(ctx, d, "starter", 3, false, now), nil)
	v, e := s.HostingInventory(ctx, ud, false, now)
	check(e, nil)
	if len(v.Packages) != 0 || len(v.Accounts) != 1 || v.Accounts[0].PackageName != "starter" || v.Accounts[0].MaxSites != 3 {
		t.Fatal(v)
	}
	check(s.PutHostingAccount(ctx, d, "package-tenant", 2, now), nil)
	check(s.PutHostingPackage(ctx, d, "starter", 0, true, now), nil)
	v, e = s.HostingInventory(ctx, d, true, now)
	check(e, nil)
	if len(v.Packages) != 0 || v.Accounts[0].PackageName != "" || v.Accounts[0].MaxSites != 2 {
		t.Fatal(v)
	}
}
