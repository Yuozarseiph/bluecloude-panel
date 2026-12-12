package main

import (
	"bufio"
	"strings"
	"testing"
)

func TestServiceAllowlist(t *testing.T) {
	for _, u := range managedUnits {
		for _, a := range []string{"start", "stop", "restart"} {
			if got, e := serviceUnit(a, u.alias); e != nil || got != u.unit {
				t.Fatal(got, e)
			}
		}
	}
	for _, args := range [][2]string{{"restart", "sshd"}, {"enable", "api"}, {"start", "--system"}, {"stop", "mariadb.service"}} {
		if _, e := serviceUnit(args[0], args[1]); e == nil {
			t.Fatal("accepted", args)
		}
	}
	if e := manageService(bufio.NewScanner(strings.NewReader("NO\n")), []string{"stop", "api"}); e == nil {
		t.Fatal("unconfirmed action")
	}
}
func TestBackupAndRecoveryArguments(t *testing.T) {
	id := "20261212-120000-deadbeef"
	for _, args := range [][]string{{"list", "10"}, {"create", "10"}, {"restore", "10", id}, {"delete", "10", id}} {
		if !validBackupArgs(args) {
			t.Fatal("rejected", args)
		}
	}
	for _, args := range [][]string{{"delete", "0", id}, {"restore", "10", "../x"}, {"create", "--operator"}, {"create", "01"}, {"list", "10", id}, {"scheduled", "10"}, {"restore", "1000000000", id}} {
		if validBackupArgs(args) {
			t.Fatal("accepted", args)
		}
	}
	if e := backupOperation(bufio.NewScanner(strings.NewReader("YES\n")), []string{"delete", "10", id}); e == nil {
		t.Fatal("delete without exact ID")
	}
	if e := resetAdministrator(bufio.NewScanner(strings.NewReader("NO\n")), "admin"); e == nil {
		t.Fatal("reset without confirmation")
	}
	if loginRE.MatchString("--recover") || loginRE.MatchString("غخadmin") {
		t.Fatal("unsafe login accepted")
	}
}
func TestScopedLogs(t *testing.T) {
	for _, s := range []string{"all", "backup", "account", "php", "database", "api"} {
		if u, e := logUnits(s); e != nil || len(u) == 0 {
			t.Fatal(s, e)
		}
	}
	if _, e := logUnits("sshd"); e == nil {
		t.Fatal("unrelated logs")
	}
}
