//go:build linux && sqlite_integration

package storage

import (
	"context"
	"database/sql"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

func testContext(t *testing.T) context.Context {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	t.Cleanup(cancel)
	return ctx
}

func testOpen(t *testing.T, dir string) *Store {
	t.Helper()
	s, err := Open(testContext(t), dir)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = s.Close() })
	return s
}

// testOpenHistorical builds a genuine historical database in a fresh test-only
// directory. Never simulate an old schema by removing a subset of current tables
// or deleting migration ledger rows: future migrations may add more objects.
func testOpenHistorical(t *testing.T, dir string, version int) *Store {
	t.Helper()
	migrations := embeddedMigrations()
	if version < 1 || version >= len(migrations) {
		t.Fatalf("invalid historical fixture version: %d", version)
	}
	path, err := privatePath(dir)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := os.Lstat(path); !os.IsNotExist(err) {
		t.Fatalf("historical fixture requires a fresh database: %v", err)
	}
	if err := prepareFile(path); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", sqliteDSN(path))
	if err != nil {
		t.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	s := &Store{db: db}
	t.Cleanup(func() { _ = s.Close() })
	ctx := testContext(t)
	if err := initialize(ctx, db, migrations[:version]); err != nil {
		t.Fatal(err)
	}
	if n, err := s.SchemaVersion(ctx); err != nil || n != version {
		t.Fatalf("historical fixture schema: got %d, want %d: %v", n, version, err)
	}
	return s
}

func TestSQLiteFreshRepeatAndPersistence(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	s := testOpen(t, dir)
	if n, err := s.SchemaVersion(ctx); n != len(embeddedMigrations()) || err != nil {
		t.Fatalf("version %d: %v", n, err)
	}
	if _, err := s.db.ExecContext(ctx, `INSERT INTO users(login_name,password_hash,role,created_at,updated_at) VALUES ('admin','test-fixture-not-a-password','admin',1,1)`); err != nil {
		t.Fatal(err)
	}
	var digest string
	var when int64
	if err := s.db.QueryRowContext(ctx, `SELECT checksum, applied_at FROM schema_migrations WHERE version=1`).Scan(&digest, &when); err != nil {
		t.Fatal(err)
	}
	if err := s.Close(); err != nil {
		t.Fatal(err)
	}
	s = testOpen(t, dir)
	var n int
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM users WHERE login_name='admin'`).Scan(&n); err != nil || n != 1 {
		t.Fatalf("data lost: %d %v", n, err)
	}
	var afterDigest string
	var afterTime int64
	if err := s.db.QueryRowContext(ctx, `SELECT checksum, applied_at FROM schema_migrations WHERE version=1`).Scan(&afterDigest, &afterTime); err != nil {
		t.Fatal(err)
	}
	if digest != afterDigest || when != afterTime || digest != checksum(identitySQL) {
		t.Fatal("migration replayed or checksum changed")
	}
	info, err := os.Stat(filepath.Join(dir, databaseName))
	if err != nil {
		t.Fatal(err)
	}
	if !privateRegularFile(info) {
		t.Fatal("database permission or ownership changed")
	}
}

func TestSQLiteConstraints(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	must := func(q string, args ...any) {
		t.Helper()
		if _, err := s.db.ExecContext(ctx, q, args...); err != nil {
			t.Fatal(err)
		}
	}
	deny := func(q string, args ...any) {
		t.Helper()
		if _, err := s.db.ExecContext(ctx, q, args...); err == nil {
			t.Fatalf("invalid write succeeded: %s", q)
		}
	}
	const user = `INSERT INTO users(login_name,password_hash,role,created_at,updated_at) VALUES (?,?,?,1,1)`
	must(user, "admin", "test-fixture", "admin")
	deny(user, "admin", "test-fixture", "admin")
	deny(user, "Admin", "test-fixture", "admin")
	deny(user, "alice", "test-fixture", "root")
	deny(user, "bad name", "test-fixture", "user")
	deny(user, "valid\x00hidden", "test-fixture", "user")
	deny(user, "x", "test-fixture", "user")
	deny(user, "bob", "", "user")
	const sess = `INSERT INTO sessions(token_digest,user_id,csrf_secret,created_at,last_seen_at,idle_expires_at,absolute_expires_at) VALUES (?,?,?,1,2,3,4)`
	must(sess, make([]byte, 32), 1, make([]byte, 32))
	deny(sess, make([]byte, 31), 1, make([]byte, 32))
	other := make([]byte, 32)
	other[0] = 1
	deny(sess, other, 999, make([]byte, 32))
	deny(sess, other, 1, make([]byte, 31))
	must(`INSERT INTO audit_events(actor_user_id,target_user_id,event_code,outcome,created_at) VALUES (1,1,'test.fixture','success',1)`)
	must(`DELETE FROM users WHERE id=1`)
	var n int
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM sessions`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("session not cascaded: %d %v", n, err)
	}
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM audit_events WHERE actor_user_id IS NULL AND target_user_id IS NULL`).Scan(&n); err != nil || n != 1 {
		t.Fatalf("audit not retained: %d %v", n, err)
	}
}

func TestSQLiteUnknownOrChangedLedger(t *testing.T) {
	for _, tc := range []struct{ name, mutation, want string }{
		{"future", `INSERT INTO schema_migrations SELECT max(version)+1, printf('%064d',0), 1 FROM schema_migrations`, "unknown or non-contiguous"},
		{"checksum", `UPDATE schema_migrations SET checksum=printf('%064d',0) WHERE version=1`, "checksum mismatch"},
		{"gap", `DELETE FROM schema_migrations WHERE version=1`, "unknown or non-contiguous"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ctx := testContext(t)
			dir := privateTempDir(t)
			s := testOpen(t, dir)
			if _, err := s.db.ExecContext(ctx, tc.mutation); err != nil {
				t.Fatal(err)
			}
			if err := s.Close(); err != nil {
				t.Fatal(err)
			}
			x, err := Open(ctx, dir)
			if x != nil {
				_ = x.Close()
			}
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("expected %s, got %v", tc.want, err)
			}
		})
	}
}

func TestSQLiteMigrationRollback(t *testing.T) {
	ctx := testContext(t)
	s := testOpen(t, privateTempDir(t))
	bad := append(embeddedMigrations(), migration{len(embeddedMigrations()) + 1, `CREATE TABLE should_rollback(id INTEGER); INSERT INTO missing_table VALUES(1);`})
	if err := migrate(ctx, s.db, bad); err == nil {
		t.Fatal("invalid migration succeeded")
	}
	var n int
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM sqlite_schema WHERE name='should_rollback'`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("partial DDL survived: %d %v", n, err)
	}
	if v, err := s.SchemaVersion(ctx); err != nil || v != len(embeddedMigrations()) {
		t.Fatalf("ledger changed: %d %v", v, err)
	}
	good := append(embeddedMigrations(), migration{len(embeddedMigrations()) + 1, `CREATE TABLE second_migration(id INTEGER PRIMARY KEY);`})
	if err := migrate(ctx, s.db, good); err != nil {
		t.Fatal(err)
	}
	if v, err := s.SchemaVersion(ctx); err != nil || v != len(embeddedMigrations())+1 {
		t.Fatalf("migration retry failed: %d %v", v, err)
	}
}

