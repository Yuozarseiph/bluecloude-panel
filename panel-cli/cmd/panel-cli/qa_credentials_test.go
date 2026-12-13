package main

import (
	"bytes"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestQACredentialSocketLifecycle(t *testing.T) {
	raw := []byte(`{"login":"qa-admin","password":"synthetic-only"}`)
	var path string
	err := qaServeCredentials(raw, uint32(os.Getuid()), func(p string) error {
		path = p
		for name, mode := range map[string]os.FileMode{p: 0600, filepath.Dir(p): 0700} {
			info, e := os.Stat(name)
			if e != nil || info.Mode().Perm() != mode {
				t.Fatalf("unsafe socket path %s: %v", name, e)
			}
		}
		conn, e := net.Dial("unix", p)
		if e != nil {
			return e
		}
		got, e := io.ReadAll(conn)
		conn.Close()
		if !bytes.Equal(got, raw) {
			t.Error("credential payload changed")
		}
		return e
	})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Dir(path)); !os.IsNotExist(err) {
		t.Fatal("credential socket directory retained")
	}
}

func TestQACredentialSocketRejectsWrongPeer(t *testing.T) {
	err := qaServeCredentials([]byte("synthetic-only"), uint32(os.Getuid())+1, func(p string) error {
		c, e := net.Dial("unix", p)
		if e != nil {
			return e
		}
		defer c.Close()
		raw, e := io.ReadAll(c)
		if len(raw) != 0 {
			t.Error("credential sent to wrong peer")
		}
		return e
	})
	if err == nil {
		t.Fatal("wrong peer accepted")
	}
}

func TestQACredentialSocketRequiresConsumption(t *testing.T) {
	if qaServeCredentials([]byte("synthetic-only"), uint32(os.Getuid()), func(string) error { return nil }) == nil {
		t.Fatal("unconsumed credential reported successful")
	}
}

func TestQAReviewedCredentialCommands(t *testing.T) {
	t.Setenv(qaSocketEnv, "untrusted-inherited-path")
	count := 0
	for _, s := range qaSuites() {
		if !qaNeedsCredentials(s.argv) {
			continue
		}
		count++
		if !s.live {
			t.Fatal("unguarded credential recipient")
		}
		argv, env, uid := qaCredentialCommand(s.argv, "/tmp/private/credentials.sock")
		if strings.Contains(strings.Join(env, " "), "untrusted-inherited-path") {
			t.Fatal("inherited socket not cleared")
		}
		if s.argv[0] == "/usr/bin/sudo" {
			if uid != 0 || argv[2] != "/usr/bin/env" || argv[3] != qaSocketEnv+"=/tmp/private/credentials.sock" {
				t.Fatal(argv)
			}
		} else if uid != uint32(os.Getuid()) || !strings.Contains(strings.Join(env, " "), qaSocketEnv+"=/tmp/private/credentials.sock") {
			t.Fatal("missing user endpoint")
		}
	}
	if count != 11 {
		t.Fatalf("expected 11 credential recipients, got %d", count)
	}
	if qaNeedsCredentials([]string{"/bin/bash", "tests/test-ui.sh"}) {
		t.Fatal("unexpected recipient")
	}
}
