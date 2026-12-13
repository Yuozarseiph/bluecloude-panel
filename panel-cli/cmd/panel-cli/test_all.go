package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"time"
)

// A reviewed manifest, not glob execution: historical/parameterized tests must
// not accidentally become privileged commands when files are added to tests/.
type qaSuite struct {
	name    string
	argv    []string
	live    bool
	guard   string
	manual  string
	blocked string
	// Only reviewed prerequisite probes may return EX_SKIP (77).
	allowPrerequisiteSkip bool
}

func pythonSuite(name, script string, root, live bool, flags ...string) qaSuite {
	args := []string{"/usr/bin/python3", "-I", "-B", "tests/" + script}
	args = append(args, flags...)
	if root {
		args = append([]string{"/usr/bin/sudo", "--"}, args...)
	}
	return qaSuite{name: name, argv: args, live: live}
}
func shellSuite(name, script string, root, live bool) qaSuite {
	args := []string{"/bin/bash", "tests/" + script}
	if root {
		args = append([]string{"/usr/bin/sudo", "--"}, args...)
	}
	return qaSuite{name: name, argv: args, live: live}
}
func qaSuites() []qaSuite {
	quota := pythonSuite("Kernel disk / inode enforcement", "test-kernel-storage-quota-live.py", true, true, "--disposable")
	quota.allowPrerequisiteSkip = true
	return []qaSuite{
		{name: "Doctor", argv: []string{installedCLI, "doctor"}},
		pythonSuite("Release consistency", "test-release-consistency.py", false, false),
		{name: "Backend / CLI / race / vet", argv: []string{installedCLI, "test", "backend"}},
		{name: "Go foundation / agent", argv: []string{"/usr/bin/env", "GOTOOLCHAIN=go1.27.5", "/bin/bash", "tests/test-local.sh"}},
		shellSuite("Frontend unit", "test-ui.sh", false, false),
		pythonSuite("Deployment refresh", "test-deploy-refresh.py", false, false),
		pythonSuite("Update cleanup", "test-update-cleanup.py", false, false),
		pythonSuite("Node download integrity", "test-node-download.py", false, false),
		pythonSuite("Browser preparation regression", "test-prepare-browser.py", false, false),
		pythonSuite("Operator inventory", "test-operator-inventory.py", false, false),
		pythonSuite("Operator provisioning", "test-operator-provision.py", true, true),
		pythonSuite("Account lifecycle regression", "test-account-lifecycle.py", true, true),
		pythonSuite("Account limit readback", "test-account-limit-readback.py", false, false),
		pythonSuite("Account limit reconciliation", "test-account-limit-reconcile.py", false, false),
		pythonSuite("Storage accounting / phpMyAdmin config", "test-home-quota.py", false, false),
		pythonSuite("Storage acceptance probe regression", "test-storage-acceptance.py", true, true),
		pythonSuite("Managed domain journal", "test-managed-domains.py", true, true),
		pythonSuite("Native busy handling", "test-native-domains-busy.py", false, false),
		pythonSuite("Dynamic security", "test-dynamic-security.py", true, true),
		pythonSuite("Static publishing", "test-static-publish.py", true, true),
		pythonSuite("PHP settings", "test-php-settings.py", false, false),
		pythonSuite("MariaDB manager", "test-mariadb-manager.py", false, false),
		pythonSuite("Backup confinement / recovery", "test-backups.py", true, true),
		shellSuite("Nginx preview config", "test-preview-nginx.sh", false, false),
		shellSuite("PHP config", "test-php-config.sh", false, false),
		pythonSuite("QA fixture guard regression", "test-qa-fixtures.py", false, false),
		pythonSuite("QA credential transport", "test-qa-credentials.py", false, false),
		shellSuite("Installed VM smoke", "test-vm.sh", true, true),
		shellSuite("API / browser E2E", "test-auth-live.sh", false, true),
		shellSuite("Hosting HTTP/TLS preview", "test-preview-live.sh", true, true),
		shellSuite("PHP-FPM runtime", "test-php-live.sh", true, true),
		pythonSuite("Native domains / lifecycle / resource limits", "test-native-domains-live.py", true, true, "--test-recovery", "--test-account-lifecycle", "--test-resource-readback"),
		pythonSuite("Linux account home isolation", "test-hosting-homes-live.py", true, true),
		pythonSuite("Storage accounting live fixture", "test-account-storage-live.py", true, true),
		quota,
		{name: "Kernel cgroup limits", argv: []string{"/usr/bin/sudo", "--", "/usr/bin/python3", "-I", "-B", "tests/test-account-limits-live.py"}, live: true},
		{name: "MariaDB SQL isolation", argv: []string{"/usr/bin/sudo", "--", "/usr/bin/python3", "-I", "-B", "tests/test-mariadb-live.py"}, live: true},
		{name: "MariaDB recovery", argv: []string{"/usr/bin/sudo", "--", "/usr/bin/python3", "-I", "-B", "tests/test-mariadb-recovery-live.py"}, live: true},
		pythonSuite("Backup live create / restore", "test-backups-live.py", true, true),
		pythonSuite("Gate 3 account lifecycle", "test-gate3-account-lifecycle-live.py", true, true),
		pythonSuite("Gate 4 native file manager", "test-gate4-home-files-live.py", true, true),
		pythonSuite("Gate 5 dynamic PHP", "test-gate5-dynamic-php-live.py", true, true),
		pythonSuite("Batch activation / rollback recovery", "test-hosting-batch-live.py", true, true),
		pythonSuite("Gate 6 WordPress / database recovery", "test-gate6-wordpress-live.py", true, true),
		pythonSuite("Active native hosting root", "test-active-hosting-root.py", true, true, "--automatic", "--disposable"),
		// These are intentionally not executed as standalone suites.
		{name: "test-foundation.sh", manual: "Historical 0.2.0 deployment gate; not applicable to 0.7.0."},
		{name: "test-identity.sh", manual: "Covered by current test-sessions.sh (storage/auth/bootstrap)."},
		{name: "test-storage.sh", manual: "Covered by current test-sessions.sh (SQLite/race/vet)."},
	}
}

