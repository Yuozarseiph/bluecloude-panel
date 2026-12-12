//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

// The first supported cohort is native-only accounts without databases. Mixed
// legacy accounts and DB credentials need a separate, verified freeze policy.
var ErrAccountLifecycleUnsupported = errors.New("account lifecycle prerequisites not met")

// lifecycleState is used by other mutation paths under the same transaction.
func lifecycleState(ctx context.Context, tx *sql.Tx, id int64) (phase string, revision int64, err error) {
	err = tx.QueryRowContext(ctx, `SELECT phase,revision FROM hosting_account_lifecycle WHERE user_id=?`, id).Scan(&phase, &revision)
	if errors.Is(err, sql.ErrNoRows) {
		return "active", 0, nil
	}
	return
}

// BeginAccountLifecycle commits the whole account intent and revokes sessions
// before any route worker runs. Individual route generations remain the sole
// authority for Nginx/PHP and are replayed by the existing recovery loop.
func (s *Store) BeginAccountLifecycle(ctx context.Context, d [32]byte, id, revision int64, action string, now time.Time) error {
	if id < 1 || id > 999999999 || revision < 0 || revision >= 2147483647 || (action != "suspend" && action != "resume" && action != "retry") {
		return ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	t := now.Unix()
	a, _, e := actor(ctx, tx, d, true, t)
	if e != nil {
		return e
	}
	if a.ID == id {
		return ErrForbidden
	}
	phase, rev, e := lifecycleState(ctx, tx, id)
	if e != nil {
		return e
	}
	if revision != rev {
		return ErrAccountConflict
	}
	var enabled bool
	var role string
	var domains, legacy, dbs, blocked, custom, exhausted int
	e = tx.QueryRowContext(ctx, `SELECT u.enabled,u.role,
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id),
    (SELECT count(*) FROM hosting_site_owners o WHERE o.user_id=u.id AND NOT EXISTS(SELECT 1 FROM hosting_managed_domains m WHERE m.domain=o.domain AND m.user_id=o.user_id)),
    (SELECT count(*) FROM hosting_databases WHERE user_id=u.id),
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id AND (state<>'active' OR operation<>'apply')),
    (SELECT count(*) FROM role_assignments WHERE user_id=u.id),
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id AND generation>=2147483646)
    FROM users u JOIN hosting_accounts h ON h.user_id=u.id WHERE u.id=?`, id).Scan(&enabled, &role, &domains, &legacy, &dbs, &blocked, &custom, &exhausted)
	if errors.Is(e, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if e != nil {
		return e
	}
	if role != "user" || custom != 0 || domains == 0 || legacy != 0 || dbs != 0 {
		return ErrAccountLifecycleUnsupported
	}
	// Queue timestamp is eligible immediately; a claimed worker receives a
	// fresh timestamp and the usual 120-second crash grace.
	queued := now.Add(-ManagedDomainRecoveryGrace).Unix()
	if queued <= 0 {
		return ErrHostingInput
	}
	switch action {
	case "suspend":
		if phase != "active" || !enabled || blocked != 0 || exhausted != 0 {
			return ErrAccountConflict
		}
		if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_account_lifecycle(user_id,phase,revision,updated_at) VALUES(?,'suspending',?,?) ON CONFLICT(user_id) DO UPDATE SET phase='suspending',revision=excluded.revision,updated_at=excluded.updated_at`, id, rev+1, t); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_account_resume_domains(domain,user_id) SELECT domain,user_id FROM hosting_managed_domains WHERE user_id=? AND suspended=0`, id); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE users SET enabled=0,updated_at=MAX(updated_at,?) WHERE id=?`, t, id); e != nil {
			return e
		}
		if e = revokeAll(ctx, tx, id, t); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET suspended=1,generation=generation+1,state='pending',updated_at=? WHERE user_id=? AND domain IN (SELECT domain FROM hosting_account_resume_domains WHERE user_id=?)`, queued, id, id); e != nil {
			return e
		}
	case "resume":
		if phase != "suspended" || enabled || blocked != 0 {
			return ErrAccountConflict
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_account_lifecycle SET phase='resuming',revision=revision+1,updated_at=? WHERE user_id=?`, t, id); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET suspended=0,generation=generation+1,state='pending',updated_at=? WHERE user_id=? AND domain IN (SELECT domain FROM hosting_account_resume_domains WHERE user_id=?)`, queued, id, id); e != nil {
			return e
		}
	case "retry":
		if (phase != "suspending" && phase != "resuming") || enabled {
			return ErrAccountConflict
		}
		res, err := tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET state='pending',updated_at=? WHERE user_id=? AND state='failed' AND domain IN (SELECT domain FROM hosting_account_resume_domains WHERE user_id=?)`, queued, id, id)
		if err != nil {
			return err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return err
		}
		if n == 0 {
			return ErrAccountConflict
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_account_lifecycle SET revision=revision+1,updated_at=? WHERE user_id=?`, t, id); e != nil {
			return e
		}
	}
	if e = audit(ctx, tx, a.ID, id, "hosting.account."+action+".requested", t); e != nil {
		return e
	}
	if e = finishAccountLifecycle(ctx, tx, id, t); e != nil {
		return e
	}
	return tx.Commit()
}

// Called in the same transaction as the verified route completion. Failed
// routes keep the transition visible and login blocked; no optimistic success.
func finishAccountLifecycle(ctx context.Context, tx *sql.Tx, id, now int64) error {
	phase, _, e := lifecycleState(ctx, tx, id)
	if e != nil {
		return e
	}
	if phase != "suspending" && phase != "resuming" {
		return nil
	}
	var pending int
	if e = tx.QueryRowContext(ctx, `SELECT count(*) FROM hosting_account_resume_domains r JOIN hosting_managed_domains m ON m.domain=r.domain AND m.user_id=r.user_id WHERE r.user_id=? AND (m.state<>'active' OR m.operation<>'apply' OR m.suspended<>?)`, id, phase == "suspending").Scan(&pending); e != nil {
		return e
	}
	if pending != 0 {
		return nil
	}
	next, event := "suspended", "hosting.account.suspend.completed"
	if phase == "resuming" {
		next, event = "active", "hosting.account.resume.completed"
	}
	if _, e = tx.ExecContext(ctx, `UPDATE hosting_account_lifecycle SET phase=?,updated_at=? WHERE user_id=?`, next, now, id); e != nil {
		return e
	}
	if phase == "resuming" {
		if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_account_resume_domains WHERE user_id=?`, id); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE users SET enabled=1,updated_at=MAX(updated_at,?) WHERE id=?`, now, id); e != nil {
			return e
		}
	}
	_, e = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES(NULL,?,?,'success',?)`, id, event, now)
	return e
}
