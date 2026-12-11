//go:build linux && phase1_auth

package auth

import (
	"context"
	"crypto/rand"
	"database/sql"
	"errors"
	"time"

	"hosting-panel/panel-api/internal/storage"
)

// Public dummy profile: always deny unknown/disabled users regardless of the
// comparison result. It matches the real cost for well-formed passwords.
const dummyHash = phcPrefix + "AAECAwQFBgcICQoLDA0ODw$LhXvu8l8QsJzLCeW7GIAQydlmydOi1EvQFEJnhVj7Wo"

// LoginService must be constructed once per API process. No HTTP routes or
// cookie handling are exposed by this development-only layer.
type LoginService struct {
	store   *storage.Store
	limiter *LoginLimiter
}

func NewLoginService(s *storage.Store) *LoginService {
	return &LoginService{store: s, limiter: NewLoginLimiter()}
}

func (s *LoginService) Login(ctx context.Context, login string, password []byte) (string, error) {
	if !s.limiter.Allow(login) {
		return "", ErrLoginThrottled
	}
	normalized, nerr := NormalizeLogin(login)
	c, err := s.store.EnabledCredential(ctx, normalized)
	found := nerr == nil && err == nil
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return "", err
	}
	hash := dummyHash
	if found {
		hash = c.PasswordHash
	}
	match, err := VerifyPassword(ctx, password, hash)
	if err != nil {
		return "", err
	}
	if !found || !match {
		if err = s.store.AuditLoginFailure(ctx, time.Now()); err != nil {
			return "", err
		}
		return "", ErrLoginDenied
	}
	token, digest, err := NewSessionToken()
	if err != nil {
		return "", err
	}
	var csrf [32]byte
	if _, err = rand.Read(csrf[:]); err != nil {
		return "", err
	}
	err = s.store.IssueSession(ctx, c, digest, csrf, time.Now())
	if errors.Is(err, storage.ErrSessionInvalid) {
		return "", ErrLoginDenied
	}
	if err != nil {
		return "", err
	}
	return token, nil
}

func (s *LoginService) Resolve(ctx context.Context, token string) (storage.Session, error) {
	digest, err := SessionDigest(token)
	if err != nil {
		return storage.Session{}, storage.ErrSessionInvalid
	}
	return s.store.ResolveSession(ctx, digest, time.Now())
}

func (s *LoginService) Logout(ctx context.Context, token string) error {
	digest, err := SessionDigest(token)
	if err != nil {
		return storage.ErrSessionInvalid
	}
	return s.store.RevokeSession(ctx, digest, time.Now())
}