// New test entry points are visible but never executed automatically until reviewed.
func qaInventory(root string, suites []qaSuite) []qaSuite {
	registered := map[string]bool{"test-sessions.sh": true} // backend subcommand
	for _, s := range suites {
		if s.manual != "" {
			registered[s.name] = true
		}
		for _, arg := range s.argv {
			if strings.HasPrefix(arg, "tests/test-") {
				registered[filepath.Base(arg)] = true
			}
		}
	}
	for _, pattern := range []string{"test-*.sh", "test-*.py"} {
		files, err := filepath.Glob(filepath.Join(root, "tests", pattern))
		if err != nil {
			suites = append(suites, qaSuite{name: "Test inventory", blocked: "could not inspect test entry points"})
			continue
		}
		for _, file := range files {
			name := filepath.Base(file)
			if !registered[name] {
				suites = append(suites, qaSuite{name: name, blocked: "unregistered test; review and add to the QA manifest"})
			}
		}
	}
	return suites
}

type qaResult struct {
	name, state, detail string
	elapsed             time.Duration
}

// Continue independent suites after a nonzero exit; only block unsafe suites
// and do not start more operations after an operator interrupt.
func collectQA(ctx context.Context, out io.Writer, suites []qaSuite, revision func() error, run func([]string) error) []qaResult {
	results := make([]qaResult, 0, len(suites))
	for i, s := range suites {
		fmt.Fprintf(out, "\n=== [%d/%d] %s ===\n", i+1, len(suites), s.name)
		start := time.Now()
		r := qaResult{name: s.name, state: "PASS"}
		switch {
		case s.manual != "":
			r.state, r.detail = "MANUAL", s.manual
		case s.blocked != "":
			r.state, r.detail = "BLOCKED", s.blocked
		case ctx.Err() != nil:
			r.state, r.detail = "BLOCKED", "Interrupted by operator"
		default:
			var err error
			if s.live {
				err = revision()
			}
			if err == nil && s.guard != "" {
				err = run([]string{"/usr/bin/sudo", "--", "/usr/bin/python3", "-I", "-B", "tests/check-qa-fixtures.py", s.guard})
				if err != nil {
					err = fmt.Errorf("fixed QA fixture preflight: %w", err)
				}
			}
			if err != nil {
				r.state, r.detail = "BLOCKED", err.Error()
			} else if ctx.Err() != nil {
				r.state, r.detail = "BLOCKED", "Interrupted by operator"
			} else if err = run(s.argv); err != nil {
				r.state, r.detail = "FAIL", err.Error()
				var exit interface{ ExitCode() int }
				if s.allowPrerequisiteSkip && errors.As(err, &exit) && exit.ExitCode() == 77 {
					r.state, r.detail = "BLOCKED", "Filesystem quota prerequisite unavailable; see detailed preflight."
				}
			}
			if ctx.Err() != nil && r.state == "PASS" {
				r.state, r.detail = "BLOCKED", "Interrupted by operator"
			}
		}
		r.elapsed = time.Since(start)
		fmt.Fprintf(out, "[%s] %s (%s) %s\n", r.state, r.name, r.elapsed.Round(time.Second), r.detail)
		results = append(results, r)
	}
	return results
}
func qaSummary(out io.Writer, results []qaResult) error {
	counts := map[string]int{}
	fmt.Fprintln(out, "\n=== BLUECLOUDE QA SUMMARY (suite exit status) ===")
	for _, r := range results {
		counts[r.state]++
		fmt.Fprintf(out, "%-8s %-44s %8s  %s\n", r.state, r.name, r.elapsed.Round(time.Second), r.detail)
	}
	fmt.Fprintf(out, "\nPASS: %d | FAIL: %d | BLOCKED: %d | MANUAL: %d\n", counts["PASS"], counts["FAIL"], counts["BLOCKED"], counts["MANUAL"])
	fmt.Fprintln(out, "PASS means the suite exited zero; individual skipped cases are in the detailed output. MANUAL items are not verified. This is not production acceptance.")
	if counts["FAIL"]+counts["BLOCKED"] > 0 {
		return errors.New("one or more QA suites failed or were blocked")
	}
	return nil
}

