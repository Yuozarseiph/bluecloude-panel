//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"regexp"
	"strings"
	"time"
)

var ErrInvalidRole = errors.New("invalid or unknown role")
var roleName = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{1,30}[a-z0-9]$`)

type Permissions struct {
	Metrics bool `json:"metrics"`
	Domains bool `json:"domains"`
	Audit   bool `json:"audit"`
}
type Role struct {
	Name string `json:"name"`
	Permissions
}

func ValidCustomRole(name string) bool {
	return roleName.MatchString(name) && name != "admin" && name != "user"
}
func ValidRole(role string) bool {
	return role == "admin" || role == "user" || strings.HasPrefix(role, "custom:") && ValidCustomRole(strings.TrimPrefix(role, "custom:"))
}

// The built-in role is the sole authority for account management and root operations.
// A custom role only adds explicitly selected read permissions to a regular user.
func effectiveRole(ctx context.Context, tx *sql.Tx, id int64, base string) (string, Permissions, error) {
	if base == "admin" {
		return base, Permissions{true, true, true}, nil
	}
	var name string
	var p Permissions
	err := tx.QueryRowContext(ctx, `SELECT r.name,r.metrics,r.domains,r.audit FROM role_assignments a JOIN custom_roles r ON r.name=a.role_name WHERE a.user_id=?`, id).Scan(&name, &p.Metrics, &p.Domains, &p.Audit)
	if errors.Is(err, sql.ErrNoRows) {
		return base, Permissions{}, nil
	}
	return "custom:" + name, p, err
}
func validateRole(ctx context.Context, tx *sql.Tx, role string) (string, error) {
	if !ValidRole(role) {
		return "", ErrInvalidRole
	}
	if role == "admin" || role == "user" {
		return role, nil
	}
	var n int
	if e := tx.QueryRowContext(ctx, `SELECT count(*) FROM custom_roles WHERE name=?`, strings.TrimPrefix(role, "custom:")).Scan(&n); e != nil {
		return "", e
	}
	if n != 1 {
		return "", ErrInvalidRole
	}
	return "user", nil
}
func assignRole(ctx context.Context, tx *sql.Tx, id int64, role string) error {
	if _, e := tx.ExecContext(ctx, `DELETE FROM role_assignments WHERE user_id=?`, id); e != nil {
		return e
	}
	if strings.HasPrefix(role, "custom:") {
		_, e := tx.ExecContext(ctx, `INSERT INTO role_assignments(user_id,role_name) VALUES (?,?)`, id, strings.TrimPrefix(role, "custom:"))
		return e
	}
	return nil
}
func (s *Store) ListRoles(ctx context.Context, d [32]byte, now time.Time) ([]Role, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return nil, e
	}
	defer tx.Rollback()
	if _, _, e = actor(ctx, tx, d, true, now.Unix()); e != nil {
		return nil, e
	}
	rows, e := tx.QueryContext(ctx, `SELECT name,metrics,domains,audit FROM custom_roles ORDER BY name LIMIT 101`)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []Role{}
	for rows.Next() {
		var r Role
		if e = rows.Scan(&r.Name, &r.Metrics, &r.Domains, &r.Audit); e != nil {
			return nil, e
		}
		out = append(out, r)
	}
	if e = rows.Err(); e != nil {
		return nil, e
	}
	return out, tx.Commit()
}

// PutRole is create or explicit update, never an implicit overwrite. Revoke
// affected sessions in the same transaction so permission changes take effect.
func (s *Store) PutRole(ctx context.Context, d [32]byte, r Role, update bool, now time.Time) error {
	if !ValidCustomRole(r.Name) {
		return ErrInvalidRole
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, true, now.Unix())
	if e != nil {
		return e
	}
	var exists, count int
	if e = tx.QueryRowContext(ctx, `SELECT count(*) FROM custom_roles WHERE name=?`, r.Name).Scan(&exists); e != nil {
		return e
	}
	if update {
		if exists != 1 {
			return ErrInvalidRole
		}
		if _, e = tx.ExecContext(ctx, `UPDATE custom_roles SET metrics=?,domains=?,audit=? WHERE name=?`, r.Metrics, r.Domains, r.Audit, r.Name); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE sessions SET revoked_at=MAX(?,created_at,last_seen_at) WHERE revoked_at IS NULL AND user_id IN (SELECT user_id FROM role_assignments WHERE role_name=?)`, now.Unix(), r.Name); e != nil {
			return e
		}
	} else {
		if exists != 0 {
			return ErrAccountConflict
		}
		if e = tx.QueryRowContext(ctx, `SELECT count(*) FROM custom_roles`).Scan(&count); e != nil {
			return e
		}
		if count >= 100 {
			return ErrAccountConflict
		}
		if _, e = tx.ExecContext(ctx, `INSERT INTO custom_roles(name,metrics,domains,audit) VALUES (?,?,?,?)`, r.Name, r.Metrics, r.Domains, r.Audit); e != nil {
			return e
		}
	}
	code := "role.create"
	if update {
		code = "role.update"
	}
	if _, e = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,event_code,outcome,created_at) VALUES (?,?,'success',?)`, a.ID, code, now.Unix()); e != nil {
		return e
	}
	return tx.Commit()
}
func (s *Store) DeleteRole(ctx context.Context, d [32]byte, name string, now time.Time) error {
	if !ValidCustomRole(name) {
		return ErrInvalidRole
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, true, now.Unix())
	if e != nil {
		return e
	}
	var n int
	if e = tx.QueryRowContext(ctx, `SELECT count(*) FROM role_assignments WHERE role_name=?`, name).Scan(&n); e != nil {
		return e
	}
	if n != 0 {
		return ErrAccountConflict
	}
	res, e := tx.ExecContext(ctx, `DELETE FROM custom_roles WHERE name=?`, name)
	if e != nil {
		return e
	}
	n64, e := res.RowsAffected()
	if e != nil {
		return e
	}
	if n64 != 1 {
		return ErrInvalidRole
	}
	if _, e = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,event_code,outcome,created_at) VALUES (?,'role.delete','success',?)`, a.ID, now.Unix()); e != nil {
		return e
	}
	return tx.Commit()
}

