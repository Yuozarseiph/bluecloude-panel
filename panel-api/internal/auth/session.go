package auth

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
)

var (
	ErrInvalidToken   = errors.New("invalid session token")
	ErrLoginDenied    = errors.New("invalid credentials")
	ErrLoginThrottled = errors.New("login temporarily rate limited")
)

const tokenBytes = 32

// NewSessionToken returns an opaque canonical base64url bearer and its digest.
// Only the digest may be persisted; never log the bearer.
func NewSessionToken() (string, [32]byte, error) {
	var raw [tokenBytes]byte
	if _, err := rand.Read(raw[:]); err != nil {
		return "", [32]byte{}, err
	}
	defer clear(raw[:])
	return base64.RawURLEncoding.EncodeToString(raw[:]), sha256.Sum256(raw[:]), nil
}

func SessionDigest(token string) ([32]byte, error) {
	enc := base64.RawURLEncoding.Strict()
	if len(token) != enc.EncodedLen(tokenBytes) {
		return [32]byte{}, ErrInvalidToken
	}
	raw, err := enc.DecodeString(token)
	if err != nil || len(raw) != tokenBytes || enc.EncodeToString(raw) != token {
		return [32]byte{}, ErrInvalidToken
	}
	defer clear(raw)
	return sha256.Sum256(raw), nil
}
