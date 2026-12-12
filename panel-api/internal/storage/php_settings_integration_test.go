//go:build linux && sqlite_integration

package storage

import (
	"errors"
	"testing"
)

func TestPHPSettingsDefaultsAndCaps(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	c, adminID, csrf, now := fixtureSession(t, s)
	if err := s.IssueSession(ctx, c, adminID, csrf, now); err != nil {
		t.Fatal(err)
	}
	acctID, err := s.CreateAccount(ctx, adminID, "php-tenant", "user", "hash", now)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.db.ExecContext(ctx, `INSERT INTO hosting_accounts(user_id, max_sites, cpu_quota_percent, memory_max_mb, tasks_max, disk_quota_mb, inode_quota, max_databases, updated_at) VALUES (?, 3, 100, 256, 16, 1024, 25000, 1, 1)`, acctID); err != nil {
		t.Fatal(err)
	}

	got, err := s.GetPHPSettings(ctx, acctID)
	if err != nil {
		t.Fatal(err)
	}
	if got.CapMemoryLimitMB != 256 || got.CapPMMaxChildren != 8 || got.MemoryLimitMB != 128 || got.PMMaxChildren != 4 || got.UpdatedAt != 0 {
		t.Fatalf("unexpected defaults: %+v", got)
	}

	// Reject memory_limit_mb > capMemory (256)
	if _, err := s.SetPHPSettings(ctx, 1, acctID, PHPSettingsInput{
		MemoryLimitMB: 512, UploadMaxFilesizeMB: 32, PostMaxSizeMB: 32, MaxExecutionTime: 30, PMMaxChildren: 4,
	}); !errors.Is(err, ErrHostingInput) {
		t.Fatalf("expected ErrHostingInput for memory cap, got %v", err)
	}

	// Reject pm_max_children > tasks_max/2 (8)
	if _, err := s.SetPHPSettings(ctx, 1, acctID, PHPSettingsInput{
		MemoryLimitMB: 128, UploadMaxFilesizeMB: 32, PostMaxSizeMB: 32, MaxExecutionTime: 30, PMMaxChildren: 12,
	}); !errors.Is(err, ErrHostingInput) {
		t.Fatalf("expected ErrHostingInput for children cap, got %v", err)
	}

	// Reject post_max_size_mb < upload_max_filesize_mb
	if _, err := s.SetPHPSettings(ctx, 1, acctID, PHPSettingsInput{
		MemoryLimitMB: 128, UploadMaxFilesizeMB: 64, PostMaxSizeMB: 32, MaxExecutionTime: 30, PMMaxChildren: 4,
	}); !errors.Is(err, ErrHostingInput) {
		t.Fatalf("expected ErrHostingInput for post < upload, got %v", err)
	}

	// Valid update
	saved, err := s.SetPHPSettings(ctx, 1, acctID, PHPSettingsInput{
		MemoryLimitMB: 192, UploadMaxFilesizeMB: 48, PostMaxSizeMB: 64, MaxExecutionTime: 60, PMMaxChildren: 6, DisplayErrors: true,
	});
	if err != nil {
		t.Fatal(err)
	}
	if saved.MemoryLimitMB != 192 || saved.MaxExecutionTime != 60 || !saved.DisplayErrors || saved.UpdatedAt == 0 {
		t.Fatalf("unexpected saved settings: %+v", saved)
	}

	// Disabled account rejected
	if _, err := s.db.ExecContext(ctx, `UPDATE users SET enabled = 0 WHERE id = ?`, acctID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.SetPHPSettings(ctx, 1, acctID, PHPSettingsInput{
		MemoryLimitMB: 128, UploadMaxFilesizeMB: 32, PostMaxSizeMB: 32, MaxExecutionTime: 30, PMMaxChildren: 4,
	}); !errors.Is(err, ErrHostingInput) {
		t.Fatalf("expected ErrHostingInput for disabled account, got %v", err)
	}
}
