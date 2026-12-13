package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func TestQAContinuesAndBlocksUnsafe(t *testing.T) {
	suites := []qaSuite{
		{name: "bad", argv: []string{"bad"}},
		{name: "independent", argv: []string{"good"}},
		{name: "live", argv: []string{"unsafe"}, live: true},
		{name: "manual", manual: "requires fixture"},
	}
	var calls []string
	var out bytes.Buffer
	results := collectQA(context.Background(), &out, suites, func() error { return errors.New("revision mismatch") }, func(a []string) error {
		calls = append(calls, a[0])
		if a[0] == "bad" {
			return errors.New("exit status 1")
		}
		return nil
	})
	if !reflect.DeepEqual(calls, []string{"bad", "good"}) {
		t.Fatal(calls)
	}
	for i, want := range []string{"FAIL", "PASS", "BLOCKED", "MANUAL"} {
		if results[i].state != want {
			t.Fatal(results)
		}
	}
	if qaSummary(&out, results) == nil || !strings.Contains(out.String(), "PASS: 1 | FAIL: 1 | BLOCKED: 1 | MANUAL: 1") {
		t.Fatal(out.String())
	}
}
func TestQAGuardAndInterrupt(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	suites := []qaSuite{{name: "guarded", argv: []string{"forbidden"}, live: true, guard: "limits"}, {name: "interrupt", argv: []string{"interrupt"}}, {name: "later", argv: []string{"later"}}}
	var calls []string
	results := collectQA(ctx, io.Discard, suites, func() error { return nil }, func(a []string) error {
		calls = append(calls, a[0])
		if a[0] == "/usr/bin/sudo" {
			return errors.New("fixture occupied")
		}
		cancel()
		return nil
	})
	if !reflect.DeepEqual(calls, []string{"/usr/bin/sudo", "interrupt"}) {
		t.Fatal(calls)
	}
	for _, r := range results {
		if r.state != "BLOCKED" {
			t.Fatal(results)
		}
	}
}
func TestQAReportWriteFailureDoesNotStopOutput(t *testing.T) {
	var out bytes.Buffer
	w := &qaOutput{console: &out, file: errorWriter{}}
	if n, e := w.Write([]byte("first")); n != 5 || e != nil || w.err == nil {
		t.Fatal(n, e, w.err)
	}
	_, _ = w.Write([]byte("second"))
	if out.String() != "firstsecond" {
		t.Fatal(out.String())
	}
}

type errorWriter struct{}

func (errorWriter) Write([]byte) (int, error) { return 0, errors.New("disk full") }
func TestQAManifest(t *testing.T) {
	names := map[string]bool{}
	for _, s := range qaSuites() {
		if names[s.name] || s.name == "" {
			t.Fatal("duplicate suite", s.name)
		}
		names[s.name] = true
		if (len(s.argv) == 0) == (s.manual == "") {
			t.Fatal("invalid suite", s)
		}
		if len(s.argv) > 0 && s.argv[0] == "/usr/bin/sudo" && !s.live {
			t.Fatal("unguarded root test", s)
		}
	}
	for _, name := range []string{"Doctor", "Frontend unit", "Native domains / lifecycle / resource limits", "MariaDB SQL isolation", "Backup live create / restore", "Gate 6 WordPress / database recovery"} {
		if !names[name] {
			t.Fatal(name)
		}
	}
	if qaSummary(io.Discard, []qaResult{{state: "PASS"}, {state: "MANUAL"}}) != nil {
		t.Fatal("manual scope should not be reported as a failing executed suite")
	}
}

func TestQAUnregisteredScriptBlocked(t *testing.T) {
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, "tests"), 0700); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"test-sessions.sh", "test-backups.py", "test-future.py"} {
		if err := os.WriteFile(filepath.Join(root, "tests", name), []byte("unused"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	suites := qaSuites()
	result := qaInventory(root, suites)
	if len(result) != len(suites)+1 || result[len(suites)].name != "test-future.py" || result[len(suites)].blocked == "" {
		t.Fatal(result)
	}
}

func TestHostingQAUsesReviewedManifest(t *testing.T) {
	suites := hostingQA(qaSuites())
	if len(suites) != 20 {
		t.Fatalf("unexpected hosting suite count: %d", len(suites))
	}
	want := map[string]bool{"API / browser E2E": false, "MariaDB SQL isolation": false, "MariaDB recovery": false, "Backup live create / restore": false, "Gate 5 dynamic PHP": false, "Gate 6 WordPress / database recovery": false, "Managed domain journal": false, "Native domains / lifecycle / resource limits": false, "Gate 3 account lifecycle": false, "Gate 4 native file manager": false, "Batch activation / rollback recovery": false}
	for _, s := range suites {
		if s.manual != "" || len(s.argv) == 0 {
			t.Fatal(s)
		}
		if _, ok := want[s.name]; ok {
			if !s.live {
				t.Fatal(s)
			}
			want[s.name] = true
		}
	}
	for name, found := range want {
		if !found {
			t.Fatal(name)
		}
	}
}

// Only the explicitly reviewed kernel quota suite may classify 77 as blocked.
type qaExit77 struct{}

func (qaExit77) Error() string { return "exit status 77" }
func (qaExit77) ExitCode() int { return 77 }

func TestQAQuotaPrerequisiteCannotPass(t *testing.T) {
	suites := []qaSuite{{name: "quota", argv: []string{"quota"}, allowPrerequisiteSkip: true}, {name: "other", argv: []string{"other"}}, {name: "independent", argv: []string{"good"}}}
	results := collectQA(context.Background(), io.Discard, suites, func() error { return nil }, func(args []string) error {
		if args[0] == "good" {
			return nil
		}
		return qaExit77{}
	})
	if results[0].state != "BLOCKED" || results[1].state != "FAIL" || results[2].state != "PASS" || qaSummary(io.Discard, results) == nil {
		t.Fatal(results)
	}
	count := 0
	for _, s := range qaSuites() {
		if s.allowPrerequisiteSkip {
			count++
			if s.name != "Kernel disk / inode enforcement" || !s.live {
				t.Fatal(s)
			}
		}
	}
	if count != 1 {
		t.Fatal(count)
	}
}

func TestStorageQAUsesReviewedManifest(t *testing.T) {
	suites := storageQA(qaSuites())
	if len(suites) != 6 {
		t.Fatal(suites)
	}
	var auth, liveQuota, root int
	for _, s := range suites {
		if s.manual != "" || len(s.argv) == 0 {
			t.Fatal(s)
		}
		if qaNeedsCredentials(s.argv) {
			auth++
		}
		if s.name == "Kernel disk / inode enforcement" && s.allowPrerequisiteSkip && s.live {
			liveQuota++
		}
		if s.name == "Active native hosting root" && s.live && !s.allowPrerequisiteSkip {
			root++
		}
	}
	if auth != 2 || liveQuota != 1 || root != 1 {
		t.Fatal(suites)
	}
}
