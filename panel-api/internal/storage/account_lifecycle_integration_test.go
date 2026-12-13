//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"fmt"
	"testing"
	"time"
)

func TestAccountLifecycleRetainsIndependentSuspension(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	c, admin, csrf, now := fixtureSession(t, s)
	check := func(e, want error) {
		t.Helper()
		if !errors.Is(e, want) {
			t.Fatalf("got %v want %v", e, want)
		}
	}
	check(s.IssueSession(ctx, c, admin, csrf, now), nil)
	id, e := s.CreateAccount(ctx, admin, "lifecycle-tenant", "user", "hash", now)
	check(e, nil)
	peer, e := s.CreateAccount(ctx, admin, "lifecycle-peer", "user", "hash", now)
	check(e, nil)
	tenant, peerToken := [32]byte{33}, [32]byte{34}
	check(s.IssueSession(ctx, Credential{id, "hash"}, tenant, csrf, now), nil)
	check(s.IssueSession(ctx, Credential{peer, "hash"}, peerToken, csrf, now), nil)
	check(s.PutHostingAccount(ctx, admin, "lifecycle-tenant", 4, now), nil)
	check(s.PutHostingAccount(ctx, admin, "lifecycle-peer", 2, now), nil)
	first := ManagedDomain{Domain: "a.lifecycle.test", UserID: id, RelativeRoot: "public_html", Primary: true, Mode: "php"}
	second := ManagedDomain{Domain: "b.lifecycle.test", UserID: id, RelativeRoot: "b.lifecycle.test", Mode: "static"}
	third := ManagedDomain{Domain: "c.lifecycle.test", UserID: id, RelativeRoot: "c.lifecycle.test", Mode: "php"}
	for _, v := range []ManagedDomain{first, second, third} {
		v, e = s.BeginManagedDomain(ctx, tenant, false, "create", v, now)
		check(e, nil)
		check(s.FinishManagedDomain(ctx, v, true, now), nil)
	}
	third.Generation = 1
	third, e = s.BeginManagedDomain(ctx, tenant, false, "suspend", third, now)
	check(e, nil)
	check(s.FinishManagedDomain(ctx, third, true, now), nil)
	inventory := func(phase string, revision int64, failed int, enabled bool) {
		t.Helper()
		inv, err := s.HostingInventory(ctx, admin, true, now)
		check(err, nil)
		for _, v := range inv.Accounts {
			if v.UserID == id {
				if v.LifecycleState != phase || v.LifecycleRevision != revision || v.LifecycleFailed != failed || v.Enabled != enabled {
					t.Fatalf("account lifecycle: %+v", v)
				}
				return
			}
		}
		t.Fatal("account missing")
	}
	inventory("active", 0, 0, true)
	check(s.BeginAccountLifecycle(ctx, peerToken, id, 0, "suspend", now), ErrForbidden)
	check(s.BeginAccountLifecycle(ctx, admin, id, 1, "suspend", now), ErrAccountConflict)
	check(s.BeginAccountLifecycle(ctx, admin, id, 0, "suspend", now), nil)
	inventory("suspending", 1, 0, false)
	_, e = s.ResolveSession(ctx, tenant, now)
	check(e, ErrSessionInvalid)
	check(s.IssueSession(ctx, Credential{id, "hash"}, [32]byte{35}, csrf, now), ErrSessionInvalid)
	check(s.ChangeAccount(ctx, admin, id, "user", true, "", false, now), ErrAccountConflict)
	first.Generation = 2
	_, e = s.BeginManagedDomain(ctx, admin, true, "resume", first, now)
	check(e, ErrAccountConflict)
	check(s.BeginAccountLifecycle(ctx, admin, id, 1, "resume", now), ErrAccountConflict)
	claim := func(at time.Time) ManagedDomain {
		t.Helper()
		v, ok, err := s.ClaimStaleManagedDomain(ctx, at)
		check(err, nil)
		if !ok {
			t.Fatal("missing queued route")
		}
		return v
	}
	v := claim(now)
	if v.Domain != first.Domain || !v.Suspended {
		t.Fatal(v)
	}
	check(s.FinishManagedDomain(ctx, v, false, now), nil)
	v = claim(now)
	if v.Domain != second.Domain || !v.Suspended {
		t.Fatal(v)
	}
	check(s.FinishManagedDomain(ctx, v, true, now), nil)
	inventory("suspending", 1, 1, false)
	check(s.BeginAccountLifecycle(ctx, admin, id, 1, "retry", now), nil)
	v = claim(now)
	if v.Domain != first.Domain || v.Generation != 2 {
		t.Fatal(v)
	}
	check(s.FinishManagedDomain(ctx, v, true, now), nil)
	inventory("suspended", 2, 0, false)
	check(s.Close(), nil)
	s = testOpen(t, dir)
	inventory("suspended", 2, 0, false)
	check(s.BeginAccountLifecycle(ctx, admin, id, 2, "resume", now), nil)
	inventory("resuming", 3, 0, false)
	v = claim(now)
	if v.Suspended || v.Domain != first.Domain || v.Generation != 3 {
		t.Fatal(v)
	}
	check(s.FinishManagedDomain(ctx, v, true, now), nil)
	inventory("resuming", 3, 0, false)
	check(s.IssueSession(ctx, Credential{id, "hash"}, [32]byte{36}, csrf, now), ErrSessionInvalid)
	v = claim(now)
	if v.Suspended || v.Domain != second.Domain || v.Generation != 3 {
		t.Fatal(v)
	}
	check(s.FinishManagedDomain(ctx, v, true, now), nil)
	inventory("active", 3, 0, true)
	_, e = s.ResolveSession(ctx, tenant, now)
	check(e, ErrSessionInvalid)
	check(s.IssueSession(ctx, Credential{id, "hash"}, [32]byte{37}, csrf, now), nil)
	routes, e := s.ListManagedDomains(ctx, [32]byte{37}, false, now)
	check(e, nil)
	if len(routes) != 3 || routes[0].Suspended || routes[1].Suspended || !routes[2].Suspended || routes[2].Generation != third.Generation {
		t.Fatal(routes)
	}
	_, found, e := s.ClaimStaleManagedDomain(ctx, now)
	check(e, nil)
	if found {
		t.Fatal("unexpected replay")
	}
	check(s.BeginAccountLifecycle(ctx, admin, id, 2, "suspend", now), ErrAccountConflict)
	ident := fmt.Sprintf("bc_%d_fixture", id)
	check(s.CreateHostingDatabase(ctx, admin, true, id, ident, ident, now), nil)
	check(s.BeginAccountLifecycle(ctx, admin, id, 3, "suspend", now), ErrAccountConflict)
	_, e = s.SetHostingDatabaseState(ctx, admin, true, ident, "active", now)
	check(e, nil)
	needDB, dbAct, e := s.BeginAccountLifecycleSync(ctx, admin, id, 3, "suspend", now)
	check(e, nil)
	if !needDB || dbAct != "lock_account" {
		t.Fatalf("expected DB lock sync on suspend: needDB=%v action=%s", needDB, dbAct)
	}
	for {
		v, ok, err := s.ClaimStaleManagedDomain(ctx, now)
		check(err, nil)
		if !ok {
			break
		}
		check(s.FinishManagedDomain(ctx, v, true, now), nil)
	}
	// Still suspending until DB lock completes!
	inventory("suspending", 4, 1, false)
	check(s.CompleteAccountDatabaseSync(ctx, id, now), nil)
	inventory("suspended", 4, 0, false)
	needDB, dbAct, e = s.BeginAccountLifecycleSync(ctx, admin, id, 4, "resume", now)
	check(e, nil)
	if !needDB || dbAct != "unlock_account" {
		t.Fatalf("expected DB unlock sync on resume: needDB=%v action=%s", needDB, dbAct)
	}
	check(s.CompleteAccountDatabaseSync(ctx, id, now), nil)
	inventory("resuming", 5, 0, false)
	for {
		v, ok, err := s.ClaimStaleManagedDomain(ctx, now)
		check(err, nil)
		if !ok {
			break
		}
		check(s.FinishManagedDomain(ctx, v, true, now), nil)
	}
	inventory("active", 5, 0, true)
}

