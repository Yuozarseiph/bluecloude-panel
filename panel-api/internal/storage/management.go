//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

var (
	ErrForbidden       = errors.New("operation not permitted")
	ErrAccountConflict = errors.New("account conflict")
	ErrAccountNotFound = errors.New("account not found")
)

type Account struct {
	ID        int64  `json:"id"`
	Login     string `json:"login"`
	Role      string `json:"role"`
	Enabled   bool   `json:"enabled"`
	CreatedAt int64  `json:"created_at"`
	UpdatedAt int64  `json:"updated_at"`
}
type AuditEvent struct {
	ID        int64   `json:"id"`
	Actor     *string `json:"actor"`
	Target    *string `json:"target"`
	Code      string  `json:"event_code"`
	Outcome   string  `json:"outcome"`
	CreatedAt int64   `json:"created_at"`
}

// Reauthorize inside the transaction, not just at the HTTP boundary. The
// bearer is never persisted; the caller provides its digest and server time.
func actor(ctx context.Context, tx *sql.Tx, digest [32]byte, admin bool, now int64) (Account, string, error) {
	var a Account
	var hash string
	err := tx.QueryRowContext(ctx, `SELECT u.id,u.login_name,u.role,u.enabled,u.password_hash FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_digest=? AND s.revoked_at IS NULL AND u.enabled=1 AND s.last_seen_at<=? AND s.idle_expires_at>? AND s.absolute_expires_at>?`, digest[:], now, now, now).Scan(&a.ID, &a.Login, &a.Role, &a.Enabled, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		return a, "", ErrSessionInvalid
	}
	if err != nil {
		return a, "", err
	}
	if admin && a.Role != "admin" {
		return a, "", ErrForbidden
	}
	return a, hash, nil
}
func audit(ctx context.Context, tx *sql.Tx, by, target int64, code string, now int64) error {
	_, err := tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES (?,?,?,'success',?)`, by, target, code, now)
	return err
}
func revokeAll(ctx context.Context, tx *sql.Tx, id, now int64) error {
	_, err := tx.ExecContext(ctx, `UPDATE sessions SET revoked_at=MAX(?,created_at,last_seen_at) WHERE user_id=? AND revoked_at IS NULL`, now, id)
	return err
}
func (s *Store) ListAccounts(ctx context.Context, digest [32]byte, after int64, now time.Time) ([]Account, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return nil, e
	}
	defer tx.Rollback()
	if _, _, e = actor(ctx, tx, digest, true, now.Unix()); e != nil {
		return nil, e
	}
	rows, e := tx.QueryContext(ctx, `SELECT u.id,u.login_name,CASE WHEN u.role='admin' THEN u.role ELSE COALESCE('custom:'||a.role_name,u.role) END,u.enabled,u.created_at,u.updated_at FROM users u LEFT JOIN role_assignments a ON a.user_id=u.id WHERE u.id>? ORDER BY u.id LIMIT 51`, after)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := make([]Account, 0, 51)
	for rows.Next() {
		var a Account
		if e = rows.Scan(&a.ID, &a.Login, &a.Role, &a.Enabled, &a.CreatedAt, &a.UpdatedAt); e != nil {
			return nil, e
		}
		out = append(out, a)
	}
	if e = rows.Err(); e != nil {
		return nil, e
	}
	return out, tx.Commit()
}
func (s *Store) CreateAccount(ctx context.Context, digest [32]byte, login, role, hash string, now time.Time) (int64, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback()
	t := now.Unix()
	a, _, e := actor(ctx, tx, digest, true, t)
	if e != nil {
		return 0, e
	}
	var exists int
	if e = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM users WHERE login_name=?)`, login).Scan(&exists); e != nil {
		return 0, e
	}
	if exists != 0 {
		return 0, ErrAccountConflict
	}
	base, e := validateRole(ctx, tx, role)
	if e != nil {
		return 0, e
	}
	r, e := tx.ExecContext(ctx, `INSERT INTO users(login_name,role,password_hash,enabled,created_at,updated_at) VALUES (?,?,?,1,?,?)`, login, base, hash, t, t)
	if e != nil {
		return 0, e
	}
	id, e := r.LastInsertId()
	if e != nil {
		return 0, e
	}
	if e = assignRole(ctx, tx, id, role); e != nil {
		return 0, e
	}
	if e = audit(ctx, tx, a.ID, id, "user.create", t); e != nil {
		return 0, e
	}
	return id, tx.Commit()
}

