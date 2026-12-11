package api

import (
	"context"
	"crypto/subtle"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"log"
	"mime"
	"net/http"
	"strings"

	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
)

const sessionCookie = "__Host-bluecloude_session"

// Identity is the authentication boundary. Construct one service per process.
type Identity interface {
	Login(context.Context, string, []byte) (string, error)
	Resolve(context.Context, string) (storage.Session, error)
	Logout(context.Context, string) error
}

// NewAuthenticated is the Phase 1 HTTP handler. The existing Phase 0 entry
// point deliberately does not call it until deployment is implemented.
type Management interface {
	ServeManagement(http.ResponseWriter, *http.Request, storage.Session, string) bool
}

func NewAuthenticated(p Pinger, assets fs.FS, logger *log.Logger, identity Identity, extensions ...Management) http.Handler {
	return NewAuthenticatedForHost(p, assets, logger, identity, PanelHost{}, extensions...)
}
func NewAuthenticatedForHost(p Pinger, assets fs.FS, logger *log.Logger, identity Identity, host PanelHost, extensions ...Management) http.Handler {
	if identity == nil {
		panic("authentication service required")
	}
	base := NewForHost(p, assets, logger, host)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.HasPrefix(r.URL.Path, "/api/") && r.URL.Path != "/api" {
			base.ServeHTTP(w, r)
			return
		}
		h := w.Header()
		h.Set("Cache-Control", "no-store")
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
		if r.TLS == nil || !host.Allows(r.Host) || r.Header.Get("Sec-Fetch-Site") == "cross-site" || r.Header.Get("Sec-Fetch-Site") == "same-site" || r.Header.Get("Sec-Fetch-Dest") == "iframe" {
			authStatus(w, 403, "forbidden")
			return
		}
		if r.URL.Path == "/api/v1/health" {
			base.ServeHTTP(w, r)
			return
		}
		if r.URL.Path == "/api/v1/auth/login" {
			if !requireMethod(w, r, http.MethodPost) || !mutationOrigin(w, r) {
				return
			}
			var input *struct {
				Login    string `json:"login"`
				Password string `json:"password"`
			}
			if !readJSON(w, r, &input) {
				return
			}
			if input == nil {
				authStatus(w, 400, "invalid_request")
				return
			}
			password := []byte(input.Password)
			input.Password = ""
			defer clear(password)
			token, err := identity.Login(r.Context(), input.Login, password)
			if err != nil {
				identityError(w, err)
				return
			}
			if old, ok := requestToken(r); ok && old != token {
				if err = identity.Logout(r.Context(), old); err != nil {
					// No new bearer is returned if rotation could not be completed.
					_ = identity.Logout(r.Context(), token)
					identityError(w, err)
					return
				}
			}
			http.SetCookie(w, &http.Cookie{Name: sessionCookie, Value: token, Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteLaxMode, MaxAge: int(storage.SessionAbsolute.Seconds())})
			authStatus(w, 200, "ok")
			return
		}
		token, ok := requestToken(r)
		if !ok {
			authStatus(w, 401, "unauthenticated")
			return
		}
		session, err := identity.Resolve(r.Context(), token)
		if err != nil {
			identityError(w, err)
			return
		}
		switch r.URL.Path {
		case "/api/v1/auth/session":
			if !requireMethod(w, r, http.MethodGet) {
				return
			}
			send(w, 200, map[string]any{"user_id": session.UserID, "login": session.Login, "role": session.Role, "permissions": session.Permissions, "csrf_token": base64.RawURLEncoding.EncodeToString(session.CSRF[:]), "idle_expires_at": session.IdleExpiresAt, "absolute_expires_at": session.AbsoluteExpiresAt})
		case "/api/v1/auth/logout":
			if !requireMethod(w, r, http.MethodPost) || !mutationOrigin(w, r) {
				return
			}
			supplied := r.Header.Values("X-CSRF-Token")
			expected := base64.RawURLEncoding.EncodeToString(session.CSRF[:])
			if len(supplied) != 1 || subtle.ConstantTimeCompare([]byte(supplied[0]), []byte(expected)) != 1 {
				authStatus(w, 403, "forbidden")
				return
			}
			var input *struct{}
			if !readJSON(w, r, &input) {
				return
			}
			if input == nil {
				authStatus(w, 400, "invalid_request")
				return
			}
			if err := identity.Logout(r.Context(), token); err != nil {
				identityError(w, err)
				return
			}
			http.SetCookie(w, &http.Cookie{Name: sessionCookie, Value: "", Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteLaxMode, MaxAge: -1})
			authStatus(w, 200, "ok")
		case "/api/v1/agent/ping":
			if session.Role != "admin" {
				authStatus(w, 403, "forbidden")
				return
			}
			base.ServeHTTP(w, r)
		default:
			for _, extension := range extensions {
				if extension.ServeManagement(w, r, session, token) {
					return
				}
			}
			authStatus(w, 404, "not_found")
		}
	})
}

func authStatus(w http.ResponseWriter, code int, status string) {
	send(w, code, map[string]string{"status": status})
}
func requireMethod(w http.ResponseWriter, r *http.Request, method string) bool {
	if r.Method == method {
		return true
	}
	w.Header().Set("Allow", method)
	authStatus(w, 405, "method_not_allowed")
	return false
}
func mutationOrigin(w http.ResponseWriter, r *http.Request) bool {
	origins := r.Header.Values("Origin")
	if len(origins) != 1 || origins[0] != "https://"+r.Host {
		authStatus(w, 403, "forbidden")
		return false
	}
	return true
}
func readJSON(w http.ResponseWriter, r *http.Request, dst any) bool {
	ct, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || ct != "application/json" {
		authStatus(w, 415, "unsupported_media_type")
		return false
	}
	r.Body = http.MaxBytesReader(w, r.Body, 4096)
	d := json.NewDecoder(r.Body)
	d.DisallowUnknownFields()
	if err = d.Decode(dst); err == nil {
		var extra any
		err = d.Decode(&extra)
		if err == io.EOF {
			return true
		}
		if err == nil {
			err = errors.New("trailing JSON")
		}
	}
	var tooLarge *http.MaxBytesError
	if errors.As(err, &tooLarge) {
		authStatus(w, 413, "request_too_large")
	} else {
		authStatus(w, 400, "invalid_request")
	}
	return false
}
func requestToken(r *http.Request) (string, bool) {
	var token string
	n := 0
	for _, c := range r.Cookies() {
		if c.Name == sessionCookie {
			token = c.Value
			n++
		}
	}
	if n != 1 {
		return "", false
	}
	_, err := auth.SessionDigest(token)
	return token, err == nil
}
func identityError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, auth.ErrLoginDenied):
		authStatus(w, 401, "invalid_credentials")
	case errors.Is(err, storage.ErrSessionInvalid):
		authStatus(w, 401, "unauthenticated")
	case errors.Is(err, auth.ErrLoginThrottled), errors.Is(err, auth.ErrHashBusy), errors.Is(err, storage.ErrSessionLimit):
		w.Header().Set("Retry-After", "60")
		authStatus(w, 429, "rate_limited")
	default:
		authStatus(w, 503, "unavailable")
	}
}
