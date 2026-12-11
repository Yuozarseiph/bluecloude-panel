//go:build linux && phase1_auth

package api

import (
	"context"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	"net/http"
	"time"
)

func (m *Manager) createSite(w http.ResponseWriter, r *http.Request, s storage.Session, token string) {
	if s.Role != "admin" {
		authStatus(w, 403, "forbidden")
		return
	}
	if !mutation(w, r, s) {
		return
	}
	var x *struct {
		Domain string `json:"domain"`
	}
	if !readJSON(w, r, &x) {
		return
	}
	if x == nil || !validPreviewDomain(x.Domain) {
		authStatus(w, 400, "invalid_domain")
		return
	}
	if ReservedPanelDomain(x.Domain, m.panelDomain) {
		authStatus(w, 409, "domain_reserved")
		return
	}
	d, e := auth.SessionDigest(token)
	if e != nil {
		identityError(w, e)
		return
	}
	select {
	case m.siteSlots <- struct{}{}:
		defer func() { <-m.siteSlots }()
	default:
		authStatus(w, 429, "hosting_busy")
		return
	}
	managed, e := m.store.IsManagedDomain(r.Context(), x.Domain)
	if e != nil {
		managementError(w, e)
		return
	}
	if managed {
		authStatus(w, 409, "domain_exists")
		return
	}
	actor, e := m.store.AuthorizeSiteCreate(r.Context(), d, time.Now())
	if e != nil {
		managementError(w, e)
		return
	}
	code, status := createStaticSite(r.Context(), siteCreateSocket, x.Domain)
	// The privileged helper journal and the SQLite audit are separate systems.
	// Do not falsely claim a failed/unknown outcome means no site was created.
	outcome := "failure"
	if code == 201 {
		outcome = "success"
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	if e = m.store.AuditSiteCreate(ctx, actor, outcome, time.Now()); e != nil {
		authStatus(w, 503, "hosting_result_unknown")
		return
	}
	authStatus(w, code, status)
}
