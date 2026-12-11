package storage

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"time"
)

type HostingLayout struct {
	UserID        int64
	PrimaryDomain string
	Roots         map[string]string
}

func (s *Store) SaveHostingLayout(ctx context.Context, digest [32]byte, layout HostingLayout, now time.Time) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	admin, _, err := actor(ctx, tx, digest, true, now.Unix())
	if err != nil {
		return err
	}
	var managed bool
	if err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM hosting_managed_domains WHERE user_id=?)`, layout.UserID).Scan(&managed); err != nil {
		return err
	}
	if managed {
		return ErrAccountConflict
	}
	if layout.Roots[layout.PrimaryDomain] == "" || len(layout.Roots) > 100 {
		return ErrHostingInput
	}
	var domainCount int
	err = tx.QueryRowContext(ctx, `SELECT (SELECT count(*) FROM hosting_site_owners WHERE user_id=h.user_id)
        FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE h.user_id=? AND u.enabled=1`, layout.UserID).Scan(&domainCount)
	if errors.Is(err, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if err != nil {
		return err
	}
	if domainCount != len(layout.Roots) {
		return ErrAccountConflict
	}
	for domain := range layout.Roots {
		var owned int
		err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM hosting_site_owners WHERE user_id=? AND domain=?)`, layout.UserID, domain).Scan(&owned)
		if err != nil {
			return err
		}
		if owned == 0 {
			return ErrAccountConflict
		}
	}
	roots, err := json.Marshal(layout.Roots)
	if err != nil {
		return err
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO hosting_layouts(user_id,primary_domain,relative_roots,updated_at)
        VALUES (?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET primary_domain=excluded.primary_domain,
        relative_roots=excluded.relative_roots,updated_at=excluded.updated_at`, layout.UserID, layout.PrimaryDomain, string(roots), now.Unix())
	if err != nil {
		return err
	}
	if err = audit(ctx, tx, admin.ID, layout.UserID, "hosting.layout.save", now.Unix()); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) LoadHostingLayout(ctx context.Context, digest [32]byte, userID int64, now time.Time) (HostingLayout, error) {
	layout := HostingLayout{UserID: userID}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return layout, err
	}
	defer tx.Rollback()
	if _, _, err = actor(ctx, tx, digest, true, now.Unix()); err != nil {
		return layout, err
	}
	var roots string
	err = tx.QueryRowContext(ctx, `SELECT l.primary_domain,l.relative_roots FROM hosting_layouts l
        JOIN users u ON u.id=l.user_id WHERE l.user_id=? AND u.enabled=1`, userID).Scan(&layout.PrimaryDomain, &roots)
	if errors.Is(err, sql.ErrNoRows) {
		return layout, ErrAccountNotFound
	}
	if err != nil {
		return layout, err
	}
	return layout, json.Unmarshal([]byte(roots), &layout.Roots)
}
