//go:build linux

// Package storage owns persistent panel state. It is not connected to the
// Phase 0 HTTP server; the SQLite driver is registered by the eventual API.
package storage

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

const databaseName = "panel.sqlite3"

// Store owns a single-connection database pool. Call Close at shutdown.
// This package expects a trusted, service-owned, non-shared state directory.
type Store struct{ db *sql.DB }

// Open initializes or migrates a private SQLite database. The pure-Go
// modernc.org/sqlite driver must be registered by the caller. No DSN or
// filename is accepted from a request, and the directory must already exist.
func Open(ctx context.Context, stateDir string) (*Store, error) {
	return openPrivate(ctx, stateDir, false)
}

// OpenCurrent is for local recovery only. Refuse missing databases or old,
// unknown or modified migration ledgers instead of creating or migrating state.
func OpenCurrent(ctx context.Context, stateDir string) (*Store, error) {
	return openPrivate(ctx, stateDir, true)
}

func openPrivate(ctx context.Context, stateDir string, currentOnly bool) (*Store, error) {
	path, err := privatePath(stateDir)
	if err != nil {
		return nil, err
	}
	if !hasDriver() {
		return nil, errors.New("SQLite driver not registered")
	}
	if currentOnly {
		if err := checkStateFiles(path); err != nil {
			return nil, err
		}
		info, err := os.Lstat(path)
		if err != nil || !privateRegularFile(info) {
			return nil, errors.New("existing private database required for recovery")
		}
	} else if err := prepareFile(path); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", sqliteDSN(path))
	if err != nil {
		return nil, fmt.Errorf("open SQLite: %w", err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	if currentOnly {
		err = checkConnection(ctx, db)
		if err == nil {
			err = verifyCurrentLedger(ctx, db, embeddedMigrations())
		}
	} else {
		err = initialize(ctx, db, embeddedMigrations())
	}
	if err != nil {
		_ = db.Close()
		return nil, err
	}
	return &Store{db: db}, nil
}

func (s *Store) Close() error { return s.db.Close() }

// SchemaVersion is the highest installed migration version.
func (s *Store) SchemaVersion(ctx context.Context) (int, error) {
	var n int
	err := s.db.QueryRowContext(ctx, `SELECT COALESCE(MAX(version), 0) FROM schema_migrations`).Scan(&n)
	return n, err
}

func hasDriver() bool {
	for _, name := range sql.Drivers() {
		if name == "sqlite" {
			return true
		}
	}
	return false
}

func privatePath(dir string) (string, error) {
	if !filepath.IsAbs(dir) || filepath.Clean(dir) != dir {
		return "", errors.New("state directory must be a clean absolute path")
	}
	resolved, err := filepath.EvalSymlinks(dir)
	if err != nil {
		return "", fmt.Errorf("resolve state directory: %w", err)
	}
	if resolved != dir {
		return "", errors.New("symlinked state directory is not supported")
	}
	info, err := os.Lstat(dir)
	if err != nil {
		return "", err
	}
	if !info.IsDir() || info.Mode().Perm() != 0700 || !ownedByService(info) {
		return "", errors.New("state directory must be owned by the current service identity with mode 0700")
	}
	return filepath.Join(dir, databaseName), nil
}

// Existing files are never chmod'ed or silently replaced. The directory is
// assumed to have been provisioned and owned by the API identity, not tenants.
func checkStateFiles(path string) error {
	for _, suffix := range []string{"", "-journal", "-wal", "-shm"} {
		info, err := os.Lstat(path + suffix)
		if errors.Is(err, os.ErrNotExist) {
			continue
		}
		if err != nil {
			return err
		}
		if !privateRegularFile(info) {
			return fmt.Errorf("unsafe SQLite file %s", filepath.Base(path+suffix))
		}
		// Rollback journal is permitted for recovery; WAL belongs to an
		// unsupported storage policy and must not be silently checkpointed.
		if suffix == "-wal" || suffix == "-shm" {
			return errors.New("unexpected WAL sidecar; manual recovery required")
		}
	}
	return nil
}

func prepareFile(path string) error {
	if err := checkStateFiles(path); err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if errors.Is(err, os.ErrExist) {
		info, statErr := os.Lstat(path)
		if statErr != nil {
			return statErr
		}
		if !privateRegularFile(info) {
			return errors.New("unsafe SQLite database file")
		}
		return nil
	}
	if err != nil {
		return err
	}
	return f.Close()
}

func ownedByService(info os.FileInfo) bool {
	st, ok := info.Sys().(*syscall.Stat_t)
	return ok && st.Uid == uint32(os.Geteuid())
}

func privateRegularFile(info os.FileInfo) bool {
	st, ok := info.Sys().(*syscall.Stat_t)
	return ok && st.Nlink == 1 && ownedByService(info) && info.Mode().IsRegular() && info.Mode().Perm() == 0600
}

func sqliteDSN(path string) string {
	// Use a URI, not string concatenation: paths containing '?' or '#' must
	// never become driver options. All options are compile-time constants.
	u := url.URL{Scheme: "file", Path: filepath.ToSlash(path)}
	q := url.Values{"mode": {"rw"}, "_txlock": {"immediate"}, "_defensive": {"1"}, "_dqs": {"0"}}
	for _, p := range []string{"busy_timeout(5000)", "foreign_keys(1)", "trusted_schema(0)", "synchronous(FULL)"} {
		q.Add("_pragma", p)
	}
	u.RawQuery = q.Encode()
	return u.String()
}

func initialize(ctx context.Context, db *sql.DB, migrations []migration) error {
	if err := checkConnection(ctx, db); err != nil {
		return err
	}
	return migrate(ctx, db, migrations)
}

func checkConnection(ctx context.Context, db *sql.DB) error {
	var fk int
	if err := db.QueryRowContext(ctx, `PRAGMA foreign_keys`).Scan(&fk); err != nil {
		return fmt.Errorf("check foreign keys: %w", err)
	}
	if fk != 1 {
		return errors.New("SQLite foreign keys are disabled")
	}
	var journal string
	if err := db.QueryRowContext(ctx, `PRAGMA journal_mode`).Scan(&journal); err != nil {
		return fmt.Errorf("check journal mode: %w", err)
	}
	if !strings.EqualFold(journal, "delete") {
		return fmt.Errorf("unsupported SQLite journal mode: %s", journal)
	}
	return nil
}

// Verify the exact embedded migration ledger without changing any schema.
func verifyCurrentLedger(ctx context.Context, db *sql.DB, migrations []migration) error {
	rows, err := db.QueryContext(ctx, `SELECT version,checksum FROM schema_migrations ORDER BY version`)
	if err != nil {
		return fmt.Errorf("recovery requires the current schema ledger: %w", err)
	}
	defer rows.Close()
	count := 0
	for rows.Next() {
		var version int
		var digest string
		if err := rows.Scan(&version, &digest); err != nil {
			return err
		}
		if count >= len(migrations) || version != migrations[count].version || digest != checksum(migrations[count].source) {
			return errors.New("schema ledger mismatch; recovery refused")
		}
		count++
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if count != len(migrations) {
		return errors.New("incomplete schema; recovery refused")
	}
	return nil
}
