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
	parent := t.TempDir()
	dir := filepath.Join(parent, "preview-sites")
	if err := os.Mkdir(dir, 0755); err != nil {
		t.Fatal(err)
	}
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

func TestPHPPreviewMarker(t *testing.T) {
	parent := t.TempDir()
	dir := filepath.Join(parent, "preview-php-enabled")
	owner := uint32(os.Getuid())
	check := func(want bool, wantErr bool) {
		t.Helper()
		got, err := phpPreviewConfigured(dir, "demo.test", owner)
		if got != want || (err != nil) != wantErr {
			t.Fatalf("got %v, %v", got, err)
		}
	}
	check(false, false)
	if err := os.Mkdir(dir, 0755); err != nil {
		t.Fatal(err)
	}
	check(false, false)
	marker := filepath.Join(dir, "demo.test")
	if err := os.WriteFile(marker, []byte("bcphp-2d46458e3d1630d7dfe6\n"), 0644); err != nil {
		t.Fatal(err)
	}
	check(true, false)
	if err := os.Chmod(marker, 0666); err != nil {
		t.Fatal(err)
	}
	check(false, true)
	if err := os.Remove(marker); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(marker, []byte("bcphp-00000000000000000000\n"), 0644); err != nil {
		t.Fatal(err)
	}
	check(false, true)
	if err := os.Remove(marker); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(parent, "missing"), marker); err != nil {
		t.Fatal(err)
	}
	check(false, true)
}

func TestDynamicPreviewRoot(t *testing.T) {
	parent := t.TempDir()
	dir := filepath.Join(parent, "preview-sites")
	tlsDir := filepath.Join(parent, "preview-tls-conf")
	for _, d := range []string{dir, tlsDir} {
		if err := os.Mkdir(d, 0755); err != nil {
			t.Fatal(err)
		}
	}
	owner := uint32(os.Getuid())
	path := filepath.Join(dir, "app.test.conf")
	tlsPath := filepath.Join(tlsDir, "app.test.conf")
	config := "server {\n    server_name app.test;\n    root /var/lib/bluecloude-preview-sites/.account-homes/bcacct-42/public_html;\n    fastcgi_param SCRIPT_FILENAME /home/bcacct-42/public_html$fastcgi_script_name;\n    fastcgi_pass unix:/run/bluecloude-php-bcacct-42/fpm.sock;\n}\n"
	for _, tc := range []struct {
		data         string
		dynamic, bad bool
	}{
		{"static", false, false}, {config, true, false},
		{strings.ReplaceAll(config, "public_html", "../private"), false, true},
		{strings.Replace(config, "php-bcacct-42", "php-bcacct-43", 1), false, true},
	} {
		if err := os.WriteFile(path, []byte(tc.data), 0644); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(tlsPath, []byte(tc.data), 0644); err != nil {
			t.Fatal(err)
		}
		root, dynamic, err := previewDynamicRoot(dir, "app.test", owner)
		if dynamic != tc.dynamic || (err != nil) != tc.bad || dynamic && root != "/home/bcacct-42/public_html" {
			t.Fatalf("root=%q dynamic=%v err=%v", root, dynamic, err)
		}
	}
	if err := os.WriteFile(tlsPath, []byte(config), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte("static"), 0644); err != nil {
		t.Fatal(err)
	}
	if _, _, err := previewDynamicRoot(dir, "app.test", owner); err == nil {
		t.Fatal("partial dynamic mapping accepted")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink("/etc/passwd", path); err != nil {
		t.Fatal(err)
	}
	if _, _, err := previewDynamicRoot(dir, "app.test", owner); err == nil {
		t.Fatal("symlink accepted")
	}
}
