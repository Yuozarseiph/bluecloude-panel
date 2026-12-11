//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"testing"
)

func TestCustomRoleLifecycle(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	c, d, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, d, csrf, now); e != nil {
		t.Fatal(e)
	}
	role := Role{Name: "support", Permissions: Permissions{Metrics: true, Domains: true}}
	if e := s.PutRole(ctx, d, role, false, now); e != nil {
		t.Fatal(e)
	}
	if e := s.PutRole(ctx, d, role, false, now); !errors.Is(e, ErrAccountConflict) {
		t.Fatal("duplicate", e)
	}
	if _, e := s.CreateAccount(ctx, d, "missing", "custom:missing", "hash", now); !errors.Is(e, ErrInvalidRole) {
		t.Fatal("unknown role", e)
	}
	id, e := s.CreateAccount(ctx, d, "support-user", "custom:support", "hash", now)
	if e != nil {
		t.Fatal(e)
	}
	u := Credential{id, "hash"}
	ud := [32]byte{42}
	if e = s.IssueSession(ctx, u, ud, csrf, now); e != nil {
		t.Fatal(e)
	}
	sess, e := s.ResolveSession(ctx, ud, now)
	if e != nil || sess.Role != "custom:support" || !sess.Permissions.Metrics || !sess.Permissions.Domains || sess.Permissions.Audit {
		t.Fatal("effective role", sess, e)
	}
	if _, e = s.ListAccounts(ctx, ud, 0, now); !errors.Is(e, ErrForbidden) {
		t.Fatal("account escalation", e)
	}
	if _, e = s.ListAudit(ctx, ud, 0, now); !errors.Is(e, ErrForbidden) {
		t.Fatal("audit escalation", e)
	}
	if _, e = s.AuthorizeSiteCreate(ctx, ud, now); !errors.Is(e, ErrForbidden) {
		t.Fatal("root operation escalation", e)
	}
	if e = s.PutRole(ctx, ud, role, true, now); !errors.Is(e, ErrForbidden) {
		t.Fatal("role escalation", e)
	}
	if e = s.DeleteRole(ctx, d, role.Name, now); !errors.Is(e, ErrAccountConflict) {
		t.Fatal("assigned role removed", e)
	}
	role.Permissions = Permissions{Audit: true}
	if e = s.PutRole(ctx, d, role, true, now); e != nil {
		t.Fatal(e)
	}
	if _, e = s.ResolveSession(ctx, ud, now); !errors.Is(e, ErrSessionInvalid) {
		t.Fatal("old session survived", e)
	}
	if e = s.IssueSession(ctx, u, ud, csrf, now); e != nil {
		t.Fatal(e)
	}
	sess, e = s.ResolveSession(ctx, ud, now)
	if e != nil || sess.Permissions.Metrics || !sess.Permissions.Audit {
		t.Fatal("new role permissions", sess, e)
	}
	if _, e = s.ListAudit(ctx, ud, 0, now); e != nil {
		t.Fatal(e)
	}
	if e = s.ChangeAccount(ctx, d, id, "user", true, "", false, now); e != nil {
		t.Fatal(e)
	}
	if e = s.DeleteRole(ctx, d, role.Name, now); e != nil {
		t.Fatal(e)
	}
	roles, e := s.ListRoles(ctx, d, now)
	if e != nil || len(roles) != 0 {
		t.Fatal(roles, e)
	}
	if _, e = s.ResolveSession(ctx, ud, now); !errors.Is(e, ErrSessionInvalid) {
		t.Fatal("old session survived reassignment", e)
	}
}

func TestRoleMigrationRetainsIdentity(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	// Reconstruct the previously shipped ledger and schema by dropping only the
	// additive tables in this disposable database, then reopen through Open.
	c, d, csrf, now := fixtureSession(t, s)
	if e := s.IssueSession(ctx, c, d, csrf, now); e != nil {
		t.Fatal(e)
	}
	if _, e := s.db.ExecContext(ctx, `DROP TRIGGER hosting_layout_domain_added; DROP TRIGGER hosting_layout_domain_removed; DROP TRIGGER hosting_layout_domain_transferred; DROP TABLE hosting_layouts; DROP TABLE hosting_site_owners; DROP TABLE hosting_accounts; DROP TABLE hosting_packages; DROP TABLE role_assignments; DROP TABLE custom_roles; DELETE FROM schema_migrations WHERE version>=2`); e != nil {
		t.Fatal(e)
	}
	if e := s.Close(); e != nil {
		t.Fatal(e)
	}
	reopened, e := Open(ctx, dir)
	if e != nil {
		t.Fatal(e)
	}
	defer reopened.Close()
	v, e := reopened.ResolveSession(ctx, d, now)
	if e != nil || v.UserID != c.ID || v.Role != "admin" || !v.Permissions.Metrics {
		t.Fatal(v, e)
	}
	if n, e := reopened.SchemaVersion(ctx); e != nil || n != 4 {
		t.Fatal(n, e)
	}
}
