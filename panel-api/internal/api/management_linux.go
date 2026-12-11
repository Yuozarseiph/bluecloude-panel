//go:build linux && phase1_auth

package api

import (
	"crypto/subtle"
	"encoding/base64"
	"errors"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	"net/http"
	"strconv"
	"time"
)

type Manager struct {
	store         *storage.Store
	passwordLimit *auth.LoginLimiter
	metricsSlots  chan struct{}
	siteSlots     chan struct{}
	stateDir      string
	panelDomain   string
}

func NewManager(s *storage.Store, stateDir string) *Manager {
	return NewManagerForDomain(s, stateDir, "")
}
func NewManagerForDomain(s *storage.Store, stateDir, domain string) *Manager {
	return &Manager{panelDomain: domain, store: s, passwordLimit: auth.NewLoginLimiter(), metricsSlots: make(chan struct{}, 2), siteSlots: make(chan struct{}, 1), stateDir: stateDir}
}
func managementError(w http.ResponseWriter, e error) {
	switch {
	case errors.Is(e, storage.ErrForbidden):
		authStatus(w, 403, "forbidden")
	case errors.Is(e, storage.ErrInvalidRole):
		authStatus(w, 400, "invalid_role")
	case errors.Is(e, storage.ErrAccountConflict):
		authStatus(w, 409, "account_conflict")
	case errors.Is(e, storage.ErrAccountNotFound):
		authStatus(w, 404, "not_found")
	case errors.Is(e, auth.ErrInvalidLogin), errors.Is(e, auth.ErrWeakPassword):
		authStatus(w, 400, "invalid_credentials_policy")
	default:
		identityError(w, e)
	}
}
func mutation(w http.ResponseWriter, r *http.Request, s storage.Session) bool {
	if !requireMethod(w, r, http.MethodPost) || !mutationOrigin(w, r) {
		return false
	}
	v := r.Header.Values("X-CSRF-Token")
	if len(v) != 1 || subtle.ConstantTimeCompare([]byte(v[0]), []byte(base64.RawURLEncoding.EncodeToString(s.CSRF[:]))) != 1 {
		authStatus(w, 403, "forbidden")
		return false
	}
	return true
}
func cursor(w http.ResponseWriter, r *http.Request, key string) (int64, bool) {
	v := r.URL.Query().Get(key)
	if v == "" {
		return 0, true
	}
	n, e := strconv.ParseInt(v, 10, 64)
	if e != nil || n < 0 {
		authStatus(w, 400, "invalid_cursor")
		return 0, false
	}
	return n, true
}
func (m *Manager) ServeManagement(w http.ResponseWriter, r *http.Request, s storage.Session, token string) bool {
	if m.serveHomeFiles(w, r, s, token) {
		return true
	}
	if m.serveStaticBundle(w, r, s, token) {
		return true
	}
	if m.serveManagedDomains(w, r, s, token) {
		return true
	}
	if m.serveHosting(w, r, s, token) {
		return true
	}
	path := r.URL.Path
	if path == "/api/v1/admin/preview-sites/create" {
		m.createSite(w, r, s, token)
		return true
	}
	switch path {
	case "/api/v1/admin/roles", "/api/v1/admin/roles/create", "/api/v1/admin/roles/update", "/api/v1/admin/roles/delete", "/api/v1/admin/users", "/api/v1/admin/users/create", "/api/v1/admin/users/update", "/api/v1/admin/users/reset-password", "/api/v1/admin/users/revoke-sessions", "/api/v1/admin/audit", "/api/v1/admin/metrics", "/api/v1/account/password", "/api/v1/account/revoke-sessions":
	default:
		return false
	}
	if path != "/api/v1/account/password" && path != "/api/v1/account/revoke-sessions" && s.Role != "admin" && !(path == "/api/v1/admin/metrics" && s.Permissions.Metrics) && !(path == "/api/v1/admin/audit" && s.Permissions.Audit) {
		authStatus(w, 403, "forbidden")
		return true
	}
	d, e := auth.SessionDigest(token)
	if e != nil {
		authStatus(w, 401, "unauthenticated")
		return true
	}
	ctx := r.Context()
	now := time.Now()
	fail := func(e error) bool {
		if e != nil {
			managementError(w, e)
			return true
		}
		authStatus(w, 200, "ok")
		return true
	}
	switch path {
	case "/api/v1/admin/roles":
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
		roles, e := m.store.ListRoles(ctx, d, now)
		if e != nil {
			return fail(e)
		}
		send(w, 200, map[string]any{"roles": roles})
		return true
	case "/api/v1/admin/users":
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
		after, ok := cursor(w, r, "after")
		if !ok {
			return true
		}
		v, e := m.store.ListAccounts(ctx, d, after, now)
		if e != nil {
			return fail(e)
		}
		var next int64
		if len(v) > 50 {
			v = v[:50]
			next = v[49].ID
		}
		send(w, 200, map[string]any{"users": v, "next": next})
		return true
	case "/api/v1/admin/audit":
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
		before, ok := cursor(w, r, "before")
		if !ok {
			return true
		}
		v, e := m.store.ListAudit(ctx, d, before, now)
		if e != nil {
			return fail(e)
		}
		var next int64
		if len(v) > 100 {
			v = v[:100]
			next = v[99].ID
		}
		send(w, 200, map[string]any{"events": v, "next": next})
		return true
	case "/api/v1/admin/metrics":
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
		select {
		case m.metricsSlots <- struct{}{}:
			defer func() { <-m.metricsSlots }()
		default:
			authStatus(w, 429, "rate_limited")
			return true
		}
		v, e := readMetrics(ctx, m.stateDir)
		if e != nil {
			return fail(e)
		}
		send(w, 200, v)
		return true
	}
	if !mutation(w, r, s) {
		return true
	}
	switch path {
	case "/api/v1/admin/roles/create", "/api/v1/admin/roles/update":
		var x *struct {
			Name    string `json:"name"`
			Metrics *bool  `json:"metrics"`
			Domains *bool  `json:"domains"`
			Audit   *bool  `json:"audit"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || x.Metrics == nil || x.Domains == nil || x.Audit == nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		role := storage.Role{Name: x.Name, Permissions: storage.Permissions{Metrics: *x.Metrics, Domains: *x.Domains, Audit: *x.Audit}}
		return fail(m.store.PutRole(ctx, d, role, path == "/api/v1/admin/roles/update", now))
	case "/api/v1/admin/roles/delete":
		var x *struct {
			Name string `json:"name"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		return fail(m.store.DeleteRole(ctx, d, x.Name, now))
	case "/api/v1/admin/users/create":
		var x *struct {
			Login    string `json:"login"`
			Role     string `json:"role"`
			Password string `json:"password"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || !validRole(x.Role) {
			authStatus(w, 400, "invalid_request")
			return true
		}
		login, e := auth.NormalizeLogin(x.Login)
		if e != nil {
			return fail(e)
		}
		p := []byte(x.Password)
		x.Password = ""
		defer clear(p)
		h, e := auth.HashPassword(ctx, login, p)
		if e != nil {
			return fail(e)
		}
		id, e := m.store.CreateAccount(ctx, d, login, x.Role, h, time.Now())
		if e != nil {
			return fail(e)
		}
		send(w, 201, map[string]int64{"id": id})
		return true
	case "/api/v1/admin/users/update":
		var x *struct {
			ID      int64  `json:"id"`
			Role    string `json:"role"`
			Enabled *bool  `json:"enabled"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || x.ID <= 0 || !validRole(x.Role) || x.Enabled == nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		return fail(m.store.ChangeAccount(ctx, d, x.ID, x.Role, *x.Enabled, "", false, time.Now()))
	case "/api/v1/admin/users/reset-password":
		var x *struct {
			ID       int64  `json:"id"`
			Password string `json:"password"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || x.ID <= 0 {
			authStatus(w, 400, "invalid_request")
			return true
		}
		p := []byte(x.Password)
		x.Password = ""
		defer clear(p)
		login, e := m.store.AccountLogin(ctx, d, x.ID, now)
		if e != nil {
			return fail(e)
		}
		h, e := auth.HashPassword(ctx, login, p)
		if e != nil {
			return fail(e)
		}
		return fail(m.store.ChangeAccount(ctx, d, x.ID, "", false, h, false, time.Now()))
	case "/api/v1/admin/users/revoke-sessions":
		var x *struct {
			ID int64 `json:"id"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || x.ID <= 0 {
			authStatus(w, 400, "invalid_request")
			return true
		}
		return fail(m.store.ChangeAccount(ctx, d, x.ID, "", false, "", true, time.Now()))
	case "/api/v1/account/password":
		var x *struct {
			Current  string `json:"current_password"`
			Password string `json:"password"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		old, newp := []byte(x.Current), []byte(x.Password)
		x.Current = ""
		x.Password = ""
		defer clear(old)
		defer clear(newp)
		if !m.passwordLimit.Allow(s.Login) {
			return fail(auth.ErrLoginThrottled)
		}
		a, h, e := m.store.OwnCredential(ctx, d, now)
		if e != nil {
			return fail(e)
		}
		ok, e := auth.VerifyPassword(ctx, old, h)
		if e != nil {
			return fail(e)
		}
		if !ok {
			return fail(auth.ErrLoginDenied)
		}
		nh, e := auth.HashPassword(ctx, a.Login, newp)
		if e != nil {
			return fail(e)
		}
		e = m.store.ChangeOwnPassword(ctx, d, h, nh, time.Now())
		if e != nil {
			return fail(e)
		}
		clearSessionCookie(w)
		return fail(nil)
	case "/api/v1/account/revoke-sessions":
		var x *struct{}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		e := m.store.RevokeOwnSessions(ctx, d, time.Now())
		if e != nil {
			return fail(e)
		}
		clearSessionCookie(w)
		return fail(nil)
	}
	return false
}
func clearSessionCookie(w http.ResponseWriter) {
	http.SetCookie(w, &http.Cookie{Name: sessionCookie, Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteLaxMode, MaxAge: -1})
}
func validRole(role string) bool { return storage.ValidRole(role) }
