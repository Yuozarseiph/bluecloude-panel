package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDeploymentProfileAndQAAdmission(t *testing.T) {
	for _, tc := range []struct {
		profile string
		allow   bool
	}{{"server", false}, {"legacy", false}, {"", false}, {"development", true}, {"unknown", false}} {
		if got := developmentAllowed(tc.profile) == nil; got != tc.allow {
			t.Fatalf("%q QA allowed=%v", tc.profile, got)
		}
	}
}
func TestDeploymentProfileMarker(t *testing.T) {
	dir := t.TempDir()
	p := filepath.Join(dir, "profile")
	if got, e := deploymentProfileAt(p); e != nil || got != "legacy" {
		t.Fatalf("missing: %q %v", got, e)
	}
	if err := os.WriteFile(p, []byte("server\n"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(p, 0644); err != nil {
		t.Fatal(err)
	}
	root := os.Geteuid() == 0 && os.Getegid() == 0
	got, e := deploymentProfileAt(p)
	if root && (e != nil || got != "server") || !root && e == nil {
		t.Fatalf("root ownership not enforced: %q %v", got, e)
	}
	for _, value := range []string{"server", "server\n\n", " server\n", "unknown\n"} {
		if err := os.WriteFile(p, []byte(value), 0644); err != nil {
			t.Fatal(err)
		}
		if _, e := deploymentProfileAt(p); e == nil {
			t.Fatalf("accepted %q", value)
		}
	}
	if err := os.WriteFile(p, []byte("development\n"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(p, 0666); err != nil {
		t.Fatal(err)
	}
	if _, e := deploymentProfileAt(p); e == nil {
		t.Fatal("writable marker accepted")
	}
	if err := os.Chmod(p, 0644); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(dir, "link")
	if err := os.Symlink(p, link); err != nil {
		t.Fatal(err)
	}
	if _, e := deploymentProfileAt(link); e == nil {
		t.Fatal("symlink accepted")
	}
	hard := filepath.Join(dir, "hard")
	if err := os.Link(p, hard); err != nil {
		t.Fatal(err)
	}
	if _, e := deploymentProfileAt(p); e == nil {
		t.Fatal("hardlink accepted")
	}
}
func TestReviewedServerRevision(t *testing.T) {
	sha := strings.Repeat("a", 40)
	for _, r := range []string{"", sha[:7], strings.Repeat("b", 40), sha + "\n", strings.ToUpper(sha), "main"} {
		if reviewedRevision(sha, r) == nil {
			t.Fatalf("accepted %q", r)
		}
	}
	if e := reviewedRevision(sha, sha); e != nil {
		t.Fatal(e)
	}
}
func TestServerMenuDoesNotAdvertiseQA(t *testing.T) {
	input := "4) Update from main\n5) Backend tests\n6) Live tests\n7) Native tests\n8) Backup tests\n9) Service status\n17) Prepare browser tests\n23) All tests\n25) Storage acceptance tests\n0) Exit"
	server := menuForProfile(input, "server")
	if strings.Contains(server, "tests") || !strings.Contains(server, "9) Service status") || !strings.Contains(server, "Update reviewed local revision") {
		t.Fatal(server)
	}
	if menuForProfile(input, "development") != input {
		t.Fatal("changed development menu")
	}
	if strings.Contains(menuForProfile(input, "legacy"), "tests") {
		t.Fatal("legacy QA advertised")
	}
}
