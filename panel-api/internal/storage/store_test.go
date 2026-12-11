//go:build linux

package storage

import (
	"net/url"
	"os"
	"path/filepath"
	"testing"
)

func TestMigrationChecksumLineEndings(t *testing.T) {
	if checksum("SELECT 1;\r\n") != checksum("SELECT 1;\n") {
		t.Fatal("line endings changed checksum")
	}
	if checksum("SELECT 1;\n") == checksum("SELECT 2;\n") {
		t.Fatal("changed SQL has identical checksum")
	}
}

func TestDSNEscapesPath(t *testing.T) {
	path := "/tmp/private/a?mode=ro#b.sqlite3"
	u, err := url.Parse(sqliteDSN(path))
	if err != nil {
		t.Fatal(err)
	}
	if u.Path != path || u.Query().Get("mode") != "rw" || u.Query().Get("_txlock") != "immediate" || u.Fragment != "" {
		t.Fatalf("unsafe DSN: %s", u)
	}
}

func TestPrivatePath(t *testing.T) {
	dir := privateTempDir(t)
	path, err := privatePath(dir)
	if err != nil || path != filepath.Join(dir, databaseName) {
		t.Fatalf("valid directory: %s %v", path, err)
	}
	if _, err := privatePath("relative"); err == nil {
		t.Fatal("relative path accepted")
	}
	link := filepath.Join(t.TempDir(), "link")
	if err := os.Symlink(dir, link); err != nil {
		t.Fatal(err)
	}
	if _, err := privatePath(link); err == nil {
		t.Fatal("symlink directory accepted")
	}
	if err := os.Chmod(dir, 0755); err != nil {
		t.Fatal(err)
	}
	if _, err := privatePath(dir); err == nil {
		t.Fatal("public state directory accepted")
	}
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
}

func TestPrepareFile(t *testing.T) {
	path := filepath.Join(privateTempDir(t), databaseName)
	if err := prepareFile(path); err != nil {
		t.Fatal(err)
	}
	if err := prepareFile(path); err != nil {
		t.Fatal(err)
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if info.Mode().Perm() != 0600 {
		t.Fatal("database file is not private")
	}
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	if err := prepareFile(path); err == nil {
		t.Fatal("public database accepted")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(t.TempDir(), "target")
	if err := os.WriteFile(target, []byte("untouched"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, path); err != nil {
		t.Fatal(err)
	}
	if err := prepareFile(path); err == nil {
		t.Fatal("symlink database accepted")
	}
	if data, err := os.ReadFile(target); err != nil || string(data) != "untouched" {
		t.Fatal("symlink target changed")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err := os.Link(target, path); err != nil {
		t.Fatal(err)
	}
	if err := prepareFile(path); err == nil {
		t.Fatal("hard-linked database accepted")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path+"-wal", nil, 0600); err != nil {
		t.Fatal(err)
	}
	if err := prepareFile(path); err == nil {
		t.Fatal("unexpected WAL accepted")
	}
}

func privateTempDir(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	return dir
}
