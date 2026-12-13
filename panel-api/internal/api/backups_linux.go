//go:build linux && phase1_auth

package api

import (
	"encoding/json"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"hosting-panel/panel-api/internal/storage"
)

var validBackupID = regexp.MustCompile(`^[0-9]{8}-[0-9]{6}-[a-f0-9]{8}$`)

func (m *Manager) serveBackups(w http.ResponseWriter, r *http.Request, s storage.Session, admin bool) bool {
	ctx := r.Context()
	path := r.URL.Path

	if path == "/api/v1/admin/hosting/backups" || path == "/api/v1/account/backups" {
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
		accountID := s.UserID
		if admin {
			id, err := strconv.ParseInt(strings.TrimSpace(r.URL.Query().Get("account_id")), 10, 64)
			if err != nil || id <= 0 {
				authStatus(w, 400, "invalid_request")
				return true
			}
			accountID = id
		}
		raw, err := callAccountWorkerJSON(ctx, map[string]any{"action": "backup_list", "account_id": accountID}, 25*time.Second)
		if err != nil {
			authStatus(w, 503, "backup_unavailable")
			return true
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(200)
		_, _ = w.Write(raw)
		return true
	}

	if !mutation(w, r, s) {
		return true
	}
	var body *struct {
		AccountID int64  `json:"account_id"`
		BackupID  string `json:"backup_id"`
	}
	if !readJSON(w, r, &body) {
		return true
	}
	if body == nil {
		authStatus(w, 400, "invalid_request")
		return true
	}
	accountID := s.UserID
	if admin {
		if body.AccountID <= 0 {
			authStatus(w, 400, "invalid_request")
			return true
		}
		accountID = body.AccountID
	}

	action := "backup_create"
	if strings.HasSuffix(path, "/restore") {
		action = "backup_restore"
	} else if strings.HasSuffix(path, "/delete") {
		action = "backup_delete"
	} else if strings.HasSuffix(path, "/download") {
		action = "backup_download"
	}
	if action != "backup_create" && !validBackupID.MatchString(body.BackupID) {
		authStatus(w, 400, "invalid_request")
		return true
	}
	if action == "backup_download" {
		streamAccountBackupDownload(ctx, accountID, body.BackupID, w)
		return true
	}

	lock := beginHostingMutation(w)
	if lock == nil {
		return true
	}
	defer lock.Close()

	payload := map[string]any{"action": action, "account_id": accountID}
	if action != "backup_create" {
		payload["backup_id"] = body.BackupID
	}
	raw, err := callAccountWorkerJSON(ctx, payload, 100*time.Second)
	if err != nil {
		authStatus(w, 503, "backup_failed")
		return true
	}
	var parsed map[string]any
	if err := json.Unmarshal(raw, &parsed); err != nil {
		authStatus(w, 503, "backup_failed")
		return true
	}
	send(w, 200, parsed)
	return true
}
