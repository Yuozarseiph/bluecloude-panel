package auth

import (
	"sync"
	"time"
)

const (
	globalBurst     = 10
	globalRefill    = 2 * time.Second // 30 attempts/minute sustained
	accountAttempts = 5
	accountWindow   = 5 * time.Minute
	maxAccounts     = 4096
)

type attemptWindow struct {
	start time.Time
	count int
}

// LoginLimiter is one shared, process-local admission controller. Use a single
// instance per API process; never key it by untrusted forwarding headers.
// All attempts consume quota, including valid ones. Restart clears quotas.
type LoginLimiter struct {
	mu       sync.Mutex
	tokens   int
	refill   time.Time
	accounts map[string]attemptWindow
}

func NewLoginLimiter() *LoginLimiter {
	return &LoginLimiter{tokens: globalBurst, accounts: make(map[string]attemptWindow)}
}

func (l *LoginLimiter) Allow(login string) bool { return l.allowAt(login, time.Now()) }

func (l *LoginLimiter) allowAt(login string, now time.Time) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.refill.IsZero() {
		l.refill = now
	}
	if now.Before(l.refill) {
		return false
	}
	if n := int64(now.Sub(l.refill) / globalRefill); n > 0 {
		if n >= int64(globalBurst-l.tokens) {
			l.tokens = globalBurst
			l.refill = now
		} else {
			l.tokens += int(n)
			l.refill = l.refill.Add(time.Duration(n) * globalRefill)
		}
	}
	if l.tokens == 0 {
		return false
	}
	l.tokens--
	key, err := NormalizeLogin(login)
	if err != nil {
		key = ""
	} // one shared bucket for malformed names
	w, exists := l.accounts[key]
	if exists && now.Before(w.start) {
		return false
	}
	if !exists && len(l.accounts) >= maxAccounts {
		for k, v := range l.accounts {
			if now.Sub(v.start) >= accountWindow {
				delete(l.accounts, k)
			}
		}
		if len(l.accounts) >= maxAccounts {
			return false
		}
	}
	if !exists || now.Sub(w.start) >= accountWindow {
		w = attemptWindow{start: now}
	}
	if w.count >= accountAttempts {
		return false
	}
	w.count++
	l.accounts[key] = w
	return true
}
