package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const toolsDir = "/opt/hosting-panel/current/hosting-tools/installer/"

type managedUnit struct{ alias, unit string }

var managedUnits = []managedUnit{
	{"agent", "hosting-panel-agent.socket"},
	{"api", "hosting-panel-api.service"},
	{"nginx", "bluecloude-preview-nginx.service"},
	{"mariadb", "mariadb.service"},
	{"phpmyadmin-fpm", "bluecloude-phpmyadmin.service"},
	{"phpmyadmin-nginx", "bluecloude-phpmyadmin-nginx.service"},
	{"account", "bluecloude-account.socket"},
	{"files", "bluecloude-home-files.socket"},
	{"database", "bluecloude-mariadb.socket"},
	{"site-create", "bluecloude-site-create.socket"},
	{"publish", "bluecloude-static-publish.socket"},
	{"recovery-timer", "bluecloude-root-recovery.timer"},
	{"limits-timer", "bluecloude-limits-reconcile.timer"},
	{"backup-timer", "bluecloude-backup.timer"},
}

func serviceUnit(action, alias string) (string, error) {
	if action != "start" && action != "stop" && action != "restart" {
		return "", errors.New("service action must be start, stop or restart")
	}
	for _, u := range managedUnits {
		if u.alias == alias {
			return u.unit, nil
		}
	}
	return "", errors.New("unknown managed service alias")
}
func rootCommand(args ...string) error {
	if os.Geteuid() == 0 {
		return rootDispatch(args)
	}
	return runInteractive("/", "/usr/bin/sudo", append([]string{installedCLI, "_operator"}, args...)...)
}
func showServiceAliases() {
	for i, u := range managedUnits {
		fmt.Printf("%2d) %-20s %s\n", i+1, u.alias, u.unit)
	}
}
func manageService(reader *bufio.Scanner, args []string) error {
	if len(args) != 2 {
		return errors.New("usage: bluecloude service start|stop|restart ALIAS")
	}
	unit, e := serviceUnit(args[0], args[1])
	if e != nil {
		return e
	}
	if !confirm(reader, fmt.Sprintf("%s %s? This affects the Linux service only; workloads may be interrupted.", args[0], unit), "YES") {
		return errors.New("cancelled")
	}
	return rootCommand("service", args[0], args[1])
}
func serviceMenu(reader *bufio.Scanner) error {
	showServiceAliases()
	fmt.Print("Select service (0 = back): ")
	if !reader.Scan() {
		return errors.New("cancelled")
	}
	number, e := strconv.Atoi(strings.TrimSpace(reader.Text()))
	if e != nil || number < 0 || number > len(managedUnits) {
		return errors.New("invalid service selection")
	}
	if number == 0 {
		return nil
	}
	fmt.Print("1) Start\n2) Stop\n3) Restart\n0) Back\nSelect action: ")
	if !reader.Scan() {
		return errors.New("cancelled")
	}
	action := strings.TrimSpace(reader.Text())
	if action == "0" {
		return nil
	}
	return manageService(reader, []string{map[string]string{"1": "start", "2": "stop", "3": "restart"}[action], managedUnits[number-1].alias})
}