func TestAccountDatabaseOnlyLifecycleAndTermination(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	c, admin, csrf, now := fixtureSession(t, s)
	check := func(e, want error) {
		t.Helper()
		if !errors.Is(e, want) {
			t.Fatalf("got %v want %v", e, want)
		}
	}
	check(s.IssueSession(ctx, c, admin, csrf, now), nil)
	id, e := s.CreateAccount(ctx, admin, "db-term-tenant", "user", "hash", now)
	check(e, nil)
	check(s.PutHostingAccount(ctx, admin, "db-term-tenant", 3, now), nil)
	ident := fmt.Sprintf("bc_%d_only", id)
	check(s.CreateHostingDatabase(ctx, admin, true, id, ident, ident, now), nil)
	_, e = s.SetHostingDatabaseState(ctx, admin, true, ident, "active", now)
	check(e, nil)

	ok, e := s.HostingAccountOperational(ctx, id)
	check(e, nil)
	if !ok {
		t.Fatal("expected operational account")
	}

	// DB-only account suspension and DB retry
	needDB, dbAct, e := s.BeginAccountLifecycleSync(ctx, admin, id, 0, "suspend", now)
	check(e, nil)
	if !needDB || dbAct != "lock_account" {
		t.Fatalf("unexpected suspend sync: %v %s", needDB, dbAct)
	}
	needDB, dbAct, e = s.BeginAccountLifecycleSync(ctx, admin, id, 1, "retry", now)
	check(e, nil)
	if !needDB || dbAct != "lock_account" {
		t.Fatalf("unexpected retry sync: %v %s", needDB, dbAct)
	}
	check(s.CompleteAccountDatabaseSync(ctx, id, now), nil)
	ok, e = s.HostingAccountOperational(ctx, id)
	check(e, nil)
	if ok {
		t.Fatal("suspended account reported operational")
	}
	// Wrong confirm_login rejected, then valid termination from suspended state succeeds
	_, _, e = s.PrepareAccountTermination(ctx, admin, id, "wrong-login", now)
	check(e, ErrHostingInput)
	doms, dbs, e := s.PrepareAccountTermination(ctx, admin, id, "db-term-tenant", now)
	check(e, nil)
	if len(doms) != 0 || len(dbs) != 1 || dbs[0].DBName != ident || dbs[0].State != "deleting" {
		t.Fatalf("unexpected termination plan: doms=%+v dbs=%+v", doms, dbs)
	}
	check(s.FinalizeAccountTermination(ctx, admin, id, now), ErrAccountConflict)
	// A failed/abandoned teardown is durable and cannot be reopened by a
	// generic user update, quota removal, resume, or direct cascade.
	invPending, e := s.HostingInventory(ctx, admin, true, now)
	check(e, nil)
	if len(invPending.Accounts) != 1 || invPending.Accounts[0].LifecycleState != "terminating" || invPending.Accounts[0].Enabled {
		t.Fatal(invPending)
	}
	check(s.ChangeAccount(ctx, admin, id, "user", true, "", false, now), ErrAccountConflict)
	check(s.PutHostingAccount(ctx, admin, "db-term-tenant", 0, now), ErrAccountConflict)
	check(s.BeginAccountLifecycle(ctx, admin, id, invPending.Accounts[0].LifecycleRevision, "resume", now), ErrAccountConflict)
	if _, err := s.db.ExecContext(ctx, `DELETE FROM hosting_accounts WHERE user_id=?`, id); err == nil {
		t.Fatal("termination intent removed by cascade")
	}
	_, retryDBs, e := s.PrepareAccountTermination(ctx, admin, id, "db-term-tenant", now)
	check(e, nil)
	if len(retryDBs) != 1 || retryDBs[0].DBName != ident {
		t.Fatal(retryDBs)
	}
	_, e = s.DeleteHostingDatabase(ctx, admin, true, ident, now)
	check(e, nil)
	check(s.FinalizeAccountTermination(ctx, admin, id, now), nil)
	inv, e := s.HostingInventory(ctx, admin, true, now)
	check(e, nil)
	if len(inv.Accounts) != 0 {
		t.Fatalf("terminated account still present: %+v", inv.Accounts)
	}
}

