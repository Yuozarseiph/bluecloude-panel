//go:build linux && phase1_auth

package api

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

var runtimeStatsSlots = make(chan struct{}, 2)

func beginHostingMutation(w http.ResponseWriter) *os.File {
	lock, err := lockHostingTransfer("/run/lock/bluecloude-preview-sites.lock")
	if err != nil {
		if errors.Is(err, syscall.EWOULDBLOCK) {
			authStatus(w, 429, "hosting_busy")
		} else {
			authStatus(w, 503, "hosting_result_unknown")
		}
		return nil
	}
	if _, err := os.Lstat(filepath.Join(previewDocumentRoot, ".root-batch-pending")); !errors.Is(err, os.ErrNotExist) {
		lock.Close()
		authStatus(w, 409, "root_recovery_pending")
		return nil
	}
	return lock
}

func (m *Manager) serveHosting(w http.ResponseWriter, r *http.Request, s storage.Session, token string) bool {
	path := r.URL.Path
	switch path {
	case "/api/v1/admin/hosting/lifecycle", "/api/v1/admin/hosting/layout", "/api/v1/admin/hosting/plan", "/api/v1/admin/hosting", "/api/v1/admin/hosting/account", "/api/v1/admin/hosting/account/terminate", "/api/v1/admin/hosting/assign", "/api/v1/admin/hosting/package", "/api/v1/admin/hosting/package/delete", "/api/v1/account/sites", "/api/v1/admin/hosting/statistics", "/api/v1/account/statistics", "/api/v1/admin/hosting/databases", "/api/v1/account/databases", "/api/v1/admin/hosting/databases/create", "/api/v1/admin/hosting/databases/delete", "/api/v1/account/databases/create", "/api/v1/account/databases/delete", "/api/v1/admin/hosting/databases/rotate", "/api/v1/account/databases/rotate", "/api/v1/admin/hosting/databases/export", "/api/v1/account/databases/export", "/api/v1/admin/hosting/databases/import", "/api/v1/account/databases/import", "/api/v1/admin/hosting/php/enable", "/api/v1/account/php/enable", "/api/v1/admin/hosting/php/settings", "/api/v1/account/php/settings", "/api/v1/admin/hosting/php/reload", "/api/v1/account/php/reload", "/api/v1/admin/hosting/backups", "/api/v1/account/backups", "/api/v1/admin/hosting/backups/create", "/api/v1/account/backups/create", "/api/v1/admin/hosting/backups/restore", "/api/v1/account/backups/restore", "/api/v1/admin/hosting/backups/delete", "/api/v1/account/backups/delete", "/api/v1/admin/hosting/backups/download", "/api/v1/account/backups/download":
	default:
		return false
	}
	admin := path != "/api/v1/account/sites" && path != "/api/v1/account/statistics" && path != "/api/v1/account/databases" && path != "/api/v1/account/databases/create" && path != "/api/v1/account/databases/delete" && path != "/api/v1/account/databases/rotate" && path != "/api/v1/account/databases/export" && path != "/api/v1/account/databases/import" && path != "/api/v1/account/php/enable" && path != "/api/v1/account/php/settings" && path != "/api/v1/account/php/reload" && !strings.HasPrefix(path, "/api/v1/account/backups")
	statistics := path == "/api/v1/admin/hosting/statistics" || path == "/api/v1/account/statistics"
	if admin && s.Role != "admin" {
		authStatus(w, 403, "forbidden")
		return true
	}
	d, e := auth.SessionDigest(token)
	if e != nil {
		identityError(w, e)
		return true
	}
	fail := func(e error) bool {
		switch {
		case errors.Is(e, storage.ErrAccountLifecycleUnsupported):
			authStatus(w, 409, "account_lifecycle_unsupported")
		case errors.Is(e, storage.ErrHostingQuota):
			authStatus(w, 409, "hosting_quota")
		case errors.Is(e, storage.ErrHostingPackageInUse):
			authStatus(w, 409, "hosting_package_in_use")
		case errors.Is(e, storage.ErrHostingInput):
			authStatus(w, 400, "invalid_request")
		default:
			managementError(w, e)
		}
		return true
	}
	ctx := r.Context()
	switch path {
	case "/api/v1/admin/hosting/lifecycle":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			UserID   int64  `json:"user_id"`
			Revision *int64 `json:"revision"`
			Action   string `json:"action"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || x.Revision == nil {
			return fail(storage.ErrHostingInput)
		}
		if info, err := os.Lstat(accountWorkerSocket); err != nil || info.Mode()&os.ModeSocket == 0 {
			authStatus(w, 503, "hosting_result_unknown")
			return true
		}
		if e = func() error {
			lock := beginHostingMutation(w)
			if lock == nil {
				return errors.New("lock_aborted")
			}
			defer lock.Close()
			needDBSync, dbAction, err := m.store.BeginAccountLifecycleSync(ctx, d, x.UserID, *x.Revision, x.Action, time.Now())
			if err != nil {
				return err
			}
			if needDBSync {
				if _, werr := callMariaDBWorker(ctx, dbAction, x.UserID, ""); werr != nil {
					authStatus(w, 503, "mariadb_unavailable")
					return errors.New("handled")
				}
				if err = m.store.CompleteAccountDatabaseSync(ctx, x.UserID, time.Now()); err != nil {
					authStatus(w, 503, "hosting_result_unknown")
					return errors.New("handled")
				}
			}
			return nil
		}(); e != nil {
			if e.Error() == "lock_aborted" || e.Error() == "handled" {
				return true
			}
			return fail(e)
		}
		authStatus(w, 202, "pending")
		return true
	case "/api/v1/admin/hosting/account/terminate":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			UserID       int64  `json:"user_id"`
			ConfirmLogin string `json:"confirm_login"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || x.UserID < 1 {
			return fail(storage.ErrHostingInput)
		}
		confirmLogin, e := auth.NormalizeLogin(x.ConfirmLogin)
		if e != nil || confirmLogin != x.ConfirmLogin {
			return fail(storage.ErrHostingInput)
		}
		if info, err := os.Lstat(accountWorkerSocket); err != nil || info.Mode()&os.ModeSocket == 0 {
			authStatus(w, 503, "hosting_result_unknown")
			return true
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
		domains, dbs, e := m.store.PrepareAccountTermination(ctx, d, x.UserID, confirmLogin, time.Now())
		lock.Close() // Domain and account teardown workers acquire the same lock independently.
		if e != nil {
			return fail(e)
		}
		for _, dom := range domains {
			wctx, cancel := context.WithTimeout(context.Background(), 108*time.Second)
			workerErr := callManagedDomainWorker(wctx, dom.UserID, dom.Domain, dom.Generation)
			cancel()
			fctx, fcancel := context.WithTimeout(context.Background(), 5*time.Second)
			fe := m.store.FinishManagedDomain(fctx, dom, workerErr == nil, time.Now())
			fcancel()
			if fe != nil {
				authStatus(w, 503, "hosting_result_unknown")
				return true
			}
			if workerErr != nil {
				authStatus(w, 503, "domain_operation_failed")
				return true
			}
		}
		for _, db := range dbs {
			parts := strings.SplitN(db.DBName, "_", 3)
			if len(parts) != 3 {
				authStatus(w, 503, "hosting_result_unknown")
				return true
			}
			wctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			_, werr := callMariaDBWorker(wctx, "drop", x.UserID, parts[2])
			cancel()
			if werr != nil {
				authStatus(w, 503, "mariadb_unavailable")
				return true
			}
			fctx, fcancel := context.WithTimeout(context.Background(), 5*time.Second)
			_, de := m.store.DeleteHostingDatabase(fctx, d, true, db.DBName, time.Now())
			fcancel()
			if de != nil {
				return fail(de)
			}
		}
		tctx, tcancel := context.WithTimeout(context.Background(), 108*time.Second)
		terr := callAccountWorker(tctx, "terminate", x.UserID)
		tcancel()
		if terr != nil {
			authStatus(w, 503, "account_terminate_failed")
			return true
		}
		fctx, fcancel := context.WithTimeout(context.Background(), 5*time.Second)
		fe := m.store.FinalizeAccountTermination(fctx, d, x.UserID, time.Now())
		fcancel()
		if fe != nil {
			return fail(fe)
		}
		authStatus(w, 200, "ok")
		return true
	case "/api/v1/admin/hosting", "/api/v1/account/sites", "/api/v1/admin/hosting/statistics", "/api/v1/account/statistics":
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
		v, e := m.store.HostingInventory(ctx, d, admin, time.Now())
		if e != nil {
			return fail(e)
		}
		sites, e := listPreviewSites(previewConfigDir, 0)
		if e != nil {
			authStatus(w, 503, "preview_inventory_unavailable")
			return true
		}
		visible := []PreviewSite{}
		live := map[string]bool{}
		owned := map[string]int64{}
		for _, o := range v.Owners {
			owned[o.Domain] = o.UserID
		}
		for _, site := range sites {
			if ReservedPanelDomain(site.Domain, m.panelDomain) {
				continue
			}
			live[site.Domain] = true
			if site.Managed && site.ManagedOwner != owned[site.Domain] {
				if admin || owned[site.Domain] != 0 {
					authStatus(w, 503, "hosting_result_unknown")
					return true
				}
				continue
			}
			if admin || owned[site.Domain] != 0 {
				visible = append(visible, site)
			}
		}
		if statistics {
			select {
			case runtimeStatsSlots <- struct{}{}:
				defer func() { <-runtimeStatsSlots }()
			default:
				authStatus(w, 429, "busy")
				return true
			}
			ownerIDs := map[string]int64{}
			for _, o := range v.Owners {
				ownerIDs[o.Domain] = o.UserID
			}
			targets := map[int64]runtimeAccountTarget{}
			for _, a := range v.Accounts {
				targets[a.UserID] = runtimeAccountTarget{
					CPUPercent:      a.CPUQuotaPercent,
					MemoryMB:        a.MemoryMaxMB,
					Tasks:           a.TasksMax,
					IOBandwidthMBps: a.IOBandwidthMBps,
					IOIOPSMax:       a.IOIOPSMax,
					OwnedSites:      a.UsedSites,
					Transitioning:   a.LifecycleState == "suspending" || a.LifecycleState == "resuming",
				}
			}
			stats, e := collectRuntimeStats(ctx, "/sys/fs/cgroup", visible, ownerIDs, targets, 250*time.Millisecond)
			if e != nil {
				authStatus(w, 503, "runtime_statistics_unavailable")
				return true
			}
			// Revalidate session and ownership after sampling, fail closed on transfer.
			latest, e := m.store.HostingInventory(ctx, d, admin, time.Now())
			if e != nil {
				return fail(e)
			}
			// All aggregate targets, including empty accounts, are authorized
			// by both inventory snapshots. Reject changes to quotas or lifecycle
			// rather than compare a kernel reading to stale desired limits.
			if len(v.Accounts) != len(latest.Accounts) || len(v.Owners) != len(latest.Owners) {
				authStatus(w, 409, "hosting_changed")
				return true
			}
			for i, a := range v.Accounts {
				if a != latest.Accounts[i] {
					authStatus(w, 409, "hosting_changed")
					return true
				}
			}
			for i, o := range v.Owners {
				if o != latest.Owners[i] {
					authStatus(w, 409, "hosting_changed")
					return true
				}
			}
			current := map[string]int64{}
			for _, o := range latest.Owners {
				current[o.Domain] = o.UserID
			}
			for _, item := range stats.Sites {
				if current[item.Domain] != item.UserID || (!admin && current[item.Domain] == 0) {
					authStatus(w, 409, "hosting_changed")
					return true
				}
			}
			freshSites, err := listPreviewSites(previewConfigDir, 0)
			if err != nil {
				authStatus(w, 503, "preview_inventory_unavailable")
				return true
			}
			fresh := map[string]PreviewSite{}
			for _, site := range freshSites {
				if !ReservedPanelDomain(site.Domain, m.panelDomain) && (admin || current[site.Domain] != 0) {
					fresh[site.Domain] = site
				}
			}
			if len(fresh) != len(visible) {
				authStatus(w, 409, "hosting_changed")
				return true
			}
			for _, site := range visible {
				if next, ok := fresh[site.Domain]; !ok || next != site {
					authStatus(w, 409, "hosting_changed")
					return true
				}
			}
			send(w, 200, stats)
			return true
		}
		// Preserve stale ownership in admin output for reconciliation; never list
		// a missing or reserved site's path to an ordinary user.
		if !admin {
			owners := []storage.SiteOwner{}
			for _, o := range v.Owners {
				if live[o.Domain] {
					owners = append(owners, o)
				}
			}
			v.Owners = owners
		}
		send(w, 200, map[string]any{"accounts": v.Accounts, "owners": v.Owners, "sites": visible, "packages": v.Packages})
		return true
	case "/api/v1/admin/hosting/plan", "/api/v1/admin/hosting/layout":
		save := path == "/api/v1/admin/hosting/layout"
		if save && r.Method == http.MethodGet {
			userID, err := strconv.ParseInt(r.URL.Query().Get("user_id"), 10, 64)
			if err != nil || userID < 1 {
				return fail(storage.ErrHostingInput)
			}
			layout, err := m.store.LoadHostingLayout(ctx, d, userID, time.Now())
			if err != nil {
				return fail(err)
			}
			domains := make([]string, 0, len(layout.Roots))
			for domain := range layout.Roots {
				if ReservedPanelDomain(domain, m.panelDomain) {
					return fail(storage.ErrAccountConflict)
				}
				domains = append(domains, domain)
			}
			plan, err := planHostingRoots(userID, domains, layout.PrimaryDomain, layout.Roots)
			if err != nil {
				return fail(storage.ErrAccountConflict)
			}
			send(w, 200, plan)
			return true
		}
		if !mutation(w, r, s) {
			return true
		}
		var input *struct {
			UserID        int64             `json:"user_id"`
			PrimaryDomain string            `json:"primary_domain"`
			RelativeRoots map[string]string `json:"relative_roots"`
		}
		if !readJSON(w, r, &input) {
			return true
		}
		if input == nil || input.UserID <= 0 {
			return fail(storage.ErrHostingInput)
		}
		if save {
			lock := beginHostingMutation(w)
			if lock == nil {
				return true
			}
			defer lock.Close()
		}
		domains, e := m.store.HostingDomainsForPlan(ctx, d, input.UserID, time.Now())
		if e != nil {
			return fail(e)
		}
		for _, domain := range domains {
			if ReservedPanelDomain(domain, m.panelDomain) {
				authStatus(w, 409, "hosting_changed")
				return true
			}
		}
		plan, e := planHostingRoots(input.UserID, domains, input.PrimaryDomain, input.RelativeRoots)
		if e != nil {
			return fail(storage.ErrHostingInput)
		}
		if save {
			layout := storage.HostingLayout{UserID: plan.UserID, PrimaryDomain: plan.PrimaryDomain, Roots: plan.Roots}
			if e := m.store.SaveHostingLayout(ctx, d, layout, time.Now()); e != nil {
				return fail(e)
			}
		}
		send(w, 200, plan)
		return true
	case "/api/v1/admin/hosting/databases", "/api/v1/account/databases":
		if r.Method != http.MethodGet {
			authStatus(w, 405, "method_not_allowed")
			return true
		}
		dbs, e := m.store.ListHostingDatabases(ctx, d, admin, time.Now())
		if e != nil {
			return fail(e)
		}
		targetSizesID := s.UserID
		if admin {
			targetSizesID = 0
		}
		sizeRes, sizeErr := callMariaDBWorker(ctx, "sizes", targetSizesID, "")
		enriched := make([]map[string]any, 0, len(dbs))
		for _, db := range dbs {
			sz := int64(-1)
			if sizeErr == nil {
				sz = sizeRes.Sizes[db.DBName]
			}
			enriched = append(enriched, map[string]any{
				"db_name":    db.DBName,
				"user_id":    db.UserID,
				"login":      db.Login,
				"db_user":    db.DBUser,
				"state":      db.State,
				"created_at": db.CreatedAt,
				"size_bytes": sz,
			})
		}
		pmaActive := exec.CommandContext(ctx, "systemctl", "is-active", "--quiet", "bluecloude-phpmyadmin.service").Run() == nil
		send(w, 200, map[string]any{
			"databases":  enriched,
			"phpmyadmin": map[string]any{"available": pmaActive, "url": "https://127.0.0.1:8445/"},
		})
		return true
	case "/api/v1/admin/hosting/databases/create", "/api/v1/account/databases/create":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			UserID int64  `json:"user_id"`
			Suffix string `json:"suffix"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		targetUID := s.UserID
		if admin {
			if x.UserID < 1 {
				authStatus(w, 400, "invalid_request")
				return true
			}
			targetUID = x.UserID
		}
		ident, ok := validDBSuffix(targetUID, x.Suffix)
		if !ok {
			return fail(storage.ErrHostingInput)
		}
		lock := beginHostingMutation(w)
		if lock == nil {
			return true
		}
		defer lock.Close()
		if e = m.store.CreateHostingDatabase(ctx, d, admin, targetUID, ident, ident, time.Now()); e != nil {
			return fail(e)
		}
		res, werr := callMariaDBWorker(ctx, "create", targetUID, x.Suffix)
		if werr != nil {
			// Retain the failed tracking record so partial MariaDB state is never orphaned.
			_, _ = m.store.SetHostingDatabaseState(ctx, d, admin, ident, "failed", time.Now())
			authStatus(w, 503, "mariadb_unavailable")
			return true
		}
		_, _ = m.store.SetHostingDatabaseState(ctx, d, admin, ident, "active", time.Now())
		send(w, 201, map[string]any{
			"db_name":  res.DBName,
			"db_user":  res.DBUser,
			"host":     res.Host,
			"password": res.Password,
		})
		return true
	case "/api/v1/admin/hosting/databases/delete", "/api/v1/account/databases/delete":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			DBName string `json:"db_name"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || !strings.HasPrefix(x.DBName, "bc_") {
			authStatus(w, 400, "invalid_request")
			return true
		}
		parts := strings.SplitN(x.DBName, "_", 3)
		if len(parts) != 3 {
			return fail(storage.ErrHostingInput)
		}
		uid, err := strconv.ParseInt(parts[1], 10, 64)
		if err != nil || uid < 1 {
			return fail(storage.ErrHostingInput)
		}
		if _, ok := validDBSuffix(uid, parts[2]); !ok {
			return fail(storage.ErrHostingInput)
		}
		lock := beginHostingMutation(w)
		if lock == nil {
			return true
		}
		defer lock.Close()
		// Transition to 'deleting' FIRST so a worker failure never drops the tracking record.
		ownerID, e := m.store.SetHostingDatabaseState(ctx, d, admin, x.DBName, "deleting", time.Now())
		if e != nil {
			return fail(e)
		}
		if _, werr := callMariaDBWorker(ctx, "drop", ownerID, parts[2]); werr != nil {
			authStatus(w, 503, "mariadb_unavailable")
			return true
		}
		if _, e = m.store.DeleteHostingDatabase(ctx, d, admin, x.DBName, time.Now()); e != nil {
			return fail(e)
		}
		authStatus(w, 200, "ok")
		return true
	case "/api/v1/admin/hosting/databases/rotate", "/api/v1/account/databases/rotate", "/api/v1/admin/hosting/databases/export", "/api/v1/account/databases/export":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			DBName string `json:"db_name"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || !strings.HasPrefix(x.DBName, "bc_") {
			authStatus(w, 400, "invalid_request")
			return true
		}
		parts := strings.SplitN(x.DBName, "_", 3)
		if len(parts) != 3 {
			return fail(storage.ErrHostingInput)
		}
		uid, err := strconv.ParseInt(parts[1], 10, 64)
		if err != nil || uid < 1 {
			return fail(storage.ErrHostingInput)
		}
		if _, ok := validDBSuffix(uid, parts[2]); !ok {
			return fail(storage.ErrHostingInput)
		}
		if !admin && uid != s.UserID {
			authStatus(w, 403, "forbidden")
			return true
		}
		dbs, e := m.store.ListHostingDatabases(ctx, d, admin, time.Now())
		if e != nil {
			return fail(e)
		}
		active := false
		for _, db := range dbs {
			if db.DBName == x.DBName && db.State == "active" && (admin || db.UserID == s.UserID) {
				active = true
				break
			}
		}
		if !active {
			authStatus(w, 404, "not_found")
			return true
		}
		operational, e := m.store.HostingAccountOperational(ctx, uid)
		if e != nil {
			return fail(e)
		}
		if !operational {
			authStatus(w, 409, "account_conflict")
			return true
		}
		if strings.HasSuffix(path, "/rotate") {
			lock := beginHostingMutation(w)
			if lock == nil {
				return true
			}
			defer lock.Close()
			res, werr := callMariaDBWorker(ctx, "rotate", uid, parts[2])
			if werr != nil {
				authStatus(w, 503, "mariadb_unavailable")
				return true
			}
			send(w, 200, map[string]any{
				"db_name":  res.DBName,
				"db_user":  res.DBUser,
				"host":     res.Host,
				"password": res.Password,
			})
			return true
		}
		res, werr := callMariaDBWorker(ctx, "export", uid, parts[2])
		if werr != nil {
			authStatus(w, 503, "mariadb_unavailable")
			return true
		}
		raw, err := base64.StdEncoding.DecodeString(res.SQLBase64)
		if err != nil {
			authStatus(w, 503, "mariadb_unavailable")
			return true
		}
		w.Header().Set("Content-Type", "application/sql; charset=utf-8")
		w.Header().Set("Content-Disposition", `attachment; filename="`+x.DBName+`.sql"`)
		w.WriteHeader(200)
		_, _ = w.Write(raw)
		return true
	case "/api/v1/admin/hosting/databases/import", "/api/v1/account/databases/import":
		if !mutation(w, r, s) {
			return true
		}
		r.Body = http.MaxBytesReader(w, r.Body, 24*1024*1024)
		var x struct {
			DBName    string `json:"db_name"`
			SQLBase64 string `json:"sql_base64"`
		}
		if err := json.NewDecoder(r.Body).Decode(&x); err != nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		if !strings.HasPrefix(x.DBName, "bc_") {
			authStatus(w, 400, "invalid_request")
			return true
		}
		parts := strings.SplitN(x.DBName, "_", 3)
		if len(parts) != 3 {
			return fail(storage.ErrHostingInput)
		}
		uid, err := strconv.ParseInt(parts[1], 10, 64)
		if err != nil || uid < 1 {
			return fail(storage.ErrHostingInput)
		}
		if _, ok := validDBSuffix(uid, parts[2]); !ok {
			return fail(storage.ErrHostingInput)
		}
		if !admin && uid != s.UserID {
			authStatus(w, 403, "forbidden")
			return true
		}
		rawSQL, err := base64.StdEncoding.DecodeString(x.SQLBase64)
		if err != nil || len(rawSQL) == 0 || len(rawSQL) > 16*1024*1024 {
			authStatus(w, 400, "invalid_request")
			return true
		}
		dbs, e := m.store.ListHostingDatabases(ctx, d, admin, time.Now())
		if e != nil {
			return fail(e)
		}
		active := false
		for _, db := range dbs {
			if db.DBName == x.DBName && db.State == "active" && (admin || db.UserID == s.UserID) {
				active = true
				break
			}
		}
		if !active {
			authStatus(w, 404, "not_found")
			return true
		}
		operational, e := m.store.HostingAccountOperational(ctx, uid)
		if e != nil {
			return fail(e)
		}
		if !operational {
			authStatus(w, 409, "account_conflict")
			return true
		}
		lock := beginHostingMutation(w)
		if lock == nil {
			return true
		}
		defer lock.Close()
		res, werr := callMariaDBImport(ctx, uid, parts[2], rawSQL)
		if werr != nil {
			if strings.Contains(werr.Error(), "mariadb_import_failed") {
				authStatus(w, 422, "sql_import_failed")
			} else {
				authStatus(w, 503, "mariadb_unavailable")
			}
			return true
		}
		send(w, 200, map[string]any{"status": "ok", "db_name": res.DBName, "imported_bytes": res.ImportedBytes})
		return true
	case "/api/v1/admin/hosting/account":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			Login           string `json:"login"`
			MaxSites        *int   `json:"max_sites"`
			PackageName     string `json:"package_name"`
			CPUQuotaPercent *int   `json:"cpu_quota_percent"`
			MemoryMaxMB     *int   `json:"memory_max_mb"`
			TasksMax        *int   `json:"tasks_max"`
			DiskQuotaMB     *int   `json:"disk_quota_mb"`
			InodeQuota      *int   `json:"inode_quota"`
			MaxDatabases    *int   `json:"max_databases"`
			IOBandwidthMBps *int   `json:"io_bandwidth_mbps"`
			IOIOPSMax       *int   `json:"io_iops_max"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || (x.MaxSites == nil) == (x.PackageName == "") {
			authStatus(w, 400, "invalid_request")
			return true
		}
		login, e := auth.NormalizeLogin(x.Login)
		if e != nil {
			return fail(storage.ErrHostingInput)
		}
		max := 0
		if x.MaxSites != nil {
			max = *x.MaxSites
		}
		limits := storage.DefaultHostingResourceLimits()
		if x.CPUQuotaPercent != nil {
			limits.CPUQuotaPercent = *x.CPUQuotaPercent
		}
		if x.MemoryMaxMB != nil {
			limits.MemoryMaxMB = *x.MemoryMaxMB
		}
		if x.TasksMax != nil {
			limits.TasksMax = *x.TasksMax
		}
		if x.DiskQuotaMB != nil {
			limits.DiskQuotaMB = *x.DiskQuotaMB
		}
		if x.InodeQuota != nil {
			limits.InodeQuota = *x.InodeQuota
		}
		if x.MaxDatabases != nil {
			limits.MaxDatabases = *x.MaxDatabases
		}
		if x.IOBandwidthMBps != nil {
			limits.IOBandwidthMBps = *x.IOBandwidthMBps
		}
		if x.IOIOPSMax != nil {
			limits.IOIOPSMax = *x.IOIOPSMax
		}
		if e = m.store.PutHostingAccountPackageLimits(ctx, d, login, max, x.PackageName, limits, time.Now()); e != nil {
			return fail(e)
		}
		uid, err := m.store.HostingAccountIDByLogin(ctx, d, login, time.Now())
		if err != nil || uid <= 0 {
			authStatus(w, 503, "account_reconcile_required")
			return true
		}
		action := "provision"
		if max == 0 && x.PackageName == "" {
			action = "remove_limits"
		}
		if err = callAccountWorker(ctx, action, uid); err != nil {
			authStatus(w, 503, "account_reconcile_required")
			return true
		}
	case "/api/v1/admin/hosting/package", "/api/v1/admin/hosting/package/delete":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			Name            string `json:"name"`
			MaxSites        *int   `json:"max_sites"`
			CPUQuotaPercent *int   `json:"cpu_quota_percent"`
			MemoryMaxMB     *int   `json:"memory_max_mb"`
			TasksMax        *int   `json:"tasks_max"`
			DiskQuotaMB     *int   `json:"disk_quota_mb"`
			InodeQuota      *int   `json:"inode_quota"`
			MaxDatabases    *int   `json:"max_databases"`
			IOBandwidthMBps *int   `json:"io_bandwidth_mbps"`
			IOIOPSMax       *int   `json:"io_iops_max"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		remove := path == "/api/v1/admin/hosting/package/delete"
		if x == nil || (x.MaxSites == nil) != remove {
			return fail(storage.ErrHostingInput)
		}
		max := 0
		if x.MaxSites != nil {
			max = *x.MaxSites
		}
		limits := storage.DefaultHostingResourceLimits()
		if x.CPUQuotaPercent != nil {
			limits.CPUQuotaPercent = *x.CPUQuotaPercent
		}
		if x.MemoryMaxMB != nil {
			limits.MemoryMaxMB = *x.MemoryMaxMB
		}
		if x.TasksMax != nil {
			limits.TasksMax = *x.TasksMax
		}
		if x.DiskQuotaMB != nil {
			limits.DiskQuotaMB = *x.DiskQuotaMB
		}
		if x.InodeQuota != nil {
			limits.InodeQuota = *x.InodeQuota
		}
		if x.MaxDatabases != nil {
			limits.MaxDatabases = *x.MaxDatabases
		}
		if x.IOBandwidthMBps != nil {
			limits.IOBandwidthMBps = *x.IOBandwidthMBps
		}
		if x.IOIOPSMax != nil {
			limits.IOIOPSMax = *x.IOIOPSMax
		}
		if e = m.store.PutHostingPackageLimits(ctx, d, x.Name, max, limits, remove, time.Now()); e != nil {
			return fail(e)
		}
		if !remove {
			linkedIDs, err := m.store.HostingAccountIDsByPackage(ctx, d, x.Name, time.Now())
			if err != nil {
				authStatus(w, 503, "account_reconcile_required")
				return true
			}
			// All desired limits are committed. Re-saving the package retries
			// reconciliation; never report success after a failed apply.
			failed := false
			for _, uid := range linkedIDs {
				if callAccountWorker(ctx, "limits", uid) != nil {
					failed = true
				}
			}
			if failed {
				authStatus(w, 503, "account_reconcile_required")
				return true
			}
		}
	case "/api/v1/admin/hosting/assign":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			Domain string `json:"domain"`
			UserID *int64 `json:"user_id"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || x.UserID == nil || !validPreviewDomain(x.Domain) {
			authStatus(w, 400, "invalid_request")
			return true
		}
		if ReservedPanelDomain(x.Domain, m.panelDomain) {
			authStatus(w, 409, "domain_reserved")
			return true
		}
		if *x.UserID != 0 {
			sites, e := listPreviewSites(previewConfigDir, 0)
			if e != nil {
				authStatus(w, 503, "preview_inventory_unavailable")
				return true
			}
			found := false
			for _, site := range sites {
				if site.Domain == x.Domain {
					found = true
					break
				}
			}
			if !found {
				authStatus(w, 404, "not_found")
				return true
			}
		}
		// Serialize with root publication, not only with this API process.
		lock := beginHostingMutation(w)
		if lock == nil {
			return true
		}
		defer lock.Close()
		if _, migrated, err := previewActiveRoot(previewDocumentRoot, x.Domain, 0); err != nil {
			return fail(err)
		} else if migrated {
			authStatus(w, 409, "active_document_root")
			return true
		}
		if _, dynamic, err := previewDynamicRoot(previewConfigDir, x.Domain, 0); err != nil {
			return fail(err)
		} else if dynamic {
			authStatus(w, 409, "active_document_root")
			return true
		}
		if e = m.store.AssignHostingSite(ctx, d, x.Domain, *x.UserID, time.Now()); e != nil {
			return fail(e)
		}
	case "/api/v1/admin/hosting/backups", "/api/v1/account/backups", "/api/v1/admin/hosting/backups/create", "/api/v1/account/backups/create", "/api/v1/admin/hosting/backups/restore", "/api/v1/account/backups/restore", "/api/v1/admin/hosting/backups/delete", "/api/v1/account/backups/delete", "/api/v1/admin/hosting/backups/download", "/api/v1/account/backups/download":
		return m.serveBackups(w, r, s, admin)
	case "/api/v1/admin/hosting/php/settings", "/api/v1/account/php/settings", "/api/v1/admin/hosting/php/reload", "/api/v1/account/php/reload":
		return m.servePHPSettings(w, r, s, admin, fail)
	case "/api/v1/admin/hosting/php/enable", "/api/v1/account/php/enable":
		if !mutation(w, r, s) {
			return true
		}
		var x *struct {
			Domain       string `json:"domain"`
			RelativeRoot string `json:"relative_root"`
		}
		if !readJSON(w, r, &x) {
			return true
		}
		if x == nil || !validPreviewDomain(x.Domain) {
			authStatus(w, 400, "invalid_request")
			return true
		}
		if ReservedPanelDomain(x.Domain, m.panelDomain) {
			authStatus(w, 409, "domain_reserved")
			return true
		}
		managed, e := m.store.IsManagedDomain(ctx, x.Domain)
		if e != nil {
			return fail(e)
		}
		if managed {
			authStatus(w, 409, "managed_domain")
			return true
		}
		relRoot := strings.TrimSpace(x.RelativeRoot)
		if relRoot == "" {
			relRoot = "public_html"
		}
		if !validHostingRoot(relRoot) {
			authStatus(w, 400, "invalid_document_root")
			return true
		}
		inv, e := m.store.HostingInventory(ctx, d, admin, time.Now())
		if e != nil {
			return fail(e)
		}
		var ownerID int64
		for _, o := range inv.Owners {
			if o.Domain == x.Domain {
				ownerID = o.UserID
				break
			}
		}
		enabledOwner := false
		for _, account := range inv.Accounts {
			if account.UserID == ownerID && account.Enabled {
				enabledOwner = true
				break
			}
		}
		if ownerID == 0 || !enabledOwner || (!admin && ownerID != s.UserID) {
			authStatus(w, 403, "forbidden")
			return true
		}
		if err := callAccountEnablePHP(ctx, ownerID, x.Domain, relRoot); err != nil {
			authStatus(w, 503, "php_enable_failed")
			return true
		}
		send(w, 200, map[string]any{"status": "ok", "domain": x.Domain, "account_id": ownerID, "relative_root": relRoot})
		return true
	}
	authStatus(w, 200, "ok")
	return true
}
