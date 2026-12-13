package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const installedCLI = "/opt/hosting-panel/current/bin/panel-cli"
const registry = "/var/lib/hosting-panel-homes"

var units = []string{"hosting-panel-api.service", "hosting-panel-agent.socket", "bluecloude-preview-nginx.service", "mariadb.service", "bluecloude-phpmyadmin.service", "bluecloude-phpmyadmin-nginx.service", "bluecloude-account.socket", "bluecloude-home-files.socket", "bluecloude-mariadb.socket", "bluecloude-site-create.socket", "bluecloude-static-publish.socket", "bluecloude-root-recovery.timer", "bluecloude-limits-reconcile.timer", "bluecloude-backup.timer"}

func bounded(name string, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	out, err := exec.CommandContext(ctx, name, args...).CombinedOutput()
	return strings.TrimSpace(string(out)), err
}
func readTrim(path string) string {
	b, e := os.ReadFile(path)
	if e != nil {
		return ""
	}
	return strings.TrimSpace(string(b))
}
func services() error {
	failed := false
	for _, unit := range units {
		state, err := bounded("/usr/bin/systemctl", "is-active", unit)
		fmt.Printf("%-43s %s\n", unit, state)
		if err != nil || state != "active" {
			failed = true
		}
	}
	if failed {
		return errors.New("one or more required services are not active")
	}
	return nil
}
func registryState(path string) error {
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	st, ok := info.Sys().(*syscall.Stat_t)
	if !ok || !info.IsDir() || info.Mode().Perm() != 0700 || st.Uid != 0 || st.Gid != 0 {
		return errors.New("unsafe registry ownership or permissions; manual review required")
	}
	return nil
}
func doctor() error {
	failed := false
	check := func(name string, err error) {
		if err != nil {
			fmt.Printf("[FAIL] %s: %v\n", name, err)
			failed = true
		} else {
			fmt.Printf("[ OK ] %s\n", name)
		}
	}
	fmt.Println("BlueCloude diagnostics (read-only)")
	profile, profileErr := deploymentProfile()
	check("Deployment profile", profileErr)
	if profileErr == nil {
		fmt.Printf("Mode: %s\n", profile)
	}
	fmt.Printf("Version: %s | Schema: %s\n", readTrim("/etc/hosting-panel/phase0-installed"), readTrim("/opt/hosting-panel/current/build-manifest/schema-version"))
	if strings.Contains(strings.ToLower(readTrim("/proc/sys/kernel/osrelease")), "microsoft") {
		fmt.Println("Environment: WSL. Use localhost (Linux MariaDB Unix socket) for hosted applications; never change the Windows database.")
	}
	commit := readTrim("/opt/hosting-panel/current/build-manifest/git-commit")
	provision := readTrim("/etc/hosting-panel/hosting-provision-commit")
	if commit == "" || commit != provision {
		check("Provisioning revision", errors.New("missing or mismatched marker; run bluecloude update after reviewing source"))
	} else {
		fmt.Printf("[ OK ] Provisioning revision: %s\n", commit)
	}
	check("Account registry", registryState(registry))
	check("Private backup storage", registryState("/var/lib/bluecloude-backups"))
	for _, path := range []string{"/usr/sbin/php-fpm8.3", "/usr/sbin/nginx", "/usr/sbin/mariadbd"} {
		_, e := os.Stat(path)
		check(path, e)
	}
	socket, socketErr := os.Stat("/run/mysqld/mysqld.sock")
	if socketErr == nil && socket.Mode()&os.ModeSocket == 0 {
		socketErr = errors.New("not a Unix socket")
	}
	check("MariaDB local socket presence (not an authentication test)", socketErr)
	controllers := strings.Fields(readTrim("/sys/fs/cgroup/cgroup.controllers"))
	for _, want := range []string{"cpu", "memory", "pids"} {
		found := false
		for _, got := range controllers {
			if got == want {
				found = true
			}
		}
		if !found {
			check("cgroup "+want, errors.New("controller missing"))
		}
	}
	if _, err := exec.LookPath("gcc"); profile == "development" && err != nil {
		fmt.Println("[WARN] Test dependency gcc missing. Install build-essential only when running development tests.")
	}
	if libs, err := bounded("/sbin/ldconfig", "-p"); profile == "development" && (err != nil || !strings.Contains(libs, "libnspr4.so")) {
		fmt.Println("[WARN] Chromium runtime library libnspr4 missing or unverified. Run bluecloude test browser before live QA.")
	}
	check("HTTPS API", status())
	check("Service health", services())
	if failed {
		fmt.Println("Use bluecloude logs SCOPE for details; bluecloude repair repairs the missing account registry. For inactive managed units use bluecloude repair services. For provisioning use bluecloude reconcile (matching source) or bluecloude update.")
		return errors.New("diagnostics found issues")
	}
	return nil
}
func runInteractive(dir, name string, args ...string) error {
	cmd := exec.Command(name, args...)
	cmd.Dir = dir
	cmd.Stdin = os.Stdin
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}
func privileged(action string) error {
	if os.Geteuid() != 0 {
		return runInteractive("/", "/usr/bin/sudo", installedCLI, action)
	}
	switch action {
	case "repair":
		// Use only the installed, root-owned helper, never a user checkout.
		if readTrim("/etc/hosting-panel/phase0-installed") != "0.7.0" {
			return errors.New("active 0.7.0 required")
		}
		helper := "/opt/hosting-panel/current/hosting-tools/installer/ensure-account-registry.sh"
		if _, e := os.Stat(helper); e != nil {
			return errors.New("repair helper not deployed; finish provisioning with bluecloude update")
		}
		if e := runInteractive("/", "/bin/bash", helper); e != nil {
			return e
		}
		return doctor()
	case "restart-api-confirmed":
		if e := runInteractive("/", "/usr/bin/systemctl", "restart", "hosting-panel-api.service"); e != nil {
			return e
		}
		return status()
	default:
		return errors.New("unsupported privileged operation")
	}
}
func repo() (string, error) {
	if os.Geteuid() == 0 {
		return "", errors.New("run source operations as your regular Linux user, not root")
	}
	home, e := os.UserHomeDir()
	if e != nil {
		return "", e
	}
	root := filepath.Join(home, "hosting-panel")
	if _, e = os.Stat(filepath.Join(root, "installer", "update.sh")); e != nil {
		return "", fmt.Errorf("reviewed source checkout required at %s", root)
	}
	branch, e := bounded("/usr/bin/git", "-C", root, "branch", "--show-current")
	if e != nil || branch != "main" {
		return "", errors.New("checkout must be on main")
	}
	dirty, e := bounded("/usr/bin/git", "-C", root, "status", "--porcelain", "--untracked-files=no")
	if e != nil || dirty != "" {
		return "", errors.New("clean committed checkout required")
	}
	remote, e := bounded("/usr/bin/git", "-C", root, "remote", "get-url", "origin")
	if e != nil || !strings.EqualFold(strings.TrimSuffix(remote, ".git"), "https://github.com/Yuozarseiph/bluecloude-panel") {
		return "", errors.New("unexpected origin; use the canonical HTTPS checkout")
	}
	return root, nil
}
func confirm(reader *bufio.Scanner, prompt, word string) bool {
	fmt.Printf("%s Type %s to continue: ", prompt, word)
	return reader.Scan() && strings.TrimSpace(reader.Text()) == word
}
func update(reader *bufio.Scanner, pull bool, requested ...string) error {
	profile, err := deploymentProfile()
	if err != nil {
		return err
	}
	root, e := repo()
	if e != nil {
		return e
	}
	if profile == "server" {
		head, err := bounded("/usr/bin/git", "-C", root, "rev-parse", "HEAD")
		if err != nil {
			return err
		}
		var target string
		if !pull {
			target = readTrim("/opt/hosting-panel/current/build-manifest/git-commit")
		} else if len(requested) == 1 {
			target = requested[0]
		} else {
			fmt.Print("Full reviewed commit (already fast-forwarded locally): ")
			if !reader.Scan() {
				return errors.New("cancelled")
			}
			target = strings.TrimSpace(reader.Text())
		}
		if err := reviewedRevision(head, target); err != nil {
			return err
		}
		if !confirm(reader, "Server maintenance may restart services. Verify independent backups and maintenance window.", "UPDATE") {
			return errors.New("cancelled")
		}
		return runInteractive(root, "/usr/bin/env", "-u", "BLUECLOUDE_DEVELOPMENT_VM", "/bin/bash", "installer/update.sh", "--commit", target)
	}
	if len(requested) != 0 {
		return errors.New("explicit commit updates are for server installations")
	}
	if !confirm(reader, "Development update (may restart panel services). Use a disposable environment.", "DEV") {
		return errors.New("cancelled")
	}
	if pull {
		if e = runInteractive(root, "/usr/bin/git", "pull", "--ff-only", "origin", "main"); e != nil {
			return e
		}
	} else {
		head, err := bounded("/usr/bin/git", "-C", root, "rev-parse", "HEAD")
		if err != nil || head == "" || head != readTrim("/opt/hosting-panel/current/build-manifest/git-commit") {
			return errors.New("reconcile requires the matching installed revision; use update for a new revision")
		}
	}
	return runInteractive(root, "/usr/bin/env", "BLUECLOUDE_DEVELOPMENT_VM=1", "/bin/bash", "installer/update.sh")
}
func test(reader *bufio.Scanner, kind string) error {
	if err := requireDevelopment(); err != nil {
		return err
	}
	if kind == "all" || kind == "hosting" || kind == "storage" {
		return testAll(reader, kind)
	}
	return runTest(reader, kind, false)
}
func runTest(reader *bufio.Scanner, kind string, confirmed bool) error {
	if err := requireDevelopment(); err != nil {
		return err
	}
	root, e := repo()
	if e != nil {
		return e
	}
	if kind == "backend" {
		if _, e = exec.LookPath("gcc"); e != nil {
			if !confirm(reader, "GCC is missing. Install build-essential in Linux?", "YES") {
				return e
			}
			if e = runInteractive(root, "/usr/bin/sudo", "/usr/bin/apt-get", "install", "-y", "build-essential"); e != nil {
				return e
			}
		}
		return runInteractive(root, "/bin/bash", "tests/test-sessions.sh")
	}
	if kind == "browser" {
		return runInteractive(root, "/bin/bash", "tests/test-auth-live.sh", "--prepare-only")
	}
	if kind != "live" && kind != "native" && kind != "backup" {
		return errors.New("usage: bluecloude test backend|browser|live|native|backup|storage|hosting|all")
	}
	head, e := bounded("/usr/bin/git", "-C", root, "rev-parse", "HEAD")
	if e != nil || head == "" || head != readTrim("/opt/hosting-panel/current/build-manifest/git-commit") || head != readTrim("/etc/hosting-panel/hosting-provision-commit") {
		return errors.New("source, binary and provisioning revision must match before live tests")
	}
	if !confirmed && !confirm(reader, "Live QA creates test accounts/data and may restart services. Disposable environment only.", "DEV") {
		return errors.New("cancelled")
	}
	switch kind {
	case "live":
		return runInteractive(root, "/bin/bash", "tests/test-auth-live.sh")
	case "native":
		return runInteractive(root, "/usr/bin/sudo", "/usr/bin/python3", "-I", "-B", "tests/test-native-domains-live.py", "--test-recovery", "--test-account-lifecycle")
	case "backup":
		return runInteractive(root, "/usr/bin/sudo", "/usr/bin/python3", "-I", "-B", "tests/test-backups-live.py")
	}
	return nil
}
func urls() {
	port := readTrim("/etc/hosting-panel/port")
	fmt.Printf("Panel: https://localhost:%s/\nphpMyAdmin: https://localhost:8445/\nLocal preview: http://localhost:8080/ or https://localhost:8444/\nUse the configured site Host name for preview routes.\n", port)
}
func dispatch(args []string) error {
	reader := bufio.NewScanner(os.Stdin)
	if len(args) > 0 && args[0] == "_operator" {
		return rootDispatch(args[1:])
	}
	if len(args) > 0 && args[0] == "service" {
		if len(args) == 1 {
			showServiceAliases()
			return nil
		}
		return manageService(reader, args[1:])
	}
	if len(args) > 0 && args[0] == "backup" {
		return backupOperation(reader, args[1:])
	}
	if len(args) == 2 && args[0] == "logs" {
		return scopedLogs(args[1])
	}
	if len(args) == 2 && args[0] == "reset-admin" {
		return resetAdministrator(reader, args[1])
	}
	if len(args) == 2 && args[0] == "repair" && args[1] == "services" {
		return repairServices(reader)
	}
	if len(args) == 2 && args[0] == "update" {
		return update(reader, true, args[1])
	}
	if len(args) == 2 && args[0] == "test" {
		return test(reader, args[1])
	}
	if len(args) != 1 {
		return errors.New("usage: bluecloude [status|doctor|services|repair|update|reconcile|logs|restart-api|urls|test KIND|version]")
	}
	switch args[0] {
	case "help", "--help", "-h":
		fmt.Println("bluecloude: interactive operator menu\nstatus | doctor | profile | services | repair [services] | update [REVIEWED_COMMIT] | reconcile | logs [all|backup|account|php|database|api] | restart-api | urls | version\nservice [start|stop|restart ALIAS] | reset-admin LOGIN | backup list|create ACCOUNT_ID | backup restore|delete ACCOUNT_ID BACKUP_ID | accounts | report | recovery | uninstall-plan")
		if requireDevelopment() == nil {
			fmt.Println("Development only: test backend|browser|live|native|backup|storage|hosting|all")
		}
		return nil
	case "profile":
		return showProfile()
	case "status":
		return status()
	case "doctor":
		return doctor()
	case "services":
		return services()
	case "repair":
		return privileged(args[0])
	case "logs":
		return scopedLogs("all")
	case "accounts":
		return rootCommand("accounts")
	case "report":
		return report()
	case "recovery":
		recoveryGuidance()
		return nil
	case "uninstall-plan":
		return rootCommand("uninstall-plan")
	case "restart-api":
		if !confirm(reader, "Restart panel API?", "YES") {
			return errors.New("cancelled")
		}
		return privileged("restart-api-confirmed")
	case "restart-api-confirmed":
		if os.Geteuid() != 0 {
			return errors.New("root required")
		}
		if e := runInteractive("/", "/usr/bin/systemctl", "restart", "hosting-panel-api.service"); e != nil {
			return e
		}
		return status()
	case "update":
		return update(reader, true)
	case "reconcile":
		return update(reader, false)
	case "urls":
		urls()
		return nil
	default:
		return errors.New("unknown command; run bluecloude for menu")
	}
}
func menu() error {
	if st, e := os.Stdin.Stat(); e != nil || st.Mode()&os.ModeCharDevice == 0 {
		return errors.New("interactive terminal required; use a subcommand")
	}
	reader := bufio.NewScanner(os.Stdin)
	for {
		profile, err := deploymentProfile()
		if err != nil {
			return err
		}
		fmt.Printf("\nDeployment profile: %s\n", profile)
		fmt.Print(menuForProfile("\n=== BlueCloude Control Center ===\n1) Panel status\n2) Doctor / diagnostics\n3) Safe repair (account registry)\n4) Update from main\n5) Backend tests\n6) Live authentication tests\n7) Native account tests\n8) Backup live tests\n9) Service status\n10) Logs\n11) Restart panel API\n12) Access URLs\n13) Reconcile current installation\n14) Manage services\n15) Reset administrator password\n16) Backup center\n17) Prepare browser tests\n18) Save diagnostic report\n19) Start inactive managed services\n20) Recovery guidance\n21) Uninstall inventory (dry-run only)\n22) Targeted logs\n23) All development tests + report\n24) Account ID inventory\n25) Storage acceptance tests\n0) Exit\nSelect: ", profile))
		if !reader.Scan() {
			return reader.Err()
		}
		var e error
		switch strings.TrimSpace(reader.Text()) {
		case "0":
			return nil
		case "1":
			e = status()
		case "2":
			e = doctor()
		case "3":
			e = privileged("repair")
		case "4":
			e = update(reader, true)
		case "5":
			e = test(reader, "backend")
		case "6":
			e = test(reader, "live")
		case "7":
			e = test(reader, "native")
		case "8":
			e = test(reader, "backup")
		case "9":
			e = services()
		case "10":
			e = scopedLogs("all")
		case "11":
			if confirm(reader, "Restart panel API?", "YES") {
				e = privileged("restart-api-confirmed")
			}
		case "12":
			urls()
		case "13":
			e = update(reader, false)
		case "14":
			e = serviceMenu(reader)
		case "15":
			fmt.Print("Existing administrator login: ")
			if !reader.Scan() {
				return reader.Err()
			}
			e = resetAdministrator(reader, strings.TrimSpace(reader.Text()))
		case "16":
			e = backupMenu(reader)
		case "17":
			e = test(reader, "browser")
		case "18":
			e = report()
		case "19":
			e = repairServices(reader)
		case "20":
			recoveryGuidance()
		case "21":
			e = rootCommand("uninstall-plan")
		case "22":
			fmt.Print("1) All\n2) Backup\n3) Accounts\n4) PHP\n5) Database\n6) API\n0) Back\nSelect: ")
			if !reader.Scan() {
				return reader.Err()
			}
			selection := strings.TrimSpace(reader.Text())
			if selection != "0" {
				e = scopedLogs(map[string]string{"1": "all", "2": "backup", "3": "account", "4": "php", "5": "database", "6": "api"}[selection])
			}
		case "23":
			e = test(reader, "all")
		case "24":
			e = rootCommand("accounts")
		case "25":
			e = test(reader, "storage")
		default:
			fmt.Println("Invalid selection.")
			continue
		}
		if e != nil {
			fmt.Printf("[FAIL] %v\n", e)
		} else {
			fmt.Println("[ OK ] Completed.")
		}
	}
}
