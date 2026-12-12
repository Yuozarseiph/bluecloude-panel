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

// The root worker's systemd runtime limit is 110 seconds. Allow it to
// retire before replaying a pending generation after an API restart.
const ManagedDomainRecoveryGrace = 2 * time.Minute

var ErrManagedDomainPending = errors.New("domain operation may still be running")

var managedRootSegment = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]{0,62}[a-z0-9]$|^[a-z0-9]$`)

type ManagedDomain struct {
	Domain       string `json:"domain"`
	UserID       int64  `json:"user_id"`
	RelativeRoot string `json:"relative_root"`
	Primary      bool   `json:"primary"`
	Mode         string `json:"mode"`
	Suspended    bool   `json:"suspended"`
	Operation    string `json:"operation"`
	Generation   int64  `json:"generation"`
	State        string `json:"state"`
}

const managedColumns = `domain,user_id,relative_root,is_primary,mode,suspended,operation,generation,state`

func scanManaged(row interface{ Scan(...any) error }) (ManagedDomain, error) {
	var v ManagedDomain
	err := row.Scan(&v.Domain, &v.UserID, &v.RelativeRoot, &v.Primary, &v.Mode, &v.Suspended, &v.Operation, &v.Generation, &v.State)
	return v, err
}

func validManagedRoot(root string) bool {
	if len(root) > 240 {
		return false
	}
	parts := strings.Split(root, "/")
	if len(parts) > 8 {
		return false
	}
	for _, p := range parts {
		if !managedRootSegment.MatchString(p) {
			return false
		}
	}
	return true
}

func rootsOverlap(a, b string) bool {
	return a == b || strings.HasPrefix(a, b+"/") || strings.HasPrefix(b, a+"/")
}

// Native routes and their durable reservation are visible only to their owner
// or an administrator. A global Domains permission is not an entitlement.
func (s *Store) ListManagedDomains(ctx context.Context, d [32]byte, admin bool, now time.Time) ([]ManagedDomain, error) {
	out := []ManagedDomain{}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return out, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return out, e
	}
	rows, e := tx.QueryContext(ctx, `SELECT `+managedColumns+` FROM hosting_managed_domains WHERE (? OR user_id=?) ORDER BY domain LIMIT 101`, admin, a.ID)
	if e != nil {
		return out, e
	}
	defer rows.Close()
	for rows.Next() {
		v, e := scanManaged(rows)
		if e != nil {
			return out, e
		}
		out = append(out, v)
	}
	if e = rows.Err(); e != nil {
		return out, e
	}
	if len(out) > 100 {
		return out, ErrHostingQuota
	}
	return out, tx.Commit()
}

// Reserve or modify the desired route in one SQLite transaction. The caller
// holds the shared hosting mutation lock. No overwrite of a pending intent;
// retry must refer to the exact recorded generation.
func (s *Store) BeginManagedDomain(ctx context.Context, d [32]byte, admin bool, action string, v ManagedDomain, now time.Time) (ManagedDomain, error) {
	if !validHostingDomain(v.Domain) {
		return v, ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return v, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return v, e
	}
	if !admin {
		v.UserID = a.ID
	}
	if v.UserID < 1 || v.UserID > 999999999 {
		return v, ErrHostingInput
	}
	phase, _, e := lifecycleState(ctx, tx, v.UserID)
	if e != nil {
		return v, e
	}
	if phase != "active" {
		return v, ErrAccountConflict
	}
	old, e := scanManaged(tx.QueryRowContext(ctx, `SELECT `+managedColumns+` FROM hosting_managed_domains WHERE domain=?`, v.Domain))
	if e != nil && !errors.Is(e, sql.ErrNoRows) {
		return v, e
	}
	exists := e == nil
	if exists && old.UserID != v.UserID {
		return v, ErrForbidden
	}
	if action == "retry" {
		if !exists {
			return v, ErrAccountNotFound
		}
		if old.State == "active" || old.Generation != v.Generation {
			return v, ErrAccountConflict
		}
		if old.State == "pending" {
			var updated int64
			if e = tx.QueryRowContext(ctx, `SELECT updated_at FROM hosting_managed_domains WHERE domain=?`, old.Domain).Scan(&updated); e != nil {
				return v, e
			}
			if updated > now.Add(-ManagedDomainRecoveryGrace).Unix() {
				return v, ErrManagedDomainPending
			}
		}
		v = old
	} else if action == "create" {
		if exists {
			return v, ErrAccountConflict
		}
		var max, used, total, claimed int
		var enabled bool
		e = tx.QueryRowContext(ctx, `SELECT h.max_sites,u.enabled,(SELECT count(*) FROM hosting_site_owners WHERE user_id=h.user_id),(SELECT count(*) FROM hosting_site_owners),(SELECT count(*) FROM hosting_site_owners WHERE domain=?) FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE h.user_id=?`, v.Domain, v.UserID).Scan(&max, &enabled, &used, &total, &claimed)
		if errors.Is(e, sql.ErrNoRows) {
			return v, ErrAccountNotFound
		}
		if e != nil {
			return v, e
		}
		if !enabled {
			return v, ErrForbidden
		}
		if claimed != 0 {
			return v, ErrAccountConflict
		}
		if used >= max || total >= 100 {
			return v, ErrHostingQuota
		}
		v.Generation = 1
		v.Operation = "apply"
		v.Suspended = false
	} else {
		if !exists {
			return v, ErrAccountNotFound
		}
		if old.State != "active" || v.Generation != old.Generation {
			return v, ErrAccountConflict
		}
		switch action {
		case "configure":
			// Primary replacement has its own atomic, generation-checked action.
			if v.Primary != old.Primary {
				return v, ErrAccountConflict
			}
			// Changing a document root is an explicit switch, not a file move.
			v.Suspended = old.Suspended
			v.Operation = "apply"
		case "suspend", "resume":
			v = old
			v.Suspended = action == "suspend"
			v.Operation = "apply"
		case "delete":
			v = old
			v.Operation = "delete"
		default:
			return v, ErrHostingInput
		}
		v.Generation = old.Generation + 1
	}
	if v.Operation == "apply" {
		// Legacy owners may have a primary layout not yet represented in this table.
		if v.Primary {
			var n int
			if e = tx.QueryRowContext(ctx, `SELECT count(*) FROM hosting_site_owners o WHERE o.user_id=? AND NOT EXISTS(SELECT 1 FROM hosting_managed_domains m WHERE m.domain=o.domain)`, v.UserID).Scan(&n); e != nil {
				return v, e
			}
			if n != 0 {
				return v, ErrAccountConflict
			}
		}
		if !validManagedRoot(v.RelativeRoot) || (v.Mode != "static" && v.Mode != "php") {
			return v, ErrHostingInput
		}
		if !v.Suspended {
			var enabled bool
			if e = tx.QueryRowContext(ctx, `SELECT u.enabled FROM users u JOIN hosting_accounts h ON h.user_id=u.id WHERE u.id=?`, v.UserID).Scan(&enabled); e != nil {
				return v, e
			}
			if !enabled {
				return v, ErrForbidden
			}
		}
		rows, e := tx.QueryContext(ctx, `SELECT relative_root,is_primary,state FROM hosting_managed_domains WHERE user_id=? AND domain<>?`, v.UserID, v.Domain)
		if e != nil {
			return v, e
		}
		for rows.Next() {
			var root, state string
			var primary bool
			if e = rows.Scan(&root, &primary, &state); e != nil {
				rows.Close()
				return v, e
			}
			if rootsOverlap(root, v.RelativeRoot) || (primary && v.Primary) || state != "active" {
				rows.Close()
				return v, ErrAccountConflict
			}
		}
		if e = rows.Err(); e != nil {
			rows.Close()
			return v, e
		}
		rows.Close()
	}
	v.State = "pending"
	if action == "create" {
		if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_site_owners(domain,user_id,updated_at) VALUES(?,?,?)`, v.Domain, v.UserID, now.Unix()); e != nil {
			return v, e
		}
		_, e = tx.ExecContext(ctx, `INSERT INTO hosting_managed_domains(`+managedColumns+`,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)`, v.Domain, v.UserID, v.RelativeRoot, v.Primary, v.Mode, v.Suspended, v.Operation, v.Generation, v.State, now.Unix())
	} else {
		_, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET relative_root=?,is_primary=?,mode=?,suspended=?,operation=?,generation=?,state=?,updated_at=? WHERE domain=? AND user_id=?`, v.RelativeRoot, v.Primary, v.Mode, v.Suspended, v.Operation, v.Generation, v.State, now.Unix(), v.Domain, v.UserID)
	}
	if e != nil {
		return v, e
	}
	if e = audit(ctx, tx, a.ID, v.UserID, "hosting.domain."+action+".requested", now.Unix()); e != nil {
		return v, e
	}
	return v, tx.Commit()
}

// ClaimStaleManagedDomain reserves one previously authorized, interrupted
// operation for recovery. The caller serializes with live domain mutations.
// A fresh timestamp prevents another recovery attempt while the worker may
// still be running. Failed operations require an explicit owner/admin retry.
func (s *Store) ClaimStaleManagedDomain(ctx context.Context, now time.Time) (ManagedDomain, bool, error) {
	var v ManagedDomain
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return v, false, e
	}
	defer tx.Rollback()
	v, e = scanManaged(tx.QueryRowContext(ctx, `SELECT `+managedColumns+` FROM hosting_managed_domains WHERE state='pending' AND updated_at<=? ORDER BY updated_at,domain LIMIT 1`, now.Add(-ManagedDomainRecoveryGrace).Unix()))
	if errors.Is(e, sql.ErrNoRows) {
		return v, false, nil
	}
	if e != nil {
		return v, false, e
	}
	result, e := tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET updated_at=? WHERE domain=? AND user_id=? AND generation=? AND state='pending' AND updated_at<=?`, now.Unix(), v.Domain, v.UserID, v.Generation, now.Add(-ManagedDomainRecoveryGrace).Unix())
	if e != nil {
		return v, false, e
	}
	n, e := result.RowsAffected()
	if e != nil {
		return v, false, e
	}
	if n != 1 {
		return v, false, ErrAccountConflict
	}
	if _, e = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES(NULL,?,'hosting.domain.recovery.requested','success',?)`, v.UserID, now.Unix()); e != nil {
		return v, false, e
	}
	if e = tx.Commit(); e != nil {
		return v, false, e
	}
	return v, true, nil
}

// The result is tied to a generation. A timeout is not a successful delete.
// This internal method does not depend on the HTTP session still being live.
func (s *Store) FinishManagedDomain(ctx context.Context, v ManagedDomain, success bool, now time.Time) error {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	old, e := scanManaged(tx.QueryRowContext(ctx, `SELECT `+managedColumns+` FROM hosting_managed_domains WHERE domain=?`, v.Domain))
	if e != nil {
		return e
	}
	if old.UserID != v.UserID || old.Generation != v.Generation || old.State != "pending" {
		return ErrAccountConflict
	}
	state := "failed"
	if success {
		state = "active"
	}
	if success && old.Operation == "delete" {
		if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_managed_domains WHERE domain=?`, v.Domain); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_site_owners WHERE domain=? AND user_id=?`, v.Domain, v.UserID); e != nil {
			return e
		}
	} else if _, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET state=?,updated_at=? WHERE domain=?`, state, now.Unix(), v.Domain); e != nil {
		return e
	}
	outcome := "failure"
	if success {
		outcome = "success"
	}
	if _, e = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES(NULL,?,?,?,?)`, old.UserID, "hosting.domain."+old.Operation+".completed", outcome, now.Unix()); e != nil {
		return e
	}
	if e = finishAccountLifecycle(ctx, tx, v.UserID, now.Unix()); e != nil {
		return e
	}
	return tx.Commit()
}

func (s *Store) IsManagedDomain(ctx context.Context, domain string) (bool, error) {
	var found bool
	e := s.db.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM hosting_managed_domains WHERE domain=?)`, domain).Scan(&found)
	return found, e
}
