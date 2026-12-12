//go:build linux && phase1_auth

package api

import (
	"context"
	"fmt"
	"net/http"
	"os/exec"
	"sort"
	"strconv"
	"strings"
	"time"

	"hosting-panel/panel-api/internal/storage"
)

type phpRuntimeInfo struct {
	Version    string   `json:"version"`
	Extensions []string `json:"extensions"`
	FPMStatus  string   `json:"fpm_status"`
}

func inspectLocalPHPRuntime(ctx context.Context, accountID int64) phpRuntimeInfo {
	out := phpRuntimeInfo{Version: "unavailable", Extensions: []string{}, FPMStatus: "inactive"}
	c1, cancel1 := context.WithTimeout(ctx, 3*time.Second)
	defer cancel1()
	if b, err := exec.CommandContext(c1, "/usr/bin/php8.3", "-r", "echo PHP_VERSION;").Output(); err == nil {
		if v := strings.TrimSpace(string(b)); v != "" {
			out.Version = v
		}
	}
	c2, cancel2 := context.WithTimeout(ctx, 3*time.Second)
	defer cancel2()
	if b, err := exec.CommandContext(c2, "/usr/bin/php8.3", "-m").Output(); err == nil {
		var exts []string
		for _, line := range strings.Split(string(b), "\n") {
			line = strings.TrimSpace(line)
			if line == "" || strings.HasPrefix(line, "[") {
				continue
			}
			exts = append(exts, line)
		}
		sort.Strings(exts)
		out.Extensions = exts
	}
	c3, cancel3 := context.WithTimeout(ctx, 3*time.Second)
	defer cancel3()
	svc := fmt.Sprintf("bluecloude-php-account@bcacct-%d.service", accountID)
	if err := exec.CommandContext(c3, "systemctl", "is-active", "--quiet", svc).Run(); err == nil {
		out.FPMStatus = "active"
	}
	return out
}

func (m *Manager) servePHPSettings(w http.ResponseWriter, r *http.Request, s storage.Session, admin bool, fail func(error) bool) bool {
	ctx := r.Context()
	if r.URL.Path == "/api/v1/admin/hosting/php/reload" || r.URL.Path == "/api/v1/account/php/reload" {
		if !mutation(w, r, s) {
			return true
		}
		accountID := s.UserID
		if admin {
			var body *struct {
				AccountID int64 `json:"account_id"`
			}
			if !readJSON(w, r, &body) {
				return true
			}
			if body == nil || body.AccountID <= 0 {
				authStatus(w, 400, "invalid_request")
				return true
			}
			accountID = body.AccountID
		}
		if _, err := m.store.GetPHPSettings(ctx, accountID); err != nil {
			return fail(err)
		}
		lock := beginHostingMutation(w)
		if lock == nil {
			return true
		}
		defer lock.Close()
		if err := callAccountWorker(ctx, "php_reload", accountID); err != nil {
			authStatus(w, 503, "php_reload_failed")
			return true
		}
		rt := inspectLocalPHPRuntime(ctx, accountID)
		writeAuthJSON(w, 200, map[string]any{"status": "ok", "fpm_status": rt.FPMStatus})
		return true
	}

	if r.Method == http.MethodGet {
		accountID := s.UserID
		if admin {
			raw := strings.TrimSpace(r.URL.Query().Get("account_id"))
			id, err := strconv.ParseInt(raw, 10, 64)
			if err != nil || id <= 0 {
				authStatus(w, 400, "invalid_request")
				return true
			}
			accountID = id
		}
		settings, err := m.store.GetPHPSettings(ctx, accountID)
		if err != nil {
			return fail(err)
		}
		writeAuthJSON(w, 200, map[string]any{
			"settings": settings,
			"runtime":  inspectLocalPHPRuntime(ctx, accountID),
		})
		return true
	}

	if !mutation(w, r, s) {
		return true
	}
	var body *struct {
		AccountID           int64 `json:"account_id"`
		MemoryLimitMB       int   `json:"memory_limit_mb"`
		UploadMaxFilesizeMB int   `json:"upload_max_filesize_mb"`
		PostMaxSizeMB       int   `json:"post_max_size_mb"`
		MaxExecutionTime    int   `json:"max_execution_time"`
		PMMaxChildren       int   `json:"pm_max_children"`
		DisplayErrors       bool  `json:"display_errors"`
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
	lock := beginHostingMutation(w)
	if lock == nil {
		return true
	}
	defer lock.Close()

	saved, err := m.store.SetPHPSettings(ctx, s.UserID, accountID, storage.PHPSettingsInput{
		MemoryLimitMB:       body.MemoryLimitMB,
		UploadMaxFilesizeMB: body.UploadMaxFilesizeMB,
		PostMaxSizeMB:       body.PostMaxSizeMB,
		MaxExecutionTime:    body.MaxExecutionTime,
		PMMaxChildren:       body.PMMaxChildren,
		DisplayErrors:       body.DisplayErrors,
	})
	if err != nil {
		return fail(err)
	}
	if err := callAccountWorker(ctx, "php_settings", accountID); err != nil {
		authStatus(w, 503, "php_settings_apply_failed")
		return true
	}
	writeAuthJSON(w, 200, map[string]any{
		"settings": saved,
		"runtime":  inspectLocalPHPRuntime(ctx, accountID),
	})
	return true
}