// A failed report write must not interrupt a test's output or cleanup.
// Output is still displayed to the terminal; the report is then marked incomplete.
type qaOutput struct {
	console, file io.Writer
	err           error
}

func (w *qaOutput) Write(p []byte) (int, error) {
	_, _ = w.console.Write(p)
	if w.err == nil {
		n, e := w.file.Write(p)
		if e != nil {
			w.err = e
		} else if n != len(p) {
			w.err = io.ErrShortWrite
		}
	}
	return len(p), nil
}

// Use the same reviewed commands and safety gates for the focused regression.
func hostingQA(suites []qaSuite) []qaSuite {
	selected := map[string]bool{
		"Doctor": true, "Storage accounting / phpMyAdmin config": true,
		"PHP settings": true, "MariaDB manager": true,
		"Backup confinement / recovery": true, "API / browser E2E": true,
		"MariaDB SQL isolation": true, "MariaDB recovery": true,
		"Backup live create / restore": true, "Gate 5 dynamic PHP": true,
		"Gate 6 WordPress / database recovery":         true,
		"Managed domain journal":                       true,
		"Native domains / lifecycle / resource limits": true,
		"Gate 3 account lifecycle":                     true, "Gate 4 native file manager": true,
		"Batch activation / rollback recovery": true,
		"Storage accounting live fixture":      true,
		"Storage acceptance probe regression":  true,
		"Kernel disk / inode enforcement":      true,
		"Active native hosting root":           true,
	}
	var result []qaSuite
	for _, s := range suites {
		if selected[s.name] {
			result = append(result, s)
		}
	}
	return result
}

// Focused storage acceptance uses the same reviewed commands, credentials,
// revision checks, and combined report as the complete manifest.
func storageQA(suites []qaSuite) []qaSuite {
	selected := map[string]bool{
		"Doctor":                                 true,
		"Storage accounting / phpMyAdmin config": true,
		"Storage acceptance probe regression":    true,
		"Storage accounting live fixture":        true,
		"Kernel disk / inode enforcement":        true,
		"Active native hosting root":             true,
	}
	var result []qaSuite
	for _, s := range suites {
		if selected[s.name] {
			result = append(result, s)
		}
	}
	return result
}

