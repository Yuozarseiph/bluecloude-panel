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
	layout := HostingLayout{UserID: a, PrimaryDomain: "one.test", Roots: map[string]string{"one.test": "public_html"}}
	check(s.SaveHostingLayout(ctx, ad, layout, now), ErrForbidden)
	check(s.SaveHostingLayout(ctx, d, HostingLayout{UserID: a, PrimaryDomain: "two.test", Roots: map[string]string{"two.test": "public_html"}}, now), ErrAccountConflict)
	check(s.SaveHostingLayout(ctx, d, layout, now), nil)
	check(s.Close(), nil)
	s = testOpen(t, dir)
	stored, e := s.LoadHostingLayout(ctx, d, a, now)
	check(e, nil)
	if stored.PrimaryDomain != layout.PrimaryDomain || stored.Roots["one.test"] != "public_html" {
		t.Fatal(stored)
	}
	_, e = s.LoadHostingLayout(ctx, ad, a, now)
	check(e, ErrForbidden)
	check(s.AssignHostingSite(ctx, d, "one.test", b, now), nil)
	_, e = s.LoadHostingLayout(ctx, d, a, now)
	check(e, ErrAccountNotFound)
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
	s := testOpenHistorical(t, dir, 2)
	c, d, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, d, csrf, now); e != nil {
		t.Fatal(e)
	}
	if e := s.PutRole(ctx, d, Role{Name: "support", Permissions: Permissions{Domains: true}}, false, now); e != nil {
		t.Fatal(e)
	}
	if e := s.Close(); e != nil {
		t.Fatal(e)
	}
	s = testOpen(t, dir)
	if v, e := s.SchemaVersion(ctx); e != nil || v != len(embeddedMigrations()) {
		t.Fatal(v, e)
	}
	if v, e := s.ResolveSession(ctx, d, now); e != nil || v.UserID != c.ID || v.CSRF != csrf || v.Role != "admin" {
		t.Fatal(v, e)
	}
	if v, e := s.ListRoles(ctx, d, now); e != nil || len(v) != 1 || v[0].Name != "support" || !v[0].Domains || v[0].Metrics || v[0].Audit {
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
	// Resource limits validation and transactional package propagation
	bad := HostingResourceLimits{CPUQuotaPercent: 5, MemoryMaxMB: 128, TasksMax: 32, DiskQuotaMB: 1024, InodeQuota: 25000}
	check(s.PutHostingPackageLimits(ctx, d, "pro", 5, bad, false, now), ErrHostingInput)
	badDisk := HostingResourceLimits{CPUQuotaPercent: 50, MemoryMaxMB: 128, TasksMax: 32, DiskQuotaMB: 10, InodeQuota: 25000}
	check(s.PutHostingPackageLimits(ctx, d, "pro", 5, badDisk, false, now), ErrHostingInput)
	pro := HostingResourceLimits{CPUQuotaPercent: 150, MemoryMaxMB: 512, TasksMax: 96, DiskQuotaMB: 4096, InodeQuota: 50000, MaxDatabases: 4}
	check(s.PutHostingPackageLimits(ctx, d, "pro", 5, pro, false, now), nil)
	check(s.PutHostingAccountPackage(ctx, d, "package-tenant", 0, "pro", now), nil)
	v, e = s.HostingInventory(ctx, d, true, now)
	check(e, nil)
	if len(v.Accounts) != 1 || v.Accounts[0].CPUQuotaPercent != 150 || v.Accounts[0].MemoryMaxMB != 512 || v.Accounts[0].TasksMax != 96 || v.Accounts[0].DiskQuotaMB != 4096 || v.Accounts[0].InodeQuota != 50000 || v.Accounts[0].MaxDatabases != 4 {
		t.Fatalf("package limits not applied: %+v", v.Accounts)
	}
	pro2 := HostingResourceLimits{CPUQuotaPercent: 200, MemoryMaxMB: 1024, TasksMax: 128, DiskQuotaMB: 8192, InodeQuota: 100000, MaxDatabases: 8}
	check(s.PutHostingPackageLimits(ctx, d, "pro", 5, pro2, false, now), nil)
	v, e = s.HostingInventory(ctx, ud, false, now)
	check(e, nil)
	if len(v.Accounts) != 1 || v.Accounts[0].CPUQuotaPercent != 200 || v.Accounts[0].MemoryMaxMB != 1024 || v.Accounts[0].TasksMax != 128 || v.Accounts[0].DiskQuotaMB != 8192 || v.Accounts[0].InodeQuota != 100000 || v.Accounts[0].MaxDatabases != 8 {
		t.Fatalf("package limits not propagated: %+v", v.Accounts)
	}
	dbs, e := s.ListHostingDatabases(ctx, ud, false, now)
	check(e, nil)
	if len(dbs) != 0 {
		t.Fatalf("expected empty databases list: %+v", dbs)
	}
	// Database create (creating -> active -> deleting -> deleted), duplicate conflict, quota enforcement
	dbName := "bc_2_app"
	check(s.CreateHostingDatabase(ctx, ud, false, a, dbName, dbName, now), nil)
	check(s.CreateHostingDatabase(ctx, ud, false, a, dbName, dbName, now), ErrAccountConflict)
	dbs, e = s.ListHostingDatabases(ctx, ud, false, now)
	check(e, nil)
	if len(dbs) != 1 || dbs[0].DBName != dbName || dbs[0].State != "creating" {
		t.Fatalf("expected 1 creating database: %+v", dbs)
	}
	ownerID, e := s.SetHostingDatabaseState(ctx, ud, false, dbName, "active", now)
	check(e, nil)
	if ownerID != a {
		t.Fatalf("unexpected ownerID %d want %d", ownerID, a)
	}
	ownerID, e = s.SetHostingDatabaseState(ctx, ud, false, dbName, "deleting", now)
	check(e, nil)
	if ownerID != a {
		t.Fatalf("unexpected ownerID %d want %d", ownerID, a)
	}
	ownerID, e = s.DeleteHostingDatabase(ctx, ud, false, dbName, now)
	check(e, nil)
	if ownerID != a {
		t.Fatalf("unexpected ownerID %d want %d", ownerID, a)
	}
	// Zero database quota blocks creation
	zeroDB := HostingResourceLimits{CPUQuotaPercent: 50, MemoryMaxMB: 128, TasksMax: 32, DiskQuotaMB: 1024, InodeQuota: 25000, MaxDatabases: 0}
	check(s.PutHostingPackageLimits(ctx, d, "pro", 5, zeroDB, false, now), nil)
	check(s.CreateHostingDatabase(ctx, ud, false, a, dbName, dbName, now), ErrHostingQuota)
	// Block I/O and IOPS validation and propagation
	badIOPS := HostingResourceLimits{CPUQuotaPercent: 50, MemoryMaxMB: 128, TasksMax: 32, DiskQuotaMB: 1024, InodeQuota: 25000, MaxDatabases: 2, IOBandwidthMBps: 25, IOIOPSMax: 5}
	check(s.PutHostingPackageLimits(ctx, d, "pro", 5, badIOPS, false, now), ErrHostingInput)
	withIO := HostingResourceLimits{CPUQuotaPercent: 50, MemoryMaxMB: 128, TasksMax: 32, DiskQuotaMB: 1024, InodeQuota: 25000, MaxDatabases: 2, IOBandwidthMBps: 50, IOIOPSMax: 500}
	check(s.PutHostingPackageLimits(ctx, d, "pro", 5, withIO, false, now), nil)
	v, e = s.HostingInventory(ctx, ud, false, now)
	check(e, nil)
	if len(v.Accounts) != 1 || v.Accounts[0].IOBandwidthMBps != 50 || v.Accounts[0].IOIOPSMax != 500 {
		t.Fatalf("I/O limits not propagated: %+v", v.Accounts)
	}
}