// Record the authenticated initiating administrator before handing an external
// operation to the restricted worker. Filesystem changes and SQLite cannot be
// committed atomically. The helper also logs its own execution to journald.
func (s *Store) AuthorizeSiteCreate(ctx context.Context, d [32]byte, now time.Time) (int64, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, true, now.Unix())
	if e != nil {
		return 0, e
	}
	if e = audit(ctx, tx, a.ID, a.ID, "site.create.request", now.Unix()); e != nil {
		return 0, e
	}
	return a.ID, tx.Commit()
}
func (s *Store) AuditSiteCreate(ctx context.Context, actorID int64, outcome string, now time.Time) error {
	if outcome != "success" && outcome != "failure" {
		return ErrForbidden
	}
	_, e := s.db.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,event_code,outcome,created_at) VALUES (?,'site.create',?,?)`, actorID, outcome, now.Unix())
	return e
}

// Authorize a root-worker operation under its hosting lock. All mutations are audited.
func (s *Store) AuthorizeStaticBundle(ctx context.Context, d [32]byte, op, domain string, admin bool, now time.Time) (int64, error) {
	if !validHostingDomain(domain) || (op != "publish" && op != "restore" && op != "edit" && op != "list" && op != "read") || (!admin && op == "restore") {
		return 0, ErrForbidden
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return 0, e
	}
	if !admin {
		var owned int
		if e = tx.QueryRowContext(ctx, `SELECT count(*) FROM hosting_site_owners o JOIN hosting_accounts h ON h.user_id=o.user_id WHERE o.domain=? AND o.user_id=?`, domain, a.ID).Scan(&owned); e != nil {
			return 0, e
		}
		if owned != 1 {
			return 0, ErrForbidden
		}
	}
	var managed bool
	if e = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM hosting_managed_domains WHERE domain=?)`, domain).Scan(&managed); e != nil {
		return 0, e
	}
	if managed {
		return 0, ErrAccountConflict
	}
	if op != "list" && op != "read" {
		if e = audit(ctx, tx, a.ID, a.ID, "site.static."+op+".request", now.Unix()); e != nil {
			return 0, e
		}
	}
	return a.ID, tx.Commit()
}
func (s *Store) AuditStaticBundle(ctx context.Context, actorID int64, op, outcome string, now time.Time) error {
	if (op != "publish" && op != "restore" && op != "edit") || (outcome != "success" && outcome != "failure") {
		return ErrForbidden
	}
	_, e := s.db.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,event_code,outcome,created_at) VALUES (?,?,?,?)`, actorID, "site.static."+op, outcome, now.Unix())
	return e
}
