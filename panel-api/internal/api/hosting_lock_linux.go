package api

import (
	"errors"
	"os"
	"syscall"
)

// The root helper uses this exact inode with flock(LOCK_EX). Never create a
// missing lock, follow a symlink or accept an untrusted writable lock file.
func lockHostingTransfer(path string) (*os.File, error) {
	fd, e := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_CLOEXEC|syscall.O_NONBLOCK, 0)
	if e != nil {
		return nil, e
	}
	f := os.NewFile(uintptr(fd), path)
	var st syscall.Stat_t
	if e = syscall.Fstat(fd, &st); e != nil {
		f.Close()
		return nil, e
	}
	if st.Uid != 0 || st.Mode&syscall.S_IFMT != syscall.S_IFREG || st.Nlink != 1 || st.Mode&022 != 0 {
		f.Close()
		return nil, errors.New("unsafe hosting lock")
	}
	if e = syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB); e != nil {
		f.Close()
		return nil, e
	}
	return f, nil
}