var loginRE = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$`)
var accountIDRE = regexp.MustCompile(`^[1-9][0-9]{0,8}$`)
var backupIDRE = regexp.MustCompile(`^[0-9]{8}-[0-9]{6}-[a-f0-9]{8}$`)

func validBackupArgs(args []string) bool {
	if len(args) < 2 || len(args) > 3 || !accountIDRE.MatchString(args[1]) {
		return false
	}
	switch args[0] {
	case "list", "create":
		return len(args) == 2
	case "restore", "delete":
		return len(args) == 3 && backupIDRE.MatchString(args[2])
	}
	return false
}
func backupOperation(reader *bufio.Scanner, args []string) error {
	if !validBackupArgs(args) {
		return errors.New("usage: bluecloude backup list|create ACCOUNT_ID; backup restore|delete ACCOUNT_ID BACKUP_ID")
	}
	if args[0] == "create" && !confirm(reader, "Create backup (existing retention policy applies)?", "YES") {
		return errors.New("cancelled")
	}
	if args[0] == "restore" || args[0] == "delete" {
		if !confirm(reader, fmt.Sprintf("%s backup for account %s? Restore overwrites archived files and database contents; delete removes the selected backup.", args[0], args[1]), args[2]) {
			return errors.New("cancelled")
		}
	}
	return rootCommand(append([]string{"backup"}, args...)...)
}
func backupMenu(reader *bufio.Scanner) error {
	fmt.Print("1) List backups\n2) Create backup\n3) Restore backup\n4) Delete backup\n5) List account IDs\n0) Back\nSelect: ")
	if !reader.Scan() {
		return errors.New("cancelled")
	}
	action := map[string]string{"1": "list", "2": "create", "3": "restore", "4": "delete"}[strings.TrimSpace(reader.Text())]
	if strings.TrimSpace(reader.Text()) == "0" {
		return nil
	}
	if strings.TrimSpace(reader.Text()) == "5" {
		return rootCommand("accounts")
	}
	if action == "" {
		return errors.New("invalid selection")
	}
	fmt.Print("Account numeric ID: ")
	if !reader.Scan() {
		return errors.New("cancelled")
	}
	args := []string{action, strings.TrimSpace(reader.Text())}
	if action == "restore" || action == "delete" {
		fmt.Print("Backup ID: ")
		if !reader.Scan() {
			return errors.New("cancelled")
		}
		args = append(args, strings.TrimSpace(reader.Text()))
	}
	return backupOperation(reader, args)
}
func resetAdministrator(reader *bufio.Scanner, login string) error {
	if !loginRE.MatchString(login) {
		return errors.New("invalid administrator login")
	}
	if !confirm(reader, "Reset password for existing enabled administrator "+login+"? All their existing sessions will be revoked.", "RESET") {
		return errors.New("cancelled")
	}
	return rootCommand("reset-admin", login)
}
func logUnits(scope string) ([]string, error) {
	switch scope {
	case "all":
		return append(append([]string{}, units...), "bluecloude-account@*.service", "bluecloude-home-files@*.service", "bluecloude-mariadb@*.service", "bluecloude-backup.service", "bluecloude-limits-reconcile.service", "bluecloude-root-recovery.service", "hosting-panel-agent.service", "bluecloude-php-account@*.service", "bluecloude-php-preview@*.service"), nil
	case "backup":
		return []string{"bluecloude-account@*.service", "bluecloude-backup.service"}, nil
	case "account":
		return []string{"bluecloude-account@*.service", "bluecloude-home-files@*.service", "bluecloude-limits-reconcile.service", "bluecloude-root-recovery.service"}, nil
	case "php":
		return []string{"bluecloude-php-account@*.service", "bluecloude-php-preview@*.service", "bluecloude-phpmyadmin.service", "bluecloude-phpmyadmin-nginx.service"}, nil
	case "database":
		return []string{"mariadb.service", "bluecloude-mariadb@*.service"}, nil
	case "api":
		return []string{"hosting-panel-api.service", "hosting-panel-agent.service"}, nil
	default:
		return nil, errors.New("logs scope must be all, backup, account, php, database or api")
	}
}
func scopedLogs(scope string) error {
	if _, e := logUnits(scope); e != nil {
		return e
	}
	return rootCommand("logs", scope)
}
func report() error {
	if os.Geteuid() == 0 {
		return errors.New("run report as your regular user")
	}
	home, e := os.UserHomeDir()
	if e != nil {
		return e
	}
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
	defer cancel()
	out, e := exec.CommandContext(ctx, installedCLI, "doctor").CombinedOutput()
	f, err := os.CreateTemp(home, "bluecloude-report-*.txt")
	if err != nil {
		return err
	}
	name := f.Name()
	_, err = f.WriteString("BlueCloude diagnostic report (no raw journal or credentials)\n" + time.Now().UTC().Format(time.RFC3339) + "\n" + string(out))
	closeErr := f.Close()
	if err != nil || closeErr != nil {
		_ = os.Remove(name)
		return errors.New("could not save report")
	}
	fmt.Println("Private report:", name)
	if e != nil {
		return errors.New("doctor reported issues; inspect the saved report")
	}
	return nil
}
func repairServices(reader *bufio.Scanner) error {
	if !confirm(reader, "Start inactive BlueCloude-managed units (not Windows or MariaDB)? Existing active units are not restarted.", "YES") {
		return errors.New("cancelled")
	}
	return rootCommand("repair-services")
}
func recoveryGuidance() {
	fmt.Println("Automatic downgrade is disabled. Preserve the active schema, account data and backups. For a failed deployment, use doctor/logs and the reviewed update/reconcile path. Previous release directories and cold SQLite backups are retained; use an independent VM checkpoint or reviewed recovery procedure. No changes made.")
}
func rootDispatch(args []string) error {
	if os.Geteuid() != 0 || len(args) == 0 {
		return errors.New("root required")
	}
	switch args[0] {
	case "service":
		if len(args) != 3 {
			return errors.New("invalid service request")
		}
		unit, e := serviceUnit(args[1], args[2])
		if e != nil {
			return e
		}
		if e = runInteractive("/", "/usr/bin/systemctl", args[1], unit); e != nil {
			return e
		}
		state, e := bounded("/usr/bin/systemctl", "is-active", unit)
		fmt.Printf("%s: %s\n", unit, state)
		if args[1] == "stop" {
			if state != "inactive" {
				return errors.New("service not inactive")
			}
			return nil
		}
		if e != nil || state != "active" {
			return errors.New("service not active")
		}
		return nil
	case "logs":
		if len(args) != 2 {
			return errors.New("invalid log scope")
		}
		selected, e := logUnits(args[1])
		if e != nil {
			return e
		}
		flags := []string{"-b", "-n", "160", "--no-pager"}
		if args[1] == "backup" {
			flags = append(flags, "--grep=backup|restore|Confined home", "--case-sensitive=no")
		}
		for _, u := range selected {
			flags = append(flags, "-u", u)
		}
		return runInteractive("/", "/usr/bin/journalctl", flags...)
	case "reset-admin":
		if len(args) != 2 || !loginRE.MatchString(args[1]) {
			return errors.New("invalid recovery login")
		}
		if readTrim("/etc/hosting-panel/phase0-installed") != "0.7.0" || readTrim("/opt/hosting-panel/current/build-manifest/schema-version") != "12" {
			return errors.New("active 0.7.0/schema 12 required")
		}
		return runInteractive("/", "/usr/sbin/runuser", "-u", "hosting-panel-api", "--", filepath.Join(filepath.Dir(installedCLI), "panel-admin-bootstrap"), "--state-dir", "/var/lib/hosting-panel", "--recover", args[1])
	case "backup":
		if !validBackupArgs(args[1:]) {
			return errors.New("invalid backup request")
		}
		if readTrim("/etc/hosting-panel/phase0-installed") != "0.7.0" {
			return errors.New("active 0.7.0 required")
		}
		// Fixed helper; its operator mode takes the same global lock as API mutations.
		call := append([]string{"-I", "-B", toolsDir + "manage-backups.py", "--operator"}, args[1:]...)
		e := runInteractive("/", "/usr/bin/env", append([]string{"PATH=/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL=C", "HOME=/root", "/usr/bin/python3"}, call...)...)
		outcome := "success"
		if e != nil {
			outcome = "failure"
		}
		_, _ = bounded("/usr/bin/logger", "-t", "bluecloude-operator", "backup "+args[1]+" account="+args[2]+" "+outcome)
		return e
	case "repair-services":
		if len(args) != 1 {
			return errors.New("invalid repair request")
		}
		commit := readTrim("/opt/hosting-panel/current/build-manifest/git-commit")
		if commit == "" || commit != readTrim("/etc/hosting-panel/hosting-provision-commit") {
			return errors.New("provisioning mismatch; run bluecloude reconcile or update")
		}
		if e := registryState(registry); e != nil {
			return e
		}
		for _, u := range managedUnits {
			if u.alias == "mariadb" {
				continue
			}
			if state, e := bounded("/usr/bin/systemctl", "is-active", u.unit); e == nil && state == "active" {
				continue
			}
			if e := runInteractive("/", "/usr/bin/systemctl", "start", u.unit); e != nil {
				return e
			}
		}
		return doctor()
	case "accounts":
		if len(args) != 1 {
			return errors.New("invalid inventory request")
		}
		return runInteractive("/", "/usr/bin/python3", "-I", "-B", toolsDir+"operator-inventory.py")
	case "uninstall-plan":
		if len(args) != 1 {
			return errors.New("invalid uninstall request")
		}
		fmt.Println("Candidate inventory only; no approval to remove data or services.")
		return runInteractive("/", "/bin/bash", toolsDir+"uninstall.sh", "--dry-run")
	default:
		return errors.New("unsupported root operation")
	}
}
