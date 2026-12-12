//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

// PromoteManagedDomain changes the primary designation only. Neither route,
// runtime, root nor file ownership is changed. The caller holds the shared
// hosting mutation lock. Both route generations and the expected primary
// are checked to reject conflicting views.
// Route generations deliberately remain unchanged: the root worker journals
// each generation, and primary designation is not part of the serving route.
func (s *Store) PromoteManagedDomain(ctx context.Context, d [32]byte, admin bool, target ManagedDomain, previous string, previousGeneration int64, now time.Time) error {
	if !validHostingDomain(target.Domain) || target.Generation < 1 || (previous == "" && previousGeneration != 0) || (previous != "" && (!validHostingDomain(previous) || previousGeneration < 1)) || previous == target.Domain {
		return ErrHostingInput
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	a, _, err := actor(ctx, tx, d, admin, now.Unix())
	if err != nil {
		return err
	}
	if !admin {
		if target.UserID != 0 && target.UserID != a.ID {
			return ErrForbidden
		}
		target.UserID = a.ID
	}
	if target.UserID < 1 || target.UserID > 999999999 {
		return ErrHostingInput
	}
	v, err := scanManaged(tx.QueryRowContext(ctx, `SELECT `+managedColumns+` FROM hosting_managed_domains WHERE domain=?`, target.Domain))
	if errors.Is(err, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if err != nil {
		return err
	}
	if v.UserID != target.UserID {
		return ErrForbidden
	}
	if v.Generation != target.Generation || v.State != "active" || v.Operation != "apply" || v.Primary || v.Suspended {
		return ErrAccountConflict
	}
	var enabled bool
	var blocked, legacy int
	err = tx.QueryRowContext(ctx, `SELECT u.enabled,
 (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id AND (state<>'active' OR operation<>'apply')),
 (SELECT count(*) FROM hosting_site_owners o WHERE o.user_id=u.id AND NOT EXISTS(SELECT 1 FROM hosting_managed_domains m WHERE m.domain=o.domain))
 FROM users u JOIN hosting_accounts h ON h.user_id=u.id WHERE u.id=?`, v.UserID).Scan(&enabled, &blocked, &legacy)
	if errors.Is(err, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if err != nil {
		return err
	}
	if !enabled {
		return ErrForbidden
	}
	if blocked != 0 || legacy != 0 {
		return ErrAccountConflict
	}
	old, err := scanManaged(tx.QueryRowContext(ctx, `SELECT `+managedColumns+` FROM hosting_managed_domains WHERE user_id=? AND is_primary=1`, v.UserID))
	if errors.Is(err, sql.ErrNoRows) {
		if previous != "" {
			return ErrAccountConflict
		}
	} else if err != nil {
		return err
	} else {
		if old.Domain != previous || old.Generation != previousGeneration {
			return ErrAccountConflict
		}
		res, err := tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET is_primary=0,updated_at=? WHERE domain=? AND user_id=? AND generation=? AND is_primary=1`, now.Unix(), old.Domain, v.UserID, old.Generation)
		if err != nil {
			return err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return err
		}
		if n != 1 {
			return ErrAccountConflict
		}
	}
	res, err := tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET is_primary=1,updated_at=? WHERE domain=? AND user_id=? AND generation=? AND is_primary=0`, now.Unix(), v.Domain, v.UserID, v.Generation)
	if err != nil {
		return err
	}
	n, err := res.RowsAffected()
	if err != nil {
		return err
	}
	if n != 1 {
		return ErrAccountConflict
	}
	if err = audit(ctx, tx, a.ID, v.UserID, "hosting.domain.promote_primary", now.Unix()); err != nil {
		return err
	}
	return tx.Commit()
}
