//go:build linux && phase1_auth

// Local first-administrator bootstrap command.
package main

import (
	"bufio"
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
	ensure := flags.Bool("ensure", false, "interactively create an admin only if no users exist")
	recoverLogin := flags.String("recover", "", "reset an existing enabled administrator password locally")
	stateDir := flags.String("state-dir", "", "absolute private state directory")
	if err := flags.Parse(os.Args[1:]); err != nil || flags.NArg() != 0 || *stateDir == "" || (*ensure && (*login != "" || *recoverLogin != "")) || (!*ensure && ((*login == "") == (*recoverLogin == ""))) {
		return errors.New("usage: panel-admin-bootstrap --state-dir /absolute/private/directory (--login admin | --ensure | --recover admin) (interactive terminal required)")
	}
	if !term.IsTerminal(int(os.Stdin.Fd())) {
		return errors.New("interactive terminal required; passwords are never accepted from arguments, environment or a pipe")
	}
	// Use the inherited terminal descriptor. The service identity need not
	// be able to reopen the SSH user's /dev/tty after runuser.
	tty := os.Stderr
	fd := int(os.Stdin.Fd())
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
	if *ensure {
		ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
		s, err := storage.Open(ctx, *stateDir)
		if err != nil {
			cancel()
			return err
		}
		users, admins, err := s.BootstrapState(ctx)
		s.Close()
		cancel()
		if err != nil {
			return err
		}
		if admins > 0 {
			fmt.Println("Existing enabled administrator retained.")
			return nil
		}
		if users > 0 {
			return errors.New("users exist but no enabled administrator; explicit recovery required")
		}
	}
	if *recoverLogin != "" {
		*login = *recoverLogin
		fmt.Fprintln(tty, "Local administrator recovery: existing enabled admin only; all existing sessions will be revoked.")
	}
	reader := bufio.NewReader(os.Stdin)
	name, password, err := promptCredentials(tty, func() (string, error) {
		return reader.ReadString('\n')
	}, func() ([]byte, error) {
		return term.ReadPassword(fd)
	}, *login, *ensure)
	if err != nil {
		return err
	}
	defer clear(password)
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	openState := storage.Open
	if *recoverLogin != "" {
		openState = storage.OpenCurrent
	}
	s, err := openState(ctx, *stateDir)
	if err != nil {
		return fmt.Errorf("open private state: %w", err)
	}
	defer s.Close()
	if *recoverLogin != "" {
		hash, err := auth.HashPassword(ctx, name, password)
		clear(password)
		if err != nil {
			return err
		}
		id, err := s.RecoverAdministrator(ctx, name, hash, time.Now())
		if err != nil {
			return err
		}
		fmt.Printf("Administrator password reset (ID %d). Existing sessions revoked.\n", id)
		return nil
	}
	id, err := auth.BootstrapAdmin(ctx, s, name, password)
	clear(password)
	if err != nil {
		return err
	}
	fmt.Printf("Initial administrator created (ID %d).\n", id)
	return nil
}
