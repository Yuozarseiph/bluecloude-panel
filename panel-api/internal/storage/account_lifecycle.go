//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

// Native accounts with native domains and/or managed MariaDB databases are
// supported. Mixed legacy site ownership and custom RBAC roles remain excluded.
var ErrAccountLifecycleUnsupported = errors.New("account lifecycle prerequisites not met")

// lifecycleState is used by other mutation paths under the same transaction.
func lifecycleState(ctx context.Context, tx *sql.Tx, id int64) (phase string, revision int64, err error) {
	err = tx.QueryRowContext(ctx, `SELECT CASE WHEN termination_pending=1 THEN 'terminating' ELSE phase END,revision FROM hosting_account_lifecycle WHERE user_id=?`, id).Scan(&phase, &revision)
	if errors.Is(err, sql.ErrNoRows) {
		return "active", 0, nil
	}
	return
}

// BeginAccountLifecycle starts a hosting lifecycle transition for accounts
// without requiring callers to inspect the optional database lock sync step.
func (s *Store) BeginAccountLifecycle(ctx context.Context, d [32]byte, id, revision int64, action string, now time.Time) error {
	_, _, err := s.BeginAccountLifecycleSync(ctx, d, id, revision, action, now)
	return err
}

// BeginAccountLifecycleSync commits the whole account intent and revokes
// sessions before any route or database worker runs.
func (s *Store) BeginAccountLifecycleSync(ctx context.Context, d [32]byte, id, revision int64, action string, now time.Time) (needDBSync bool, dbAction string, err error) {
	if id < 1 || id > 999999999 || revision < 0 || revision >= 2147483647 || (action != "suspend" && action != "resume" && action != "retry") {
		return false, "", ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return false, "", e
	}
	defer tx.Rollback()
	t := now.Unix()
	a, _, e := actor(ctx, tx, d, true, t)
	if e != nil {
		return false, "", e
	}
	if a.ID == id {
		return false, "", ErrForbidden
	}
	phase, rev, e := lifecycleState(ctx, tx, id)
	if e != nil {
		return false, "", e
	}
	if revision != rev {
		return false, "", ErrAccountConflict
	}
	var enabled bool
	var role string
	var domains, legacy, dbs, blocked, blockedDBs, custom, exhausted int
	e = tx.QueryRowContext(ctx, `SELECT u.enabled,u.role,
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id),
    (SELECT count(*) FROM hosting_site_owners o WHERE o.user_id=u.id AND NOT EXISTS(SELECT 1 FROM hosting_managed_domains m WHERE m.domain=o.domain AND m.user_id=o.user_id)),
    (SELECT count(*) FROM hosting_databases WHERE user_id=u.id),
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id AND (state<>'active' OR operation<>'apply')),
    (SELECT count(*) FROM hosting_databases WHERE user_id=u.id AND state<>'active'),
    (SELECT count(*) FROM role_assignments WHERE user_id=u.id),
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id AND generation>=2147483646)
    FROM users u JOIN hosting_accounts h ON h.user_id=u.id WHERE u.id=?`, id).Scan(&enabled, &role, &domains, &legacy, &dbs, &blocked, &blockedDBs, &custom, &exhausted)
	if errors.Is(e, sql.ErrNoRows) {
		return false, "", ErrAccountNotFound
	}
	if e != nil {
		return false, "", e
	}
	if role != "user" || custom != 0 || legacy != 0 || (domains == 0 && dbs == 0) {
		return false, "", ErrAccountLifecycleUnsupported
	}
	// Queue timestamp is eligible immediately; a claimed worker receives a
	// fresh timestamp and the usual 120-second crash grace.
	queued := now.Add(-ManagedDomainRecoveryGrace).Unix()
	if queued <= 0 {
		return false, "", ErrHostingInput
	}
	switch action {
	case "suspend":
		if phase != "active" || !enabled || blocked != 0 || blockedDBs != 0 || exhausted != 0 {
			return false, "", ErrAccountConflict
		}
		dbPending := 0
		if dbs > 0 {
			dbPending = 1
			needDBSync = true
			dbAction = "lock_account"
		}
		if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_account_lifecycle(user_id,phase,revision,db_sync_pending,updated_at) VALUES(?,'suspending',?,?,?) ON CONFLICT(user_id) DO UPDATE SET phase='suspending',revision=excluded.revision,db_sync_pending=excluded.db_sync_pending,updated_at=excluded.updated_at`, id, rev+1, dbPending, t); e != nil {
			return false, "", e
		}
		if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_account_resume_domains(domain,user_id) SELECT domain,user_id FROM hosting_managed_domains WHERE user_id=? AND suspended=0`, id); e != nil {
			return false, "", e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE users SET enabled=0,updated_at=MAX(updated_at,?) WHERE id=?`, t, id); e != nil {
			return false, "", e
		}
		if e = revokeAll(ctx, tx, id, t); e != nil {
			return false, "", e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET suspended=1,generation=generation+1,state='pending',updated_at=? WHERE user_id=? AND domain IN (SELECT domain FROM hosting_account_resume_domains WHERE user_id=?)`, queued, id, id); e != nil {
			return false, "", e
		}
	case "resume":
		if phase != "suspended" || enabled || blocked != 0 || blockedDBs != 0 {
			return false, "", ErrAccountConflict
		}
		dbPending := 0
		if dbs > 0 {
			dbPending = 1
			needDBSync = true
			dbAction = "unlock_account"
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_account_lifecycle SET phase='resuming',revision=revision+1,db_sync_pending=?,updated_at=? WHERE user_id=?`, dbPending, t, id); e != nil {
			return false, "", e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET suspended=0,generation=generation+1,state='pending',updated_at=? WHERE user_id=? AND domain IN (SELECT domain FROM hosting_account_resume_domains WHERE user_id=?)`, queued, id, id); e != nil {
			return false, "", e
		}
	case "retry":
		if (phase != "suspending" && phase != "resuming") || enabled {
			return false, "", ErrAccountConflict
		}
		var dbPending int
		if e = tx.QueryRowContext(ctx, `SELECT db_sync_pending FROM hosting_account_lifecycle WHERE user_id=?`, id).Scan(&dbPending); e != nil {
			return false, "", e
		}
		res, err := tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET state='pending',updated_at=? WHERE user_id=? AND state='failed' AND domain IN (SELECT domain FROM hosting_account_resume_domains WHERE user_id=?)`, queued, id, id)
		if err != nil {
			return false, "", err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return false, "", err
		}
		if n == 0 && dbPending == 0 {
			return false, "", ErrAccountConflict
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_account_lifecycle SET revision=revision+1,updated_at=? WHERE user_id=?`, t, id); e != nil {
			return false, "", e
		}
		if dbPending == 1 {
			needDBSync = true
			if phase == "suspending" {
				dbAction = "lock_account"
			} else {
				dbAction = "unlock_account"
			}
		}
	}
	if e = audit(ctx, tx, a.ID, id, "hosting.account."+action+".requested", t); e != nil {
		return false, "", e
	}
	if e = finishAccountLifecycle(ctx, tx, id, t); e != nil {
		return false, "", e
	}
	return needDBSync, dbAction, tx.Commit()
}

