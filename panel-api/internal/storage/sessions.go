//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

const (
	SessionIdle       = 30 * time.Minute
	SessionAbsolute   = 12 * time.Hour
	MaxActiveSessions = 16
)

var (
	ErrSessionInvalid = errors.New("session invalid or expired")
	ErrSessionLimit   = errors.New("active session limit reached")
)

// Credential is internal server data, never an HTTP response or log value.
type Credential struct {
	ID           int64
	PasswordHash string
}

// Session contains current authorization state and the synchronizer secret.
// HTTP handlers must explicitly select safe fields rather than serialize it.
type Session struct {
	UserID                           int64
	Login, Role                      string
	Permissions                      Permissions
	CSRF                             [32]byte
	IdleExpiresAt, AbsoluteExpiresAt int64
}

// EnabledCredential does not return disabled accounts.
func (s *Store) EnabledCredential(ctx context.Context, login string) (Credential, error) {
	var c Credential
	err := s.db.QueryRowContext(ctx, `SELECT id,password_hash FROM users WHERE login_name=? AND enabled=1`, login).Scan(&c.ID, &c.PasswordHash)
	return c, err
}

// AuditLoginFailure records admitted failed attempts without login names,
// credentials, tokens, or whether an account exists. Rate-limited requests
// do not create a database row for each rejected attempt.
func (s *Store) AuditLoginFailure(ctx context.Context, now time.Time) error {
	_, err := s.db.ExecContext(ctx, `INSERT INTO audit_events(event_code,outcome,created_at) VALUES ('auth.login','failure',?)`, now.Unix())
	return err
}

// IssueSession must be called only after password verification. Rechecking the
// exact credential in the write transaction prevents stale login after reset.
// Raw bearer tokens are never accepted here. All time inputs are server-side.
func (s *Store) IssueSession(ctx context.Context, c Credential, digest, csrf [32]byte, now time.Time) error {
	t := now.Unix()
	if t <= 0 || c.ID <= 0 || c.PasswordHash == "" {
		return ErrSessionInvalid
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var ok int
	err = tx.QueryRowContext(ctx, `SELECT 1 FROM users WHERE id=? AND enabled=1 AND password_hash=?`, c.ID, c.PasswordHash).Scan(&ok)
	if errors.Is(err, sql.ErrNoRows) {
		return ErrSessionInvalid
	}
	if err != nil {
		return err
	}
	// Only this user's expired or revoked records are removed; global maintenance
	// and audit retention are separate operational tasks.
	if _, err = tx.ExecContext(ctx, `DELETE FROM sessions WHERE user_id=? AND (revoked_at IS NOT NULL OR idle_expires_at<=? OR absolute_expires_at<=?)`, c.ID, t, t); err != nil {
		return err
	}
	var count int
	if err = tx.QueryRowContext(ctx, `SELECT count(*) FROM sessions WHERE user_id=?`, c.ID).Scan(&count); err != nil {
		return err
	}
	if count >= MaxActiveSessions {
		return ErrSessionLimit
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO sessions(token_digest,user_id,csrf_secret,created_at,last_seen_at,idle_expires_at,absolute_expires_at) VALUES (?,?,?,?,?,?,?)`, digest[:], c.ID, csrf[:], t, t, t+int64(SessionIdle/time.Second), t+int64(SessionAbsolute/time.Second)); err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES (?,?,'auth.login','success',?)`, c.ID, c.ID, t); err != nil {
		return err
	}
	return tx.Commit()
}

// ResolveSession reads current role/enabled state and slides idle expiry without
// extending the absolute deadline. Clock regression fails closed for this token.
func (s *Store) ResolveSession(ctx context.Context, digest [32]byte, now time.Time) (Session, error) {
	var v Session
	var secret []byte
	var seen int64
	t := now.Unix()
	if t <= 0 {
		return v, ErrSessionInvalid
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return v, err
	}
	defer tx.Rollback()
	err = tx.QueryRowContext(ctx, `SELECT u.id,u.login_name,u.role,s.csrf_secret,s.last_seen_at,s.idle_expires_at,s.absolute_expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_digest=? AND s.revoked_at IS NULL AND u.enabled=1 AND s.last_seen_at<=? AND s.idle_expires_at>? AND s.absolute_expires_at>?`, digest[:], t, t, t).Scan(&v.UserID, &v.Login, &v.Role, &secret, &seen, &v.IdleExpiresAt, &v.AbsoluteExpiresAt)
	if errors.Is(err, sql.ErrNoRows) {
		return Session{}, ErrSessionInvalid
	}
	if err != nil {
		return Session{}, err
	}
	if len(secret) != len(v.CSRF) {
		return Session{}, ErrSessionInvalid
	}
	copy(v.CSRF[:], secret)
	// Throttle writes: touch at most once per minute, so polling does not write
	// SQLite on every request. Effective idle timeout may be up to 59s shorter.
	if t-seen >= 60 {
		expiry := t + int64(SessionIdle/time.Second)
		if expiry > v.AbsoluteExpiresAt {
			expiry = v.AbsoluteExpiresAt
		}
		if _, err = tx.ExecContext(ctx, `UPDATE sessions SET last_seen_at=?,idle_expires_at=? WHERE token_digest=?`, t, expiry, digest[:]); err != nil {
			return Session{}, err
		}
		v.IdleExpiresAt = expiry
	}
	v.Role, v.Permissions, err = effectiveRole(ctx, tx, v.UserID, v.Role)
	if err != nil {
		return Session{}, err
	}
	if err = tx.Commit(); err != nil {
		return Session{}, err
	}
	return v, nil
}

// RevokeSession is idempotent for unknown/already-revoked tokens. The future
// HTTP layer must verify authentication and CSRF before calling it.
func (s *Store) RevokeSession(ctx context.Context, digest [32]byte, now time.Time) error {
	t := now.Unix()
	if t <= 0 {
		return ErrSessionInvalid
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var id, created, seen int64
	err = tx.QueryRowContext(ctx, `SELECT user_id,created_at,last_seen_at FROM sessions WHERE token_digest=? AND revoked_at IS NULL`, digest[:]).Scan(&id, &created, &seen)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	// Even during clock regression, revoke rather than leave a token usable.
	if t < created {
		t = created
	}
	if t < seen {
		t = seen
	}
	if _, err = tx.ExecContext(ctx, `UPDATE sessions SET revoked_at=? WHERE token_digest=?`, t, digest[:]); err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES (?,?,'auth.logout','success',?)`, id, id, t); err != nil {
		return err
	}
	return tx.Commit()
}
