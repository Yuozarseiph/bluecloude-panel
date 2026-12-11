//go:build linux && phase1_auth

package main

import (
	"bytes"
	"io"
	"strings"
	"testing"
)

func TestPromptRetries(t *testing.T) {
	var output bytes.Buffer
	logins := []string{"!invalid\n", "YouSoF\n"}
	passwords := [][]byte{[]byte("short"), []byte("valid fixture passphrase"), []byte("different fixture passphrase"), []byte("final fixture passphrase"), []byte("final fixture passphrase")}
	originals := append([][]byte(nil), passwords...)
	name, password, err := promptCredentials(&output, func() (string, error) { v := logins[0]; logins = logins[1:]; return v, nil }, func() ([]byte, error) { v := passwords[0]; passwords = passwords[1:]; return v, nil }, "", true)
	if err != nil || name != "yousof" || string(password) != "final fixture passphrase" || len(passwords) != 0 || len(logins) != 0 {
		t.Fatal("retry sequence failed")
	}
	defer clear(password)
	if strings.Count(output.String(), "Administrator username") != 2 || strings.Count(output.String(), "New administrator password") != 3 || strings.Count(output.String(), "Confirm password") != 2 || !strings.Contains(output.String(), "passwords do not match") {
		t.Fatal("unexpected prompt sequence")
	}
	for _, i := range []int{0, 1, 2, 4} {
		if !bytes.Equal(originals[i], make([]byte, len(originals[i]))) {
			t.Fatal("rejected input or confirmation not cleared")
		}
	}
	if !strings.Contains(output.String(), "At least 15 characters; at most 256 UTF-8 bytes") || !strings.Contains(output.String(), "no required character mix") {
		t.Fatal("missing password requirements")
	}
	if strings.Contains(output.String(), "fixture passphrase") {
		t.Fatal("password leaked")
	}
}

func TestPromptReadFailure(t *testing.T) {
	for _, confirm := range []bool{false, true} {
		t.Run(map[bool]string{false: "password", true: "confirmation"}[confirm], func(t *testing.T) {
			first := []byte("valid fixture passphrase")
			partial := []byte("partial secret")
			calls := 0
			_, p, err := promptCredentials(io.Discard, nil, func() ([]byte, error) {
				calls++
				if confirm && calls == 1 {
					return first, nil
				}
				return partial, io.EOF
			}, "admin", false)
			if err == nil || p != nil || !bytes.Equal(partial, make([]byte, len(partial))) || (confirm && !bytes.Equal(first, make([]byte, len(first)))) {
				t.Fatal("read failure not propagated or secret retained")
			}
		})
	}
}

func TestPromptDefaultAndInvalidExplicitLogin(t *testing.T) {
	reads := 0
	read := func() ([]byte, error) { reads++; return []byte("valid fixture passphrase"), nil }
	name, p, err := promptCredentials(io.Discard, func() (string, error) { return "\n", nil }, read, "", true)
	defer clear(p)
	if err != nil || name != "admin" || reads != 2 {
		t.Fatal("default login failed")
	}
	_, _, err = promptCredentials(io.Discard, nil, read, "!invalid", false)
	if err == nil || reads != 2 {
		t.Fatal("invalid explicit login should fail before password prompt")
	}
	_, _, err = promptCredentials(io.Discard, func() (string, error) { return "", io.EOF }, read, "", true)
	if err == nil || reads != 2 {
		t.Fatal("username EOF must fail")
	}
}