// ChangeAccount never changes the acting account. Thus an active admin always
// remains after a successful disable/demotion, including concurrent requests.
// A changed role, password or enabled state invalidates all target sessions.
func (s *Store) ChangeAccount(ctx context.Context, digest [32]byte, id int64, role string, enabled bool, newHash string, revokeOnly bool, now time.Time) error {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	t := now.Unix()
	a, _, e := actor(ctx, tx, digest, true, t)
	if e != nil {
		return e
	}
	if a.ID == id {
		return ErrForbidden
	}
	var oldRole string
	var oldEnabled bool
	e = tx.QueryRowContext(ctx, `SELECT role,enabled FROM users WHERE id=?`, id).Scan(&oldRole, &oldEnabled)
	if errors.Is(e, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if e != nil {
		return e
	}
	code := "user.update"
	switch {
	case revokeOnly:
		code = "user.revoke_sessions"
	case newHash != "":
		code = "user.reset_password"
		_, e = tx.ExecContext(ctx, `UPDATE users SET password_hash=?,updated_at=MAX(updated_at,?) WHERE id=?`, newHash, t, id)
	default:
		phase, _, err := lifecycleState(ctx, tx, id)
		if err != nil {
			return err
		}
		if phase != "active" {
			return ErrAccountConflict
		}
		oldEffective, _, err := effectiveRole(ctx, tx, id, oldRole)
		if err != nil {
			return err
		}
		base, err := validateRole(ctx, tx, role)
		if err != nil {
			return err
		}
		if role == oldEffective && enabled == oldEnabled {
			return nil
		}
		_, e = tx.ExecContext(ctx, `UPDATE users SET role=?,enabled=?,updated_at=MAX(updated_at,?) WHERE id=?`, base, enabled, t, id)
		if e == nil {
			e = assignRole(ctx, tx, id, role)
		}
	}
	if e != nil {
		return e
	}
	if e = revokeAll(ctx, tx, id, t); e != nil {
		return e
	}
	if e = audit(ctx, tx, a.ID, id, code, t); e != nil {
		return e
	}
	return tx.Commit()
}
func (s *Store) AccountLogin(ctx context.Context, digest [32]byte, id int64, now time.Time) (string, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return "", e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, digest, true, now.Unix())
	if e != nil {
		return "", e
	}
	if a.ID == id {
		return "", ErrForbidden
	}
	var login string
	e = tx.QueryRowContext(ctx, `SELECT login_name FROM users WHERE id=?`, id).Scan(&login)
	if errors.Is(e, sql.ErrNoRows) {
		e = ErrAccountNotFound
	}
	if e != nil {
		return "", e
	}
	return login, tx.Commit()
}
func (s *Store) OwnCredential(ctx context.Context, digest [32]byte, now time.Time) (Account, string, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return Account{}, "", e
	}
	defer tx.Rollback()
	a, h, e := actor(ctx, tx, digest, false, now.Unix())
	if e != nil {
		return a, "", e
	}
	return a, h, tx.Commit()
}
func (s *Store) ChangeOwnPassword(ctx context.Context, digest [32]byte, expected, newHash string, now time.Time) error {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	t := now.Unix()
	a, h, e := actor(ctx, tx, digest, false, t)
	if e != nil {
		return e
	}
	if h != expected {
		return ErrSessionInvalid
	}
	if _, e = tx.ExecContext(ctx, `UPDATE users SET password_hash=?,updated_at=MAX(updated_at,?) WHERE id=?`, newHash, t, a.ID); e != nil {
		return e
	}
	if e = revokeAll(ctx, tx, a.ID, t); e != nil {
		return e
	}
	if e = audit(ctx, tx, a.ID, a.ID, "auth.password_change", t); e != nil {
		return e
	}
	return tx.Commit()
}
func (s *Store) RevokeOwnSessions(ctx context.Context, digest [32]byte, now time.Time) error {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	t := now.Unix()
	a, _, e := actor(ctx, tx, digest, false, t)
	if e != nil {
		return e
	}
	if e = revokeAll(ctx, tx, a.ID, t); e != nil {
		return e
	}
	if e = audit(ctx, tx, a.ID, a.ID, "auth.revoke_all", t); e != nil {
		return e
	}
	return tx.Commit()
}
func (s *Store) ListAudit(ctx context.Context, digest [32]byte, before int64, now time.Time) ([]AuditEvent, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return nil, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, digest, false, now.Unix())
	if e != nil {
		return nil, e
	}
	_, p, e := effectiveRole(ctx, tx, a.ID, a.Role)
	if e != nil {
		return nil, e
	}
	if !p.Audit {
		return nil, ErrForbidden
	}
	rows, e := tx.QueryContext(ctx, `SELECT e.id,a.login_name,b.login_name,e.event_code,e.outcome,e.created_at FROM audit_events e LEFT JOIN users a ON a.id=e.actor_user_id LEFT JOIN users b ON b.id=e.target_user_id WHERE (?=0 OR e.id<?) ORDER BY e.id DESC LIMIT 101`, before, before)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := make([]AuditEvent, 0, 101)
	for rows.Next() {
		var a AuditEvent
		if e = rows.Scan(&a.ID, &a.Actor, &a.Target, &a.Code, &a.Outcome, &a.CreatedAt); e != nil {
			return nil, e
		}
		out = append(out, a)
	}
	if e = rows.Err(); e != nil {
		return nil, e
	}
	return out, tx.Commit()
}
