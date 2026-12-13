//go:build linux && phase1_auth

package api

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	"io"
	"net"
	"net/http"
	"strconv"
	"strings"
	"time"
)

const (
	homeFilesSocket    = "/run/hosting-panel/home-files.sock"
	maxHomeUploadBytes = 64 * 1024 * 1024
	maxHomeEditBytes   = 2 * 1024 * 1024
	maxHomeOpJSONBytes = 3 * 1024 * 1024
)

var storageUsageSlots = make(chan struct{}, 2)

func homeFilesErrorCode(errCode string) int {
	switch errCode {
	case "file_busy":
		return 429
	case "not_found", "account_not_provisioned":
		return 404
	case "already_exists", "storage_quota_exceeded", "inode_quota_exceeded", "account_suspended":
		return 409
	case "file_too_large", "archive_too_large", "archive_too_many_files":
		return 413
	case "invalid_path", "invalid_request", "invalid_action", "invalid_mode", "invalid_destination", "invalid_archive", "symlink_denied", "path_escape", "protected_path", "binary_file", "is_directory":
		return 400
	default:
		return 503
	}
}

func dialHomeFiles(ctx context.Context) (net.Conn, error) {
	d := net.Dialer{Timeout: 5 * time.Second}
	conn, err := d.DialContext(ctx, "unix", homeFilesSocket)
	if err != nil {
		return nil, err
	}
	_ = conn.SetDeadline(time.Now().Add(115 * time.Second))
	return conn, nil
}

func sanitizeDownloadName(name string) string {
	var b strings.Builder
	for _, r := range name {
		if (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') || (r >= '0' && r <= '9') || r == '.' || r == '-' || r == '_' {
			b.WriteRune(r)
		}
	}
	if b.Len() == 0 {
		return "download"
	}
	return b.String()
}