func TestAccountLifecycleMigrationPreservesNativeRoute(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpenHistorical(t, dir, 9)
	c, admin, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, admin, csrf, now); e != nil {
		t.Fatal(e)
	}
	id, e := s.CreateAccount(ctx, admin, "historical-native", "user", "hash", now)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = s.db.ExecContext(ctx, `INSERT INTO hosting_accounts(user_id,max_sites,updated_at) VALUES(?,2,?)`, id, now.Unix()); e != nil {
		t.Fatal(e)
	}
	if _, e = s.db.ExecContext(ctx, `INSERT INTO hosting_site_owners(domain,user_id,updated_at) VALUES('historical.test',?,?)`, id, now.Unix()); e != nil {
		t.Fatal(e)
	}
	if _, e = s.db.ExecContext(ctx, `INSERT INTO hosting_managed_domains(domain,user_id,relative_root,is_primary,mode,suspended,operation,generation,state,updated_at) VALUES('historical.test',?,'public_html',1,'static',0,'apply',5,'active',?)`, id, now.Unix()); e != nil {
		t.Fatal(e)
	}
	if e = s.Close(); e != nil {
		t.Fatal(e)
	}
	s = testOpen(t, dir)
	inv, e := s.HostingInventory(ctx, admin, true, now)
	if e != nil || len(inv.Accounts) != 1 || !inv.Accounts[0].LifecycleEligible || inv.Accounts[0].LifecycleRevision != 0 || inv.Accounts[0].LifecycleState != "active" {
		t.Fatal(inv, e)
	}
	routes, e := s.ListManagedDomains(ctx, admin, true, now)
	if e != nil || len(routes) != 1 || routes[0].Generation != 5 || routes[0].RelativeRoot != "public_html" {
		t.Fatal(routes, e)
	}
}
