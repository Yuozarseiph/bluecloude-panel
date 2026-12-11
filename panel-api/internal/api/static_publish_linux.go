//go:build linux && phase1_auth

package api

import (
	"context"
	"errors"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	"io"
	"mime"
	"net/http"
	"time"
)

func (m *Manager) serveStaticBundle(w http.ResponseWriter, r *http.Request, s storage.Session, token string) bool {
	var op string
	admin := true
	switch r.URL.Path {
	case "/api/v1/admin/preview-sites/files":
		op = "list"
	case "/api/v1/admin/preview-sites/publish":
		op = "publish"
	case "/api/v1/admin/preview-sites/edit":
		op = "edit"
	case "/api/v1/admin/preview-sites/read":
		op = "read"
	case "/api/v1/admin/preview-sites/restore":
		op = "restore"
	case "/api/v1/account/files":
		op, admin = "list", false
	case "/api/v1/account/files/publish":
		op, admin = "publish", false
	case "/api/v1/account/files/edit":
		op, admin = "edit", false
	case "/api/v1/account/files/read":
		op, admin = "read", false
	default:
		return false
	}
	if admin && s.Role != "admin" {
		authStatus(w, 403, "forbidden")
		return true
	}
	if op == "list" {
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
	} else if !mutation(w, r, s) {
		return true
	}
	domain := r.URL.Query().Get("domain")
	if len(r.URL.Query()["domain"]) != 1 || !validPreviewDomain(domain) {
		authStatus(w, 400, "invalid_domain")
		return true
	}
	if ReservedPanelDomain(domain, m.panelDomain) {
		authStatus(w, 409, "domain_reserved")
		return true
	}
	d, e := auth.SessionDigest(token)
	if e != nil {
		identityError(w, e)
		return true
	}
	// Cheap precheck before accepting an upload or consuming the shared worker slot.
	if _, e = m.store.AuthorizeStaticBundle(r.Context(), d, "list", domain, admin, time.Now()); e != nil {
		managementError(w, e)
		return true
	}
	select {
	case m.siteSlots <- struct{}{}:
		defer func() { <-m.siteSlots }()
	default:
		authStatus(w, 429, "hosting_busy")
		return true
	}
	var data []byte
	if op == "publish" || op == "edit" || op == "read" {
		limit, media := int64(maxStaticArchive), "application/zip"
		if op != "publish" {
			limit, media = maxStaticCommand, "application/json"
		}
		if op == "read" {
			limit = maxStaticReadCommand
		}
		ct, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
		if err != nil || ct != media || r.Header.Get("Content-Encoding") != "" {
			authStatus(w, 415, "unsupported_media_type")
			return true
		}
		if r.ContentLength > limit {
			authStatus(w, 413, "request_too_large")
			return true
		}
		data, e = io.ReadAll(http.MaxBytesReader(w, r.Body, limit))
		if e != nil {
			var large *http.MaxBytesError
			if errors.As(e, &large) {
				authStatus(w, 413, "request_too_large")
			} else {
				authStatus(w, 400, "invalid_archive")
			}
			return true
		}
		if len(data) == 0 {
			authStatus(w, 400, "invalid_archive")
			return true
		}
	} else if op == "restore" {
		b, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1))
		if err != nil || len(b) != 0 {
			authStatus(w, 400, "invalid_request")
			return true
		}
	}
	// Reauthorize after the upload, before handing anything to the root helper.
	if _, e = m.store.AuthorizeStaticBundle(r.Context(), d, "list", domain, admin, time.Now()); e != nil {
		managementError(w, e)
		return true
	}
	sites, e := listPreviewSites(previewConfigDir, 0)
	if e != nil {
		authStatus(w, 503, "preview_inventory_unavailable")
		return true
	}
	found := false
	for _, site := range sites {
		if site.Domain == domain {
			if site.PHPDynamic {
				authStatus(w, 409, "active_document_root")
				return true
			}
			found = true
			break
		}
	}
	if !found {
		authStatus(w, 404, "not_found")
		return true
	}
	var actor int64
	var authorizationErr error
	// Once the worker owns the filesystem lock, reauthorize again. An ownership
	// transfer must acquire that same lock, including after an API restart.
	// Do not abort the socket just because the browser disconnects.
	result, e := staticBundleRequest(context.WithoutCancel(r.Context()), staticPublishSocket, op, domain, data, func() error {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		actor, authorizationErr = m.store.AuthorizeStaticBundle(ctx, d, op, domain, admin, time.Now())
		return authorizationErr
	})
	if authorizationErr != nil {
		managementError(w, authorizationErr)
		return true
	}
	code, status := 503, "hosting_result_unknown"
	if e == nil {
		status = result.Status
		switch status {
		case "ok":
			code = 200
		case "invalid_archive":
			code = 400
		case "hosting_conflict":
			code = 409
		}
	}
	if actor != 0 && op != "list" && op != "read" {
		outcome := "failure"
		if code == 200 {
			outcome = "success"
		}
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		if e = m.store.AuditStaticBundle(ctx, actor, op, outcome, time.Now()); e != nil {
			authStatus(w, 503, "hosting_result_unknown")
			return true
		}
	}
	if code != 200 {
		authStatus(w, code, status)
		return true
	}
	if !admin {
		result.BackupAvailable = false
	}
	send(w, 200, result)
	return true
}