func (m *Manager) serveHomeFiles(w http.ResponseWriter, r *http.Request, s storage.Session, token string) bool {
	var op string
	admin := false
	switch r.URL.Path {
	case "/api/v1/account/home-files/usage":
		op = "usage"
	case "/api/v1/admin/hosting/home-files/usage":
		op, admin = "usage", true
	case "/api/v1/account/home-files/list":
		op = "list"
	case "/api/v1/account/home-files/read":
		op = "read"
	case "/api/v1/account/home-files/download":
		op = "download"
	case "/api/v1/account/home-files/upload":
		op = "upload"
	case "/api/v1/account/home-files/op":
		op = "op"
	case "/api/v1/admin/hosting/home-files/list":
		op, admin = "list", true
	case "/api/v1/admin/hosting/home-files/read":
		op, admin = "read", true
	case "/api/v1/admin/hosting/home-files/download":
		op, admin = "download", true
	case "/api/v1/admin/hosting/home-files/upload":
		op, admin = "upload", true
	case "/api/v1/admin/hosting/home-files/op":
		op, admin = "op", true
	default:
		return false
	}
	if admin && s.Role != "admin" {
		authStatus(w, 403, "forbidden")
		return true
	}
	if op == "usage" || op == "list" || op == "read" || op == "download" {
		if !requireMethod(w, r, http.MethodGet) {
			return true
		}
	} else {
		if !mutation(w, r, s) {
			return true
		}
	}
	d, e := auth.SessionDigest(token)
	if e != nil {
		identityError(w, e)
		return true
	}
	ctx := r.Context()
	inv, e := m.store.HostingInventory(ctx, d, admin, time.Now())
	if e != nil {
		managementError(w, e)
		return true
	}

	if op == "usage" && !admin && r.URL.Query().Has("account_id") {
		authStatus(w, 400, "invalid_account")
		return true
	}
	targetID := s.UserID
	if admin {
		rawID := r.URL.Query().Get("account_id")
		parsed, err := strconv.ParseInt(rawID, 10, 64)
		if err != nil || parsed < 1 {
			authStatus(w, 400, "invalid_account")
			return true
		}
		targetID = parsed
	}

	var acct *storage.HostingAccount
	for i := range inv.Accounts {
		if inv.Accounts[i].UserID == targetID {
			acct = &inv.Accounts[i]
			break
		}
	}
	if acct == nil || (!admin && !acct.Enabled) {
		authStatus(w, 403, "forbidden")
		return true
	}

	if acct.LifecycleState != "active" {
		authStatus(w, 409, "account_suspended")
		return true
	}
	if op == "usage" {
		select {
		case storageUsageSlots <- struct{}{}:
			defer func() { <-storageUsageSlots }()
		default:
			authStatus(w, 429, "file_busy")
			return true
		}
	}
	conn, err := dialHomeFiles(ctx)
	if err != nil {
		authStatus(w, 503, "file_worker_unavailable")
		return true
	}
	defer conn.Close()

	switch op {
	case "usage":
		_ = conn.SetDeadline(time.Now().Add(25 * time.Second))
		b, _ := json.Marshal(map[string]any{"account_id": targetID, "action": "usage"})
		if _, err := conn.Write(append(b, '\n')); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		line, err := bufio.NewReaderSize(conn, 4096).ReadSlice('\n')
		var resp struct {
			Status      string `json:"status"`
			Error       string `json:"error"`
			Allocated   *int64 `json:"allocated_bytes"`
			Logical     *int64 `json:"logical_bytes"`
			Inodes      *int64 `json:"inodes_used"`
			KernelQuota *bool  `json:"kernel_quota_enforced"`
		}
		if err != nil || json.Unmarshal(line, &resp) != nil {
			authStatus(w, 503, "storage_usage_unavailable")
			return true
		}
		if resp.Status != "ok" {
			switch resp.Error {
			case "file_busy", "account_suspended", "account_not_provisioned":
				authStatus(w, homeFilesErrorCode(resp.Error), resp.Error)
			default:
				authStatus(w, 503, "storage_usage_unavailable")
			}
			return true
		}
		if resp.Allocated == nil || resp.Logical == nil || resp.Inodes == nil || resp.KernelQuota == nil || *resp.Allocated < 0 || *resp.Logical < 0 || *resp.Inodes < 1 {
			authStatus(w, 503, "storage_usage_unavailable")
			return true
		}
		// Check current authorization and quotas again after the bounded scan.
		current, err := m.store.HostingInventory(ctx, d, admin, time.Now())
		if err != nil {
			managementError(w, err)
			return true
		}
		for _, a := range current.Accounts {
			if a.UserID == targetID && a == *acct {
				send(w, 200, map[string]any{"status": "ok", "account_id": targetID, "allocated_bytes": *resp.Allocated, "logical_bytes": *resp.Logical, "inodes_used": *resp.Inodes, "disk_quota_bytes": int64(a.DiskQuotaMB) * 1048576, "inode_quota": a.InodeQuota, "kernel_quota_enforced": *resp.KernelQuota})
				return true
			}
		}
		authStatus(w, 409, "account_conflict")
	case "list":
		req := map[string]any{
			"account_id":     targetID,
			"action":         "list",
			"path":           r.URL.Query().Get("path"),
			"include_hidden": r.URL.Query().Get("hidden") == "1",
			"disk_quota_mb":  acct.DiskQuotaMB,
			"inode_quota":    acct.InodeQuota,
		}
		b, _ := json.Marshal(req)
		if _, err := conn.Write(append(b, '\n')); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		line, err := bufio.NewReader(conn).ReadBytes('\n')
		if err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		var resp map[string]any
		if err := json.Unmarshal(line, &resp); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		if resp["status"] != "ok" {
			errCode, _ := resp["error"].(string)
			authStatus(w, homeFilesErrorCode(errCode), errCode)
			return true
		}
		send(w, 200, resp)

	case "read":
		req := map[string]any{
			"account_id": targetID,
			"action":     "read",
			"path":       r.URL.Query().Get("path"),
		}
		b, _ := json.Marshal(req)
		if _, err := conn.Write(append(b, '\n')); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		br := bufio.NewReader(conn)
		line, err := br.ReadBytes('\n')
		if err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		var header struct {
			Status        string `json:"status"`
			Error         string `json:"error"`
			ContentLength int64  `json:"content_length"`
		}
		if err := json.Unmarshal(line, &header); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		if header.Status != "ok" {
			authStatus(w, homeFilesErrorCode(header.Error), header.Error)
			return true
		}
		if header.ContentLength < 0 || header.ContentLength > maxHomeEditBytes {
			authStatus(w, 413, "file_too_large")
			return true
		}
		content := make([]byte, header.ContentLength)
		if _, err := io.ReadFull(br, content); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		send(w, 200, map[string]any{
			"status":  "ok",
			"path":    r.URL.Query().Get("path"),
			"content": string(content),
			"size":    len(content),
		})

	case "download":
		req := map[string]any{
			"account_id": targetID,
			"action":     "download",
			"path":       r.URL.Query().Get("path"),
		}
		b, _ := json.Marshal(req)
		if _, err := conn.Write(append(b, '\n')); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		br := bufio.NewReader(conn)
		line, err := br.ReadBytes('\n')
		if err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		var header struct {
			Status        string `json:"status"`
			Error         string `json:"error"`
			ContentLength int64  `json:"content_length"`
			Name          string `json:"name"`
		}
		if err := json.Unmarshal(line, &header); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		if header.Status != "ok" {
			authStatus(w, homeFilesErrorCode(header.Error), header.Error)
			return true
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, sanitizeDownloadName(header.Name)))
		w.Header().Set("Content-Length", strconv.FormatInt(header.ContentLength, 10))
		w.WriteHeader(200)
		_, _ = io.CopyN(w, br, header.ContentLength)

	case "upload":
		targetPath := r.URL.Query().Get("path")
		if targetPath == "" {
			authStatus(w, 400, "invalid_path")
			return true
		}
		if r.ContentLength < 0 || r.ContentLength > maxHomeUploadBytes {
			authStatus(w, 413, "file_too_large")
			return true
		}
		req := map[string]any{
			"account_id":     targetID,
			"action":         "upload",
			"path":           targetPath,
			"content_length": r.ContentLength,
			"disk_quota_mb":  acct.DiskQuotaMB,
			"inode_quota":    acct.InodeQuota,
		}
		b, _ := json.Marshal(req)
		if _, err := conn.Write(append(b, '\n')); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		body := http.MaxBytesReader(w, r.Body, maxHomeUploadBytes)
		if _, err := io.CopyN(conn, body, r.ContentLength); err != nil {
			authStatus(w, 400, "upload_incomplete")
			return true
		}
		line, err := bufio.NewReader(conn).ReadBytes('\n')
		if err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		var resp map[string]any
		if err := json.Unmarshal(line, &resp); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		if resp["status"] != "ok" {
			errCode, _ := resp["error"].(string)
			authStatus(w, homeFilesErrorCode(errCode), errCode)
			return true
		}
		send(w, 200, resp)

	case "op":
		rawBody, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxHomeOpJSONBytes))
		if err != nil {
			authStatus(w, 413, "request_too_large")
			return true
		}
		var payload map[string]any
		if err := json.Unmarshal(rawBody, &payload); err != nil || payload == nil {
			authStatus(w, 400, "invalid_request")
			return true
		}
		action, _ := payload["action"].(string)
		switch action {
		case "mkdir", "create", "write", "chmod", "rename", "move", "copy", "trash", "list_trash", "restore_trash", "delete", "compress", "extract":
		default:
			authStatus(w, 400, "invalid_action")
			return true
		}
		var writeBytes []byte
		if action == "write" {
			contentStr, ok := payload["content"].(string)
			if !ok {
				authStatus(w, 400, "invalid_request")
				return true
			}
			writeBytes = []byte(contentStr)
			if len(writeBytes) > maxHomeEditBytes {
				authStatus(w, 413, "file_too_large")
				return true
			}
			delete(payload, "content")
			payload["content_length"] = len(writeBytes)
		}
		payload["account_id"] = targetID
		payload["disk_quota_mb"] = acct.DiskQuotaMB
		payload["inode_quota"] = acct.InodeQuota
		b, _ := json.Marshal(payload)
		if _, err := conn.Write(append(b, '\n')); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		if action == "write" && len(writeBytes) > 0 {
			if _, err := conn.Write(writeBytes); err != nil {
				authStatus(w, 503, "file_worker_unavailable")
				return true
			}
		}
		line, err := bufio.NewReader(conn).ReadBytes('\n')
		if err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		var resp map[string]any
		if err := json.Unmarshal(line, &resp); err != nil {
			authStatus(w, 503, "file_worker_unavailable")
			return true
		}
		if resp["status"] != "ok" {
			errCode, _ := resp["error"].(string)
			authStatus(w, homeFilesErrorCode(errCode), errCode)
			return true
		}
		send(w, 200, resp)
	}
	return true
}
