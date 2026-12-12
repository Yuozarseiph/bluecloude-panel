//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

// RecoverAdministrator is only used by the local, interactive state-owner CLI.
// Never expose it through HTTP. It neither creates nor enables administrators.
func (s *Store) RecoverAdministrator(ctx context.Context, login, hash string, now time.Time) (int64, error) {
	if len(login) < 3 || len(login) > 64 || len(hash) == 0 || len(hash) > 1024 || now.Unix() <= 0 {
		return 0, errors.New("invalid recovery input")
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback()
	var id int64
	err = tx.QueryRowContext(ctx, `SELECT id FROM users WHERE login_name=? AND role='admin' AND enabled=1`, login).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		return 0, ErrAccountNotFound
	}
	if err != nil {
		return 0, err
	}
	t := now.Unix()
	result, err := tx.ExecContext(ctx, `UPDATE users SET password_hash=?,updated_at=MAX(updated_at,?) WHERE id=? AND role='admin' AND enabled=1`, hash, t, id)
	if err != nil {
		return 0, err
	}
	n, err := result.RowsAffected()
	if err != nil || n != 1 {
		return 0, ErrAccountConflict
	}
	if err = revokeAll(ctx, tx, id, t); err != nil {
		return 0, err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES (NULL,?,'auth.local_admin_recovery','success',?)`, id, t); err != nil {
		return 0, err
	}
	if err = tx.Commit(); err != nil {
		return 0, err
	}
	return id, nil
}
