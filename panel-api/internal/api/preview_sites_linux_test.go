package api

import (
	"hosting-panel/panel-api/internal/storage"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestPreviewDomain(t *testing.T) {
	for _, name := range []string{"demo.test", "sub.demo.test", "a-1.test"} {
		if !validPreviewDomain(name) {
			t.Fatal(name)
		}
	}
	for _, name := range []string{"test", ".test", "a..test", "a.com", "A.test", "-a.test", "a-.test", "a.test/", "a;foo.test", "a\n.test", strings.Repeat("a", 64) + ".test"} {
		if validPreviewDomain(name) {
			t.Fatal(name)
		}
	}
}
func TestPreviewInventory(t *testing.T) {
	dir := t.TempDir()
	owner := uint32(os.Getuid())
	p := &PreviewSites{dir, owner}
	write := func(name string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(dir, name), []byte("fixture"), 0644); err != nil {
			t.Fatal(err)
		}
	}
	write("demo.test.conf")
	write("ignored.txt")
	sites, err := listPreviewSites(dir, owner)
	if err != nil || len(sites) != 1 || sites[0].Domain != "demo.test" {
		t.Fatalf("%v %v", sites, err)
	}
	for _, tc := range []struct {
		role, method string
		status       int
	}{{"admin", "GET", 200}, {"user", "GET", 403}, {"admin", "POST", 405}} {
		w := httptest.NewRecorder()
		r := httptest.NewRequest(tc.method, "/api/v1/admin/preview-sites", nil)
		if !p.ServeManagement(w, r, storage.Session{Role: tc.role}, "") || w.Code != tc.status {
			t.Fatalf("%v: %d", tc, w.Code)
		}
	}
	if err = os.Symlink(filepath.Join(dir, "demo.test.conf"), filepath.Join(dir, "evil.test.conf")); err != nil {
		t.Fatal(err)
	}
	if _, err = listPreviewSites(dir, owner); err == nil {
		t.Fatal("symlink accepted")
	}
}
