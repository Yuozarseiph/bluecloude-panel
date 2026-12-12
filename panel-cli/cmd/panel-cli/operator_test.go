package main

import (
	"bufio"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestConfirmation(t *testing.T) {
	for _, tc := range []struct {
		input string
		want  bool
	}{{"DEV\n", true}, {"dev\n", false}, {"\n", false}, {"", false}, {"DEV; command\n", false}} {
		if got := confirm(bufio.NewScanner(strings.NewReader(tc.input)), "test", "DEV"); got != tc.want {
			t.Fatalf("%q: %v", tc.input, got)
		}
	}
}
func TestRegistryRejectsUnsafePaths(t *testing.T) {
	root := t.TempDir()
	missing := filepath.Join(root, "missing")
	if registryState(missing) == nil {
		t.Fatal("missing accepted")
	}
	wide := filepath.Join(root, "wide")
	if e := os.Mkdir(wide, 0755); e != nil {
		t.Fatal(e)
	}
	if registryState(wide) == nil {
		t.Fatal("wide accepted")
	}
	file := filepath.Join(root, "file")
	if e := os.WriteFile(file, []byte("data"), 0700); e != nil {
		t.Fatal(e)
	}
	if registryState(file) == nil {
		t.Fatal("file accepted")
	}
	link := filepath.Join(root, "link")
	if e := os.Symlink(wide, link); e != nil {
		t.Fatal(e)
	}
	if registryState(link) == nil {
		t.Fatal("symlink accepted")
	}
	private := filepath.Join(root, "private")
	if e := os.Mkdir(private, 0700); e != nil {
		t.Fatal(e)
	}
	if got := registryState(private); (got == nil) != (os.Geteuid() == 0 && os.Getegid() == 0) {
		t.Fatalf("wrong registry result: %v", got)
	}
}
func TestRejectUnknownOperations(t *testing.T) {
	for _, args := range [][]string{{"exec", "id"}, {"test", "live", "extra"}, {"repair", "/tmp/file"}, {"logs", "unrelated.service"}, {"unknown"}} {
		if dispatch(args) == nil {
			t.Fatalf("accepted %v", args)
		}
	}
}
