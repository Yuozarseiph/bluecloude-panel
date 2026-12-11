//go:build linux && phase1_auth

package auth

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"errors"

	"golang.org/x/crypto/argon2"
	"hosting-panel/panel-api/internal/storage"
)

// One process-wide limiter; constructing another caller cannot bypass it.
// HTTP rate limiting (including unknown users) is a separate future layer.
var hashSlots = make(chan struct{}, MaxConcurrentHashes)

func acquire(ctx context.Context) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	select {
	case hashSlots <- struct{}{}:
		return nil
	default:
		return ErrHashBusy
	}
}
func release() { <-hashSlots }

// HashPassword accepts only new passwords that satisfy the identity policy.
func HashPassword(ctx context.Context, login string, password []byte) (string, error) {
	normalized, err := NormalizeLogin(login)
	if err != nil {
		return "", err
	}
	if err := ValidateNewPassword(normalized, password); err != nil {
		return "", err
	}
	if err := acquire(ctx); err != nil {
		return "", err
	}
	defer release()
	salt := make([]byte, SaltBytes)
	if _, err := rand.Read(salt); err != nil {
		return "", errors.New("password salt generation failed")
	}
	digest := argon2.IDKey(password, salt, Iterations, MemoryKiB, Parallelism, DigestBytes)
	defer clear(digest)
	if err := ctx.Err(); err != nil {
		return "", err
	}
	enc := base64.RawStdEncoding
	return phcPrefix + enc.EncodeToString(salt) + "$" + enc.EncodeToString(digest), nil
}

// VerifyPassword never allocates according to untrusted PHC parameters. Once
// Argon2 starts it runs to completion; cancellation does not release its slot
// prematurely. Callers must map errors to generic authentication responses.
func VerifyPassword(ctx context.Context, password []byte, encoded string) (bool, error) {
	salt, want, err := parseHash(encoded)
	if err != nil {
		return false, err
	}
	defer clear(want)
	if !validPasswordInput(password) {
		return false, nil
	}
	if err := acquire(ctx); err != nil {
		return false, err
	}
	defer release()
	got := argon2.IDKey(password, salt, Iterations, MemoryKiB, Parallelism, DigestBytes)
	defer clear(got)
	if err := ctx.Err(); err != nil {
		return false, err
	}
	return subtle.ConstantTimeCompare(got, want) == 1, nil
}

// BootstrapAdmin is a local-only operation. No HTTP endpoint calls it.
func BootstrapAdmin(ctx context.Context, s *storage.Store, login string, password []byte) (int64, error) {
	normalized, err := NormalizeLogin(login)
	if err != nil {
		return 0, err
	}
	hash, err := HashPassword(ctx, normalized, password)
	if err != nil {
		return 0, err
	}
	return s.CreateInitialAdmin(ctx, normalized, hash)
}
