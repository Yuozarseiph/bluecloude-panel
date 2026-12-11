// Package auth owns identity policy; HTTP authentication is added separately.
package auth

import (
	"bytes"
	"encoding/base64"
	"errors"
	"strings"
	"unicode"
	"unicode/utf8"
)

const (
	MemoryKiB           = 64 * 1024
	Iterations          = 3
	Parallelism         = 2
	SaltBytes           = 16
	DigestBytes         = 32
	MaxPasswordBytes    = 256
	MinPasswordRunes    = 15
	MaxConcurrentHashes = 2
	phcPrefix           = "$argon2id$v=19$m=65536,t=3,p=2$"
)

var (
	ErrInvalidLogin = errors.New("login must contain 3 to 64 ASCII letters, digits, dots, underscores or hyphens and start with a letter or digit")
	ErrWeakPassword = errors.New("password must contain at least 15 characters, at most 256 bytes, and must not be a default password, login name, or contain control characters")
	ErrInvalidHash  = errors.New("unsupported or malformed password hash")
	ErrHashBusy     = errors.New("password hashing capacity exhausted")
)

// NormalizeLogin matches the SQL identity schema. No whitespace is trimmed.
func NormalizeLogin(input string) (string, error) {
	if len(input) < 3 || len(input) > 64 {
		return "", ErrInvalidLogin
	}
	for i := range input {
		c := input[i]
		alnum := c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9'
		if !alnum && (i == 0 || c != '.' && c != '_' && c != '-') {
			return "", ErrInvalidLogin
		}
	}
	return strings.ToLower(input), nil
}

// ValidateNewPassword never normalizes, truncates or retains the password.
// This small default-password check is not a breached-password dictionary.
func ValidateNewPassword(login string, password []byte) error {
	if !validPasswordInput(password) || utf8.RuneCount(password) < MinPasswordRunes || len(bytes.TrimSpace(password)) == 0 || bytes.EqualFold(password, []byte(login)) {
		return ErrWeakPassword
	}
	for _, bad := range []string{"passwordpassword", "administrator123", "adminadminadmin", "changemechangeme", "123456789012345", "1234567890123456", "bluecloudeadmin", "bluecloudepassword"} {
		if bytes.EqualFold(bytes.TrimSpace(password), []byte(bad)) {
			return ErrWeakPassword
		}
	}
	return nil
}

func validPasswordInput(password []byte) bool {
	if len(password) == 0 || len(password) > MaxPasswordBytes || !utf8.Valid(password) {
		return false
	}
	for rest := password; len(rest) > 0; {
		r, n := utf8.DecodeRune(rest)
		if unicode.IsControl(r) {
			return false
		}
		rest = rest[n:]
	}
	return true
}

// Only the explicitly supported PHC profile is accepted. A corrupted database
// cannot choose a larger memory/CPU cost or cause unbounded decoding.
func parseHash(encoded string) (salt, digest []byte, err error) {
	enc := base64.RawStdEncoding.Strict()
	if len(encoded) != len(phcPrefix)+enc.EncodedLen(SaltBytes)+1+enc.EncodedLen(DigestBytes) || !strings.HasPrefix(encoded, phcPrefix) {
		return nil, nil, ErrInvalidHash
	}
	s, d, ok := strings.Cut(strings.TrimPrefix(encoded, phcPrefix), "$")
	if !ok {
		return nil, nil, ErrInvalidHash
	}
	salt, err = enc.DecodeString(s)
	if err != nil || len(salt) != SaltBytes || enc.EncodeToString(salt) != s {
		return nil, nil, ErrInvalidHash
	}
	digest, err = enc.DecodeString(d)
	if err != nil || len(digest) != DigestBytes || enc.EncodeToString(digest) != d {
		return nil, nil, ErrInvalidHash
	}
	return salt, digest, nil
}