func testAll(reader *bufio.Scanner, kind string) error {
	if err := requireDevelopment(); err != nil {
		return err
	}
	root, err := repo()
	if err != nil {
		return err
	}
	if st, e := os.Stdin.Stat(); e != nil || st.Mode()&os.ModeCharDevice == 0 {
		return errors.New("test all requires an interactive terminal")
	}
	scope := "full"
	switch kind {
	case "hosting":
		scope = "hosting regression"
	case "storage":
		scope = "storage acceptance"
	}
	if !confirm(reader, "Selected disposable-environment QA creates accounts/data, downloads dependencies and may stop/restart Linux services. Independent tests continue after failures. Never run on production. Review the private report before sharing.", "DEV") {
		return errors.New("cancelled")
	}
	head, err := bounded("/usr/bin/git", "-C", root, "rev-parse", "HEAD")
	if err != nil || head == "" {
		return errors.New("cannot identify source revision")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	f, err := os.CreateTemp(home, "bluecloude-qa-*.log")
	if err != nil {
		return err
	}
	out := &qaOutput{console: os.Stdout, file: f}
	fmt.Fprintf(out, "BlueCloude development QA (%s)\nUTC: %s\nSource: %s\nInstalled: %s\nProvisioned: %s\nReport: %s\nPrivate raw test output; may include sensitive fixture/error details. Review before sharing.\n", scope, time.Now().UTC().Format(time.RFC3339), head, readTrim("/opt/hosting-panel/current/build-manifest/git-commit"), readTrim("/etc/hosting-panel/hosting-provision-commit"), f.Name())
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	var credentials []byte
	defer func() { clear(credentials) }()
	run := func(argv []string) error {
		if len(argv) == 0 {
			return errors.New("empty QA command")
		}
		fmt.Fprintf(out, "Command: %s\n", strings.Join(argv, " "))
		launch := func(args, env []string) error {
			cmd := exec.Command(args[0], args[1:]...)
			cmd.Dir, cmd.Stdin, cmd.Stdout, cmd.Stderr, cmd.Env = root, os.Stdin, out, out, env
			return cmd.Run()
		}
		if qaNeedsCredentials(argv) {
			_, _, uid := qaCredentialCommand(argv, "")
			return qaServeCredentials(credentials, uid, func(path string) error {
				args, env, _ := qaCredentialCommand(argv, path)
				return launch(args, env)
			})
		}
		return launch(argv, qaCleanEnv())
	}
	revision := func() error {
		current, e := repo()
		if e != nil {
			return e
		}
		if current != root {
			return errors.New("source directory changed")
		}
		now, e := bounded("/usr/bin/git", "-C", root, "rev-parse", "HEAD")
		if e != nil || now != head || head != readTrim("/opt/hosting-panel/current/build-manifest/git-commit") || head != readTrim("/etc/hosting-panel/hosting-provision-commit") {
			return errors.New("source, binary and provisioning revision must match; run reviewed update before live QA")
		}
		return nil
	}
	suites := qaInventory(root, qaSuites())
	switch kind {
	case "hosting":
		suites = hostingQA(suites)
	case "storage":
		suites = storageQA(suites)
	}
	// Prompt once, outside the report writer. Other suites remain runnable if
	// verification fails. Do not collect credentials for a mismatched revision.
	var credentialErr error
	if credentialErr = revision(); credentialErr == nil && ctx.Err() == nil {
		fmt.Fprintln(out, "Authenticate the QA administrator once for this run (password hidden).")
		credentials, credentialErr = qaPrompt(root)
	}
	if credentialErr != nil || ctx.Err() != nil {
		for i := range suites {
			if qaNeedsCredentials(suites[i].argv) {
				suites[i].blocked = "Shared administrator verification unavailable; no authenticated QA attempted"
			}
		}
	} else {
		fmt.Fprintln(out, "QA administrator verified; authenticated suites will reuse the in-memory credentials for independent real logins.")
	}
	results := collectQA(ctx, out, suites, revision, run)
	result := qaSummary(out, results)
	syncErr := f.Sync()
	closeErr := f.Close()
	fmt.Printf("\nPrivate QA report: %s\n", f.Name())
	if out.err != nil || syncErr != nil || closeErr != nil {
		return errors.New("QA report is incomplete; inspect terminal output")
	}
	return result
}
