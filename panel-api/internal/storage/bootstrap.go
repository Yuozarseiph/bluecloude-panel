//go:build linux

package storage

import (
	"context"
	"errors"
	"fmt"
	"time"
)

var ErrBootstrapClosed = errors.New("initial administrator bootstrap is closed: a user already exists")

// CreateInitialAdmin takes a trusted, already validated password hash from the
// auth package. Never expose this primitive as an HTTP or general user-create
// operation. The original identity schema remains unchanged.
func (s *Store) CreateInitialAdmin(ctx context.Context, login, passwordHash string) (int64, error) {
	if len(login) < 3 || len(login) > 64 || len(passwordHash) == 0 || len(passwordHash) > 1024 {
		return 0, errors.New("invalid initial administrator record")
	}
	now := time.Now().UTC().Unix()
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return 0, fmt.Errorf("begin administrator bootstrap: %w", err)
	}
	defer tx.Rollback()
	result, err := tx.ExecContext(ctx, `INSERT INTO users(login_name,password_hash,role,enabled,created_at,updated_at)
 SELECT ?,?,'admin',1,?,? WHERE NOT EXISTS (SELECT 1 FROM users)`, login, passwordHash, now, now)
	if err != nil {
		return 0, errors.New("create initial administrator failed")
	}
	n, err := result.RowsAffected()
	if err != nil {
		return 0, errors.New("cannot confirm administrator creation")
	}
	if n == 0 {
		return 0, ErrBootstrapClosed
	}
	if n != 1 {
		return 0, errors.New("unexpected administrator row count")
	}
	id, err := result.LastInsertId()
	if err != nil || id <= 0 {
		return 0, errors.New("cannot confirm administrator identity")
	}
	// Local bootstrap has no authenticated actor yet; the target is the new user.
	if _, err := tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES (NULL,?,'auth.bootstrap','success',?)`, id, now); err != nil {
		return 0, errors.New("record administrator bootstrap audit failed")
	}
	if err := tx.Commit(); err != nil {
		return 0, errors.New("commit administrator bootstrap failed")
	}
	return id, nil
}

// BootstrapState distinguishes a new database from an already configured one.
// A database with users but without an enabled administrator requires explicit
// recovery; it must never be treated as a fresh installation.
func (s *Store) BootstrapState(ctx context.Context) (users, admins int, err error) {
	err = s.db.QueryRowContext(ctx, `SELECT COUNT(*), COALESCE(SUM(CASE WHEN role='admin' AND enabled=1 THEN 1 ELSE 0 END),0) FROM users`).Scan(&users, &admins)
	return
}
