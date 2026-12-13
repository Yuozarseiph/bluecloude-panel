package storage

import (
	"context"
	"crypto/sha256"
	"database/sql"
	_ "embed"
	"fmt"
	"strings"
	"time"
)

//go:embed migrations/0001_identity.sql
var identitySQL string

//go:embed migrations/0002_roles.sql
var rolesSQL string

//go:embed migrations/0003_hosting.sql
var hostingSQL string

//go:embed migrations/0004_hosting_layouts.sql
var hostingLayoutsSQL string

//go:embed migrations/0005_resource_limits.sql
var resourceLimitsSQL string

//go:embed migrations/0006_disk_quotas.sql
var diskQuotasSQL string

//go:embed migrations/0007_databases.sql
var databasesSQL string

//go:embed migrations/0008_database_states.sql
var databaseStatesSQL string

//go:embed migrations/0009_managed_domains.sql
var managedDomainsSQL string

//go:embed migrations/0010_account_lifecycle.sql
var accountLifecycleSQL string

//go:embed migrations/0011_php_settings.sql
var phpSettingsSQL string

//go:embed migrations/0012_io_and_lifecycle.sql
var ioAndLifecycleSQL string

//go:embed migrations/0013_termination_intent.sql
var terminationIntentSQL string

type migration struct {
	version int
	source  string
}

func embeddedMigrations() []migration {
	return []migration{{1, identitySQL}, {2, rolesSQL}, {3, hostingSQL}, {4, hostingLayoutsSQL}, {5, resourceLimitsSQL}, {6, diskQuotasSQL}, {7, databasesSQL}, {8, databaseStatesSQL}, {9, managedDomainsSQL}, {10, accountLifecycleSQL}, {11, phpSettingsSQL}, {12, ioAndLifecycleSQL}, {13, terminationIntentSQL}}
}

// Canonical LF prevents Git checkout line endings from changing a checksum.
func canonical(source string) string { return strings.ReplaceAll(source, "\r\n", "\n") }
func checksum(source string) string {
	return fmt.Sprintf("%x", sha256.Sum256([]byte(canonical(source))))
}

const ledgerSQL = `CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY CHECK (version > 0),
    checksum TEXT NOT NULL CHECK (length(checksum) = 64),
    applied_at INTEGER NOT NULL CHECK (applied_at > 0)
) STRICT`

// The driver's immediate transaction serializes independent process opens.
// DDL and its ledger entry commit together; all pending migrations are atomic.
func migrate(ctx context.Context, db *sql.DB, migrations []migration) error {
	if len(migrations) == 0 {
		return fmt.Errorf("no migrations registered")
	}
	for i, m := range migrations {
		if m.version != i+1 || strings.TrimSpace(m.source) == "" {
			return fmt.Errorf("invalid migration sequence at %d", i+1)
		}
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("begin migration: %w", err)
	}
	defer tx.Rollback()
	var exists int
	if err := tx.QueryRowContext(ctx, `SELECT count(*) FROM sqlite_schema WHERE name = 'schema_migrations' AND type = 'table'`).Scan(&exists); err != nil {
		return err
	}
	if exists == 0 {
		var objects int
		if err := tx.QueryRowContext(ctx, `SELECT count(*) FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'`).Scan(&objects); err != nil {
			return err
		}
		if objects != 0 {
			return fmt.Errorf("refusing unversioned non-empty database")
		}
		if _, err := tx.ExecContext(ctx, ledgerSQL); err != nil {
			return fmt.Errorf("create migration ledger: %w", err)
		}
	}
	rows, err := tx.QueryContext(ctx, `SELECT version, checksum FROM schema_migrations ORDER BY version`)
	if err != nil {
		return err
	}
	applied := 0
	for rows.Next() {
		var v int
		var digest string
		if err := rows.Scan(&v, &digest); err != nil {
			rows.Close()
			return err
		}
		if v != applied+1 || v > len(migrations) || v < 1 {
			rows.Close()
			return fmt.Errorf("unknown or non-contiguous schema version: %d", v)
		}
		if digest != checksum(migrations[v-1].source) {
			rows.Close()
			return fmt.Errorf("migration %d checksum mismatch", v)
		}
		applied++
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	if err := rows.Close(); err != nil {
		return err
	}
	if applied == 0 {
		var objects int
		if err := tx.QueryRowContext(ctx, `SELECT count(*) FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' AND name <> 'schema_migrations'`).Scan(&objects); err != nil {
			return err
		}
		if objects != 0 {
			return fmt.Errorf("refusing unversioned database objects")
		}
	}
	for _, m := range migrations[applied:] {
		// Migration SQL is trusted, embedded, reviewed source; no input is
		// interpolated. The selected SQLite driver executes the full batch.
		if _, err := tx.ExecContext(ctx, canonical(m.source)); err != nil {
			return fmt.Errorf("apply migration %d: %w", m.version, err)
		}
		if _, err := tx.ExecContext(ctx, `INSERT INTO schema_migrations(version, checksum, applied_at) VALUES (?, ?, ?)`, m.version, checksum(m.source), time.Now().UTC().Unix()); err != nil {
			return fmt.Errorf("record migration %d: %w", m.version, err)
		}
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migrations: %w", err)
	}
	return nil
}
