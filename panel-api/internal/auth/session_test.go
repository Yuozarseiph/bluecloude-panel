package auth

import (
	"encoding/base64"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestSessionTokenRoundTrip(t *testing.T) {
	a, d, err := NewSessionToken()
	if err != nil {
		t.Fatal(err)
	}
	b, e, err := NewSessionToken()
	if err != nil {
		t.Fatal(err)
	}
	if len(a) != 43 || a == b || d == e {
		t.Fatal("token shape or uniqueness")
	}
	got, err := SessionDigest(a)
	if err != nil || got != d {
		t.Fatal("digest mismatch")
	}
	// With 32 bytes the last base64 character has two unused bits.
	raw := base64.RawURLEncoding.EncodeToString(make([]byte, 32))
	for _, bad := range []string{"", a + "=", a[:42], a[:42] + "\n", strings.Repeat("+", 43), raw[:42] + "B", strings.Repeat("A", 10000)} {
		if _, err := SessionDigest(bad); err == nil {
			t.Fatal("accepted malformed token")
		}
	}
}
func TestLimiterAccountsAndRefill(t *testing.T) {
	l := NewLoginLimiter()
	now := time.Unix(1000, 0)
	for i := 0; i < 5; i++ {
		if !l.allowAt("AdMin", now) {
			t.Fatal("early account denial")
		}
	}
	if l.allowAt("admin", now) {
		t.Fatal("case bypass")
	}
	for i := 0; i < 4; i++ {
		if !l.allowAt("other", now) {
			t.Fatal("early global denial")
		}
	}
	if l.allowAt("third", now) {
		t.Fatal("global burst exceeded")
	}
	if !l.allowAt("third", now.Add(2*time.Second)) {
		t.Fatal("refill failed")
	}
	if l.allowAt("ADMIN", now.Add(4*time.Minute)) {
		t.Fatal("account window bypass")
	}
	if !l.allowAt("admin", now.Add(5*time.Minute)) {
		t.Fatal("account window not reset")
	}
	if l.allowAt("third", now) {
		t.Fatal("clock regression")
	}
}
func TestLimiterMalformedAndCapacity(t *testing.T) {
	l := NewLoginLimiter()
	now := time.Unix(1000, 0)
	for i := 0; i < 5; i++ {
		if !l.allowAt(strings.Repeat("!", i+1), now) {
			t.Fatal("early malformed denial")
		}
	}
	if l.allowAt(" bad", now) {
		t.Fatal("malformed bucket bypass")
	}
	// Inject a full map to exercise fail-closed capacity and expiry reclamation.
	l = NewLoginLimiter()
	for i := 0; i < maxAccounts; i++ {
		l.accounts[time.Unix(int64(i), 0).String()] = attemptWindow{now, 1}
	}
	if l.allowAt("new-user", now) {
		t.Fatal("capacity bypass")
	}
	if !l.allowAt("new-user", now.Add(accountWindow)) {
		t.Fatal("expired bucket not reclaimed")
	}
	if len(l.accounts) != 1 {
		t.Fatal("map reclamation failed")
	}
}
func TestLimiterConcurrent(t *testing.T) {
	l := NewLoginLimiter()
	now := time.Unix(1000, 0)
	var allowed atomic.Int32
	var wg sync.WaitGroup
	for i := 0; i < 100; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if l.allowAt("admin", now) {
				allowed.Add(1)
			}
		}()
	}
	wg.Wait()
	if allowed.Load() != 5 {
		t.Fatalf("allowed %d", allowed.Load())
	}
}