// CompleteAccountDatabaseSync clears the pending MariaDB lock/unlock flag and
// advances lifecycle completion when no managed domain updates remain pending.
func (s *Store) CompleteAccountDatabaseSync(ctx context.Context, id int64, now time.Time) error {
	if id < 1 || id > 999999999 {
		return ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	t := now.Unix()
	if _, e = tx.ExecContext(ctx, `UPDATE hosting_account_lifecycle SET db_sync_pending=0,updated_at=MAX(updated_at,?) WHERE user_id=? AND phase IN ('suspending','resuming')`, t, id); e != nil {
		return e
	}
	if e = finishAccountLifecycle(ctx, tx, id, t); e != nil {
		return e
	}
	return tx.Commit()
}

// PrepareAccountTermination validates eligibility, disables panel access, and
// transitions remaining native domains and MariaDB databases into deletion state.
func (s *Store) PrepareAccountTermination(ctx context.Context, d [32]byte, id int64, confirmLogin string, now time.Time) ([]ManagedDomain, []HostingDatabase, error) {
	if id < 1 || id > 999999999 || confirmLogin == "" {
		return nil, nil, ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return nil, nil, e
	}
	defer tx.Rollback()
	t := now.Unix()
	a, _, e := actor(ctx, tx, d, true, t)
	if e != nil {
		return nil, nil, e
	}
	if a.ID == id {
		return nil, nil, ErrForbidden
	}
	var login, role string
	var custom, legacy, blockedDomains, creatingDBs int
	grace := now.Add(-ManagedDomainRecoveryGrace).Unix()
	e = tx.QueryRowContext(ctx, `SELECT u.login_name,u.role,
    (SELECT count(*) FROM role_assignments WHERE user_id=u.id),
    (SELECT count(*) FROM hosting_site_owners o WHERE o.user_id=u.id AND NOT EXISTS(SELECT 1 FROM hosting_managed_domains m WHERE m.domain=o.domain AND m.user_id=o.user_id)),
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=u.id AND (generation>=2147483646 OR (state='pending' AND updated_at>?) OR (state='failed' AND operation<>'delete'))),
    (SELECT count(*) FROM hosting_databases WHERE user_id=u.id AND state='creating')
    FROM users u JOIN hosting_accounts h ON h.user_id=u.id WHERE u.id=?`, grace, id).Scan(&login, &role, &custom, &legacy, &blockedDomains, &creatingDBs)
	if errors.Is(e, sql.ErrNoRows) {
		return nil, nil, ErrAccountNotFound
	}
	if e != nil {
		return nil, nil, e
	}
	if login != confirmLogin {
		return nil, nil, ErrHostingInput
	}
	if role != "user" || custom != 0 || legacy != 0 {
		return nil, nil, ErrAccountLifecycleUnsupported
	}
	phase, revision, e := lifecycleState(ctx, tx, id)
	if e != nil {
		return nil, nil, e
	}
	if phase == "suspending" || phase == "resuming" || revision >= 2147483647 || blockedDomains != 0 || creatingDBs != 0 {
		return nil, nil, ErrAccountConflict
	}
	if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_account_resume_domains WHERE user_id=?`, id); e != nil {
		return nil, nil, e
	}
	// Retain the suspended phase for all existing worker/login guards. The
	// separate intent bit is exposed as terminating and only cleared by finalize.
	if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_account_lifecycle(user_id,phase,revision,updated_at,db_sync_pending,termination_pending) VALUES(?,'suspended',?,?,0,1) ON CONFLICT(user_id) DO UPDATE SET phase='suspended',revision=excluded.revision,updated_at=excluded.updated_at,db_sync_pending=0,termination_pending=1`, id, revision+1, t); e != nil {
		return nil, nil, e
	}
	if _, e = tx.ExecContext(ctx, `UPDATE users SET enabled=0,updated_at=MAX(updated_at,?) WHERE id=?`, t, id); e != nil {
		return nil, nil, e
	}
	if e = revokeAll(ctx, tx, id, t); e != nil {
		return nil, nil, e
	}
	if _, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET operation='delete',generation=generation+1,state='pending',updated_at=? WHERE user_id=? AND operation<>'delete'`, t, id); e != nil {
		return nil, nil, e
	}
	if _, e = tx.ExecContext(ctx, `UPDATE hosting_managed_domains SET state='pending',updated_at=? WHERE user_id=? AND operation='delete'`, t, id); e != nil {
		return nil, nil, e
	}
	dRows, e := tx.QueryContext(ctx, `SELECT `+managedColumns+` FROM hosting_managed_domains WHERE user_id=? ORDER BY domain`, id)
	if e != nil {
		return nil, nil, e
	}
	var domains []ManagedDomain
	for dRows.Next() {
		v, err := scanManaged(dRows)
		if err != nil {
			dRows.Close()
			return nil, nil, err
		}
		domains = append(domains, v)
	}
	if e = dRows.Err(); e != nil {
		dRows.Close()
		return nil, nil, e
	}
	dRows.Close()
	if _, e = tx.ExecContext(ctx, `UPDATE hosting_databases SET state='deleting' WHERE user_id=?`, id); e != nil {
		return nil, nil, e
	}
	dbRows, e := tx.QueryContext(ctx, `SELECT db.db_name,u.id,u.login_name,db.db_user,db.state,db.created_at FROM hosting_databases db JOIN users u ON u.id=db.user_id WHERE db.user_id=? ORDER BY db.db_name`, id)
	if e != nil {
		return nil, nil, e
	}
	var dbs []HostingDatabase
	for dbRows.Next() {
		var db HostingDatabase
		if err := dbRows.Scan(&db.DBName, &db.UserID, &db.Login, &db.DBUser, &db.State, &db.CreatedAt); err != nil {
			dbRows.Close()
			return nil, nil, err
		}
		dbs = append(dbs, db)
	}
	if e = dbRows.Err(); e != nil {
		dbRows.Close()
		return nil, nil, e
	}
	dbRows.Close()
	if e = audit(ctx, tx, a.ID, id, "hosting.account.terminate.requested", t); e != nil {
		return nil, nil, e
	}
	return domains, dbs, tx.Commit()
}

// FinalizeAccountTermination removes hosting account metadata after every domain,
// database, and Linux artifact has been verified deleted. The disabled users row
// is retained to preserve audit log integrity.
func (s *Store) FinalizeAccountTermination(ctx context.Context, d [32]byte, id int64, now time.Time) error {
	if id < 1 || id > 999999999 {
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
	var remDomains, remOwners, remDBs, remResume, intent int
	e = tx.QueryRowContext(ctx, `SELECT
    (SELECT count(*) FROM hosting_managed_domains WHERE user_id=?),
    (SELECT count(*) FROM hosting_site_owners WHERE user_id=?),
    (SELECT count(*) FROM hosting_databases WHERE user_id=?),
    (SELECT count(*) FROM hosting_account_resume_domains WHERE user_id=?),
    (SELECT count(*) FROM hosting_account_lifecycle l JOIN users u ON u.id=l.user_id WHERE l.user_id=? AND l.termination_pending=1 AND l.phase='suspended' AND u.enabled=0 AND u.role='user')`, id, id, id, id, id).Scan(&remDomains, &remOwners, &remDBs, &remResume, &intent)
	if e != nil {
		return e
	}
	if remDomains != 0 || remOwners != 0 || remDBs != 0 || remResume != 0 || intent != 1 {
		return ErrAccountConflict
	}
	if _, e = tx.ExecContext(ctx, `UPDATE hosting_account_lifecycle SET termination_pending=0 WHERE user_id=? AND termination_pending=1`, id); e != nil {
		return e
	}
	res, e := tx.ExecContext(ctx, `DELETE FROM hosting_accounts WHERE user_id=?`, id)
	if e != nil {
		return e
	}
	n, e := res.RowsAffected()
	if e != nil {
		return e
	}
	if n == 0 {
		return ErrAccountNotFound
	}
	if e = audit(ctx, tx, a.ID, id, "hosting.account.terminate.completed", t); e != nil {
		return e
	}
	return tx.Commit()
}

// Called in the same transaction as the verified domain or database completion.
// Failed items keep the transition visible and login blocked; no optimistic success.
func finishAccountLifecycle(ctx context.Context, tx *sql.Tx, id, now int64) error {
	var phase string
	var dbPending int
	e := tx.QueryRowContext(ctx, `SELECT phase,db_sync_pending FROM hosting_account_lifecycle WHERE user_id=?`, id).Scan(&phase, &dbPending)
	if errors.Is(e, sql.ErrNoRows) {
		return nil
	}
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
	if pending != 0 || dbPending != 0 {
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
