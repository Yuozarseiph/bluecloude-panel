package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const qaSocketEnv = "BLUECLOUDE_QA_SOCKET"

// Exact reviewed live entry points only; do not send credentials to build tools,
// arbitrary tests, package installation, or unrelated privileged commands.
func qaNeedsCredentials(argv []string) bool {
	for _, arg := range argv {
		switch arg {
		case "tests/test-auth-live.sh", "tests/test-native-domains-live.py", "tests/test-mariadb-recovery-live.py", "tests/test-backups-live.py", "tests/test-gate3-account-lifecycle-live.py", "tests/test-gate4-home-files-live.py", "tests/test-gate5-dynamic-php-live.py", "tests/test-hosting-batch-live.py", "tests/test-gate6-wordpress-live.py", "tests/test-active-hosting-root.py", "tests/test-kernel-storage-quota-live.py":
			return true
		}
	}
	return false
}

func qaCleanEnv() []string {
	var result []string
	for _, s := range os.Environ() {
		if !strings.HasPrefix(s, qaSocketEnv+"=") {
			result = append(result, s)
		}
	}
	return result
}

func qaPrompt(root string) ([]byte, error) {
	cmd := exec.Command("/usr/bin/python3", "-I", "-B", "tests/qa_credentials.py", "--prompt")
	cmd.Dir, cmd.Stdin, cmd.Stderr, cmd.Env = root, os.Stdin, os.Stderr, qaCleanEnv()
	raw, err := cmd.Output() // credential bytes never go through the report writer
	if err != nil || len(raw) == 0 || len(raw) > 8192 || !json.Valid(raw) {
		clear(raw)
		return nil, errors.New("shared administrator verification failed; rerun QA with valid credentials")
	}
	return raw, nil
}

func qaPeerUID(conn *net.UnixConn) (uint32, error) {
	raw, err := conn.SyscallConn()
	if err != nil {
		return 0, err
	}
	var peer *syscall.Ucred
	var sockErr error
	err = raw.Control(func(fd uintptr) {
		peer, sockErr = syscall.GetsockoptUcred(int(fd), syscall.SOL_SOCKET, syscall.SO_PEERCRED)
	})
	if err != nil {
		return 0, err
	}
	if sockErr != nil {
		return 0, sockErr
	}
	return peer.Uid, nil
}

// The private directory contains only a socket inode, never credential bytes.
// A fresh one-shot endpoint per suite prevents accidental reuse by later tests.
func qaServeCredentials(raw []byte, uid uint32, run func(string) error) error {
	dir, err := os.MkdirTemp("/tmp", "bc-qa-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)
	path := filepath.Join(dir, "credentials.sock")
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: path, Net: "unix"})
	if err != nil {
		return err
	}
	defer listener.Close()
	if err = os.Chmod(path, 0600); err != nil {
		return err
	}
	delivered := make(chan error, 1)
	go func() {
		conn, e := listener.AcceptUnix()
		if e != nil {
			delivered <- e
			return
		}
		_ = listener.Close() // unlink the endpoint immediately after the single connection
		defer conn.Close()
		peer, e := qaPeerUID(conn)
		if e != nil || peer != uid {
			delivered <- errors.New("unexpected QA credential consumer")
			return
		}
		_ = conn.SetWriteDeadline(time.Now().Add(10 * time.Second))
		n, e := conn.Write(raw)
		if e == nil && n != len(raw) {
			e = errors.New("short credential transfer")
		}
		delivered <- e
	}()
	runErr := run(path)
	_ = listener.Close()
	sendErr := <-delivered
	if runErr != nil {
		return runErr
	}
	if sendErr != nil {
		return fmt.Errorf("QA credential transfer did not complete: %w", sendErr)
	}
	return nil
}

// sudo sees only the socket pathname, never a password in arguments, environment
// or stdin. The original terminal remains available for sudo and dependency prompts.
func qaCredentialCommand(argv []string, path string) ([]string, []string, uint32) {
	env := qaCleanEnv()
	if len(argv) >= 3 && argv[0] == "/usr/bin/sudo" && argv[1] == "--" {
		args := append([]string{argv[0], argv[1], "/usr/bin/env", qaSocketEnv + "=" + path}, argv[2:]...)
		return args, env, 0
	}
	return argv, append(env, qaSocketEnv+"="+path), uint32(os.Getuid())
}
