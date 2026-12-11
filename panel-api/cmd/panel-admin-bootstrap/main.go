//go:build linux && phase1_auth

// Development-only local bootstrap command. Not installed by Phase 0.
package main

import (
	"bytes"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
	"time"

	"golang.org/x/term"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	_ "modernc.org/sqlite"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "ERROR:", err)
		os.Exit(1)
	}
}
func run() error {
	if os.Geteuid() == 0 {
		return errors.New("run as the owner of the private state directory, not root")
	}
	flags := flag.NewFlagSet("panel-admin-bootstrap", flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	login := flags.String("login", "", "administrator login")
	stateDir := flags.String("state-dir", "", "absolute private development state directory")
	if err := flags.Parse(os.Args[1:]); err != nil || flags.NArg() != 0 || *stateDir == "" || *login == "" {
		return errors.New("usage: panel-admin-bootstrap --state-dir /absolute/private/directory --login admin (interactive terminal required)")
	}
	name, err := auth.NormalizeLogin(*login)
	if err != nil {
		return err
	}
	if !term.IsTerminal(int(os.Stdin.Fd())) {
		return errors.New("interactive terminal required; passwords are never accepted from arguments, environment or a pipe")
	}
	tty, err := os.OpenFile("/dev/tty", os.O_RDWR, 0)
	if err != nil {
		return errors.New("cannot open controlling terminal")
	}
	defer tty.Close()
	fd := int(tty.Fd())
	original, err := term.GetState(fd)
	if err != nil {
		return errors.New("cannot read terminal settings")
	}
	defer term.Restore(fd, original)
	signals := make(chan os.Signal, 1)
	signal.Notify(signals, os.Interrupt, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(signals)
	done := make(chan struct{})
	defer close(done)
	go func() {
		select {
		case <-signals:
			_ = term.Restore(fd, original)
			fmt.Fprintln(tty)
			os.Exit(130)
		case <-done:
		}
	}()
	fmt.Fprint(tty, "New administrator password: ")
	password, err := term.ReadPassword(fd)
	fmt.Fprintln(tty)
	defer clear(password)
	if err != nil {
		return errors.New("cannot read password")
	}
	if err := auth.ValidateNewPassword(name, password); err != nil {
		return err
	}
	fmt.Fprint(tty, "Confirm password: ")
	confirm, err := term.ReadPassword(fd)
	fmt.Fprintln(tty)
	defer clear(confirm)
	if err != nil {
		return errors.New("cannot read password confirmation")
	}
	if !bytes.Equal(password, confirm) {
		return errors.New("passwords do not match")
	}
	clear(confirm)
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	s, err := storage.Open(ctx, *stateDir)
	if err != nil {
		return fmt.Errorf("open private state: %w", err)
	}
	defer s.Close()
	id, err := auth.BootstrapAdmin(ctx, s, name, password)
	clear(password)
	if err != nil {
		return err
	}
	fmt.Printf("Initial administrator created (ID %d).\n", id)
	return nil
}
