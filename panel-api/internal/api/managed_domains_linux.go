//go:build linux && phase1_auth

package api

import (
	"context"
	"errors"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	"net/http"
	"os"
	"path/filepath"
	"time"
)

func (m *Manager) serveManagedDomains(w http.ResponseWriter, r *http.Request, s storage.Session, token string) bool {
	admin := r.URL.Path == "/api/v1/admin/hosting/domains"
	if !admin && r.URL.Path != "/api/v1/account/domains" {
		return false
	}
	if admin && s.Role != "admin" {
		authStatus(w, 403, "forbidden")
		return true
	}
	d, e := auth.SessionDigest(token)
	if e != nil {
		identityError(w, e)
		return true
	}
	fail := func(err error) bool {
		switch {
		case errors.Is(err, storage.ErrManagedDomainPending):
			authStatus(w, 409, "domain_recovery_pending")
		case errors.Is(err, storage.ErrHostingQuota):
			authStatus(w, 409, "hosting_quota")
		case errors.Is(err, storage.ErrHostingInput):
			authStatus(w, 400, "invalid_request")
		default:
			managementError(w, err)
		}
		return true
	}
	if r.Method == http.MethodGet {
		domains, e := m.store.ListManagedDomains(r.Context(), d, admin, time.Now())
		if e != nil {
			return fail(e)
		}
		send(w, 200, map[string]any{"domains": domains})
		return true
	}
	if !mutation(w, r, s) {
		return true
	}
	var x *struct {
		Action             string  `json:"action"`
		Domain             string  `json:"domain"`
		UserID             int64   `json:"user_id"`
		RelativeRoot       string  `json:"relative_root"`
		Primary            bool    `json:"primary"`
		Mode               string  `json:"mode"`
		Generation         int64   `json:"generation"`
		PreviousPrimary    *string `json:"previous_primary"`
		PreviousGeneration int64   `json:"previous_generation"`
	}
	if !readJSON(w, r, &x) {
		return true
	}
	if x == nil || !validPreviewDomain(x.Domain) {
		authStatus(w, 400, "invalid_domain")
		return true
	}
	if ReservedPanelDomain(x.Domain, m.panelDomain) {
		authStatus(w, 409, "domain_reserved")
		return true
	}
	if !admin && x.UserID != 0 && x.UserID != s.UserID {
		authStatus(w, 403, "forbidden")
		return true
	}
	if !admin {
		x.UserID = s.UserID
	}
	if x.Action == "create" || x.Action == "configure" {
		if x.RelativeRoot == "" && x.Action == "create" {
			x.RelativeRoot = x.Domain
			if x.Primary {
				x.RelativeRoot = "public_html"
			}
		}
		if !validHostingRoot(x.RelativeRoot) || (x.Mode != "static" && x.Mode != "php") {
			authStatus(w, 400, "invalid_document_root")
			return true
		}
	}
	select {
	case m.siteSlots <- struct{}{}:
		defer func() { <-m.siteSlots }()
	default:
		authStatus(w, 429, "hosting_busy")
		return true
	}
	lock := beginHostingMutation(w)
	if lock == nil {
		return true
	}
	// Reserve only unclaimed names. The privileged helper repeats exact config
	// checks under its own lock; the API does not adopt external files.
	if x.Action == "create" {
		for _, p := range []string{filepath.Join(previewConfigDir, x.Domain+".conf"), filepath.Join(filepath.Dir(previewConfigDir), "preview-tls-conf", x.Domain+".conf"), filepath.Join(previewDocumentRoot, x.Domain)} {
			if _, err := os.Lstat(p); !errors.Is(err, os.ErrNotExist) {
				lock.Close()
				if err == nil {
					authStatus(w, 409, "domain_exists")
				} else {
					authStatus(w, 503, "hosting_result_unknown")
				}
				return true
			}
		}
	}
	if x.Action == "promote_primary" {
		defer lock.Close()
		if x.PreviousPrimary == nil || x.RelativeRoot != "" || x.Mode != "" || x.Primary {
			return fail(storage.ErrHostingInput)
		}
		e = m.store.PromoteManagedDomain(r.Context(), d, admin, storage.ManagedDomain{Domain: x.Domain, UserID: x.UserID, Generation: x.Generation}, *x.PreviousPrimary, x.PreviousGeneration, time.Now())
		if e != nil {
			return fail(e)
		}
		authStatus(w, 200, "ok")
		return true
	}
	if x.PreviousPrimary != nil || x.PreviousGeneration != 0 {
		lock.Close()
		return fail(storage.ErrHostingInput)
	}
	v, e := m.store.BeginManagedDomain(r.Context(), d, admin, x.Action, storage.ManagedDomain{Domain: x.Domain, UserID: x.UserID, RelativeRoot: x.RelativeRoot, Primary: x.Primary, Mode: x.Mode, Generation: x.Generation}, time.Now())
	lock.Close()
	if e != nil {
		return fail(e)
	}
	// The durable intent remains pending if the HTTP caller disconnects or the
	// process dies. A bounded worker may finish; the same generation is retryable.
	ctx, cancel := context.WithTimeout(context.Background(), 108*time.Second)
	defer cancel()
	workerErr := callManagedDomainWorker(ctx, v.UserID, v.Domain, v.Generation)
	finishCtx, finishCancel := context.WithTimeout(context.Background(), 4*time.Second)
	defer finishCancel()
	if e = m.store.FinishManagedDomain(finishCtx, v, workerErr == nil, time.Now()); e != nil {
		authStatus(w, 503, "hosting_result_unknown")
		return true
	}
	if workerErr != nil {
		authStatus(w, 503, "domain_operation_failed")
		return true
	}
	status := 200
	if x.Action == "create" {
		status = 201
	}
	authStatus(w, status, "ok")
	return true
}
