//go:build linux && phase1_auth

package main

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"strings"

	"hosting-panel/panel-api/internal/auth"
)

// Retry only user-correctable input errors; I/O and storage failures remain fatal.
func promptCredentials(tty io.Writer, readLogin func() (string, error), readPassword func() ([]byte, error), login string, interactiveLogin bool) (string, []byte, error) {
	var name string
	if interactiveLogin {
		fmt.Fprintln(tty, "Username requirements: 3-64 ASCII letters, digits, dots, underscores or hyphens; start with a letter or digit.")
		for {
			fmt.Fprint(tty, "Administrator username [admin]: ")
			line, err := readLogin()
			if err != nil {
				return "", nil, errors.New("cannot read administrator username")
			}
			login = strings.TrimSpace(line)
			if login == "" {
				login = "admin"
			}
			name, err = auth.NormalizeLogin(login)
			if err == nil {
				break
			}
			fmt.Fprintf(tty, "ERROR: %s. Please try again.\n", err)
		}
	} else {
		var err error
		name, err = auth.NormalizeLogin(login)
		if err != nil {
			return "", nil, err
		}
	}
	fmt.Fprintf(tty, "\nPassword requirements:\n  - At least %d characters; at most %d UTF-8 bytes.\n  - Letters, numbers, symbols and spaces are allowed; no required character mix.\n  - No control characters, all-whitespace passwords, known default passwords or your username.\n  - Use a unique passphrase or a password manager. Input is hidden.\n  - Press Ctrl+C to cancel setup.\n\n", auth.MinPasswordRunes, auth.MaxPasswordBytes)
	for {
		fmt.Fprint(tty, "New administrator password: ")
		password, err := readPassword()
		fmt.Fprintln(tty)
		if err != nil {
			clear(password)
			return "", nil, errors.New("cannot read password")
		}
		if err := auth.ValidateNewPassword(name, password); err != nil {
			clear(password)
			fmt.Fprintf(tty, "ERROR: %s. Please try again.\n", err)
			continue
		}
		fmt.Fprint(tty, "Confirm password: ")
		confirm, err := readPassword()
		fmt.Fprintln(tty)
		if err != nil {
			clear(password)
			clear(confirm)
			return "", nil, errors.New("cannot read password confirmation")
		}
		match := bytes.Equal(password, confirm)
		clear(confirm)
		if !match {
			clear(password)
			fmt.Fprintln(tty, "ERROR: passwords do not match. Please enter the password again.")
			continue
		}
		return name, password, nil
	}
}
