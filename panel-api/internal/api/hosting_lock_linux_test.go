package api

import (
	"errors"
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func TestHostingTransferLock(t *testing.T) {
	if os.Geteuid() != 0 {
		t.Skip("root-owned fixture required")
	}
	path := filepath.Join(t.TempDir(), "hosting.lock")
	if e := os.WriteFile(path, nil, 0644); e != nil {
		t.Fatal(e)
	}
	a, e := lockHostingTransfer(path)
	if e != nil {
		t.Fatal(e)
	}
	if b, e := lockHostingTransfer(path); !errors.Is(e, syscall.EWOULDBLOCK) {
		if b != nil {
			b.Close()
		}
		t.Fatal(e)
	}
	a.Close()
	b, e := lockHostingTransfer(path)
	if e != nil {
		t.Fatal(e)
	}
	b.Close()
	symlink := path + ".link"
	if e = os.Symlink(path, symlink); e != nil {
		t.Fatal(e)
	}
	if b, e = lockHostingTransfer(symlink); e == nil {
		b.Close()
		t.Fatal("accepted symlink")
	}
	if e = os.Chmod(path, 0666); e != nil {
		t.Fatal(e)
	}
	if b, e = lockHostingTransfer(path); e == nil {
		b.Close()
		t.Fatal("accepted writable lock")
	}
}
