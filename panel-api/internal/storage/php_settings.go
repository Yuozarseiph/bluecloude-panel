//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

type PHPSettings struct {
	AccountID           int64 `json:"account_id"`
	MemoryLimitMB       int   `json:"memory_limit_mb"`
	UploadMaxFilesizeMB int   `json:"upload_max_filesize_mb"`
	PostMaxSizeMB       int   `json:"post_max_size_mb"`
	MaxExecutionTime    int   `json:"max_execution_time"`
	PMMaxChildren       int   `json:"pm_max_children"`
	DisplayErrors       bool  `json:"display_errors"`
	CapMemoryLimitMB    int   `json:"cap_memory_limit_mb"`
	CapPMMaxChildren    int   `json:"cap_pm_max_children"`
	UpdatedAt           int64 `json:"updated_at"`
}

type PHPSettingsInput struct {
	MemoryLimitMB       int  `json:"memory_limit_mb"`
	UploadMaxFilesizeMB int  `json:"upload_max_filesize_mb"`
	PostMaxSizeMB       int  `json:"post_max_size_mb"`
	MaxExecutionTime    int  `json:"max_execution_time"`
	PMMaxChildren       int  `json:"pm_max_children"`
	DisplayErrors       bool `json:"display_errors"`
}

func clampInt(v, lo, hi int) int {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

func phpCaps(memoryMaxMB, tasksMax int) (int, int) {
	return clampInt(memoryMaxMB, 32, 4096), clampInt(tasksMax/2, 1, 64)
}

func (s *Store) GetPHPSettings(ctx context.Context, accountID int64) (PHPSettings, error) {
	if accountID <= 0 {
		return PHPSettings{}, ErrHostingInput
	}
	var memMax, tasksMax int
	var memLimit, uploadMax, postMax, execTime, maxChildren, dispErr sql.NullInt64
	var updatedAt sql.NullInt64
	err := s.db.QueryRowContext(ctx, `
		SELECT h.memory_max_mb, h.tasks_max,
		       p.memory_limit_mb, p.upload_max_filesize_mb, p.post_max_size_mb,
		       p.max_execution_time, p.pm_max_children, p.display_errors, p.updated_at
		FROM hosting_accounts h
		JOIN users u ON u.id = h.user_id
		LEFT JOIN hosting_account_php_settings p ON p.user_id = h.user_id
		WHERE h.user_id = ?`, accountID).Scan(
		&memMax, &tasksMax,
		&memLimit, &uploadMax, &postMax, &execTime, &maxChildren, &dispErr, &updatedAt,
	)
	if errors.Is(err, sql.ErrNoRows) {
		return PHPSettings{}, ErrHostingInput
	}
	if err != nil {
		return PHPSettings{}, err
	}
	capMem, capChildren := phpCaps(memMax, tasksMax)
	out := PHPSettings{
		AccountID:           accountID,
		MemoryLimitMB:       clampInt(128, 32, capMem),
		UploadMaxFilesizeMB: 32,
		PostMaxSizeMB:       32,
		MaxExecutionTime:    30,
		PMMaxChildren:       clampInt(4, 1, capChildren),
		DisplayErrors:       false,
		CapMemoryLimitMB:    capMem,
		CapPMMaxChildren:    capChildren,
		UpdatedAt:           0,
	}
	if updatedAt.Valid {
		out.MemoryLimitMB = clampInt(int(memLimit.Int64), 32, capMem)
		out.UploadMaxFilesizeMB = clampInt(int(uploadMax.Int64), 1, 256)
		out.PostMaxSizeMB = clampInt(int(postMax.Int64), out.UploadMaxFilesizeMB, 256)
		out.MaxExecutionTime = clampInt(int(execTime.Int64), 5, 300)
		out.PMMaxChildren = clampInt(int(maxChildren.Int64), 1, capChildren)
		out.DisplayErrors = dispErr.Int64 != 0
		out.UpdatedAt = updatedAt.Int64
	}
	return out, nil
}

func (s *Store) SetPHPSettings(ctx context.Context, actorID, accountID int64, in PHPSettingsInput) (PHPSettings, error) {
	if actorID <= 0 || accountID <= 0 {
		return PHPSettings{}, ErrHostingInput
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return PHPSettings{}, err
	}
	defer tx.Rollback()

	var enabled int
	var memMax, tasksMax int
	err = tx.QueryRowContext(ctx, `
		SELECT u.enabled, h.memory_max_mb, h.tasks_max
		FROM hosting_accounts h
		JOIN users u ON u.id = h.user_id
		WHERE h.user_id = ?`, accountID).Scan(&enabled, &memMax, &tasksMax)
	if errors.Is(err, sql.ErrNoRows) {
		return PHPSettings{}, ErrHostingInput
	}
	if err != nil {
		return PHPSettings{}, err
	}
	if enabled == 0 {
		return PHPSettings{}, ErrHostingInput
	}
	var lifecycleBlocked int
	if err := tx.QueryRowContext(ctx, `SELECT count(*) FROM hosting_account_lifecycle WHERE user_id = ? AND phase <> 'active'`, accountID).Scan(&lifecycleBlocked); err != nil {
		return PHPSettings{}, err
	}
	if lifecycleBlocked != 0 {
		return PHPSettings{}, ErrHostingInput
	}

	capMem, capChildren := phpCaps(memMax, tasksMax)
	if in.MemoryLimitMB < 32 || in.MemoryLimitMB > capMem ||
		in.UploadMaxFilesizeMB < 1 || in.UploadMaxFilesizeMB > 256 ||
		in.PostMaxSizeMB < in.UploadMaxFilesizeMB || in.PostMaxSizeMB > 256 ||
		in.MaxExecutionTime < 5 || in.MaxExecutionTime > 300 ||
		in.PMMaxChildren < 1 || in.PMMaxChildren > capChildren {
		return PHPSettings{}, ErrHostingInput
	}

	dispInt := 0
	if in.DisplayErrors {
		dispInt = 1
	}
	now := time.Now().UTC().Unix()
	if _, err := tx.ExecContext(ctx, `
		INSERT INTO hosting_account_php_settings (
			user_id, memory_limit_mb, upload_max_filesize_mb, post_max_size_mb,
			max_execution_time, pm_max_children, display_errors, updated_at
		) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
		ON CONFLICT(user_id) DO UPDATE SET
			memory_limit_mb = excluded.memory_limit_mb,
			upload_max_filesize_mb = excluded.upload_max_filesize_mb,
			post_max_size_mb = excluded.post_max_size_mb,
			max_execution_time = excluded.max_execution_time,
			pm_max_children = excluded.pm_max_children,
			display_errors = excluded.display_errors,
			updated_at = excluded.updated_at`,
		accountID, in.MemoryLimitMB, in.UploadMaxFilesizeMB, in.PostMaxSizeMB,
		in.MaxExecutionTime, in.PMMaxChildren, dispInt, now,
	); err != nil {
		return PHPSettings{}, err
	}
	if _, err := tx.ExecContext(ctx, `INSERT INTO audit_events(actor_user_id, target_user_id, event_code, outcome, created_at) VALUES (?, ?, 'hosting.php.settings.updated', 'success', ?)`, actorID, accountID, now); err != nil {
		return PHPSettings{}, err
	}
	if err := tx.Commit(); err != nil {
		return PHPSettings{}, err
	}
	return PHPSettings{
		AccountID:           accountID,
		MemoryLimitMB:       in.MemoryLimitMB,
		UploadMaxFilesizeMB: in.UploadMaxFilesizeMB,
		PostMaxSizeMB:       in.PostMaxSizeMB,
		MaxExecutionTime:    in.MaxExecutionTime,
		PMMaxChildren:       in.PMMaxChildren,
		DisplayErrors:       in.DisplayErrors,
		CapMemoryLimitMB:    capMem,
		CapPMMaxChildren:    capChildren,
		UpdatedAt:           now,
	}, nil
}