func TestSQLiteRefusesUnversionedDatabase(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	path := filepath.Join(dir, databaseName)
	if err := prepareFile(path); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", sqliteDSN(path))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := db.ExecContext(ctx, `CREATE TABLE unrelated(id INTEGER)`); err != nil {
		_ = db.Close()
		t.Fatal(err)
	}
	if err := db.Close(); err != nil {
		t.Fatal(err)
	}
	s, err := Open(ctx, dir)
	if s != nil {
		_ = s.Close()
	}
	if err == nil || !strings.Contains(err.Error(), "unversioned") {
		t.Fatalf("unversioned database accepted: %v", err)
	}
}

func TestSQLiteConcurrentMigration(t *testing.T) {
	ctx := testContext(t)
	dir := privateTempDir(t)
	// Prepare the empty file first: concurrent Open must serialize migration,
	// not race on initial file permissions or provisioning.
	if err := prepareFile(filepath.Join(dir, databaseName)); err != nil {
		t.Fatal(err)
	}
	var wg sync.WaitGroup
	errs := make(chan error, 4)
	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			s, err := Open(ctx, dir)
			if err == nil {
				err = s.Close()
			}
			errs <- err
		}()
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Fatal(err)
		}
	}
	s := testOpen(t, dir)
	var n int
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM schema_migrations`).Scan(&n); err != nil || n != len(embeddedMigrations()) {
		t.Fatalf("ledger duplicates: %d %v", n, err)
	}
}
