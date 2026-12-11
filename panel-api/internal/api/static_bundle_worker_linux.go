package api

import (
	"bufio"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"time"
)

const staticPublishSocket = "/run/hosting-panel/static-publish.sock"
const maxStaticArchive = 8 * 1024 * 1024
const maxStaticCommand = 1500 * 1024
const maxStaticReadCommand = 8192
const maxStaticFile = 8 * 1024 * 1024

type staticBundleResult struct {
	Status string `json:"status"`
	Files  []struct {
		Path string `json:"path"`
		Size int64  `json:"size"`
	} `json:"files"`
	Directories     []string `json:"directories"`
	Revision        string   `json:"revision"`
	Content         *string  `json:"content,omitempty"`
	TotalBytes      int64    `json:"total_bytes"`
	BackupAvailable bool     `json:"backup_available"`
}

func staticBundleRequest(ctx context.Context, socket, op, domain string, data []byte, authorize func() error) (staticBundleResult, error) {
	var result staticBundleResult
	limit := 0
	switch op {
	case "publish":
		limit = maxStaticArchive
	case "edit":
		limit = maxStaticCommand
	case "read":
		limit = maxStaticReadCommand
	case "list", "restore":
	default:
		return result, errors.New("invalid static bundle operation")
	}
	if authorize == nil || !validPreviewDomain(domain) || len(data) > limit || (limit > 0 && len(data) == 0) {
		return result, errors.New("invalid static bundle request")
	}
	ctx, cancel := context.WithTimeout(ctx, 60*time.Second)
	defer cancel()
	c, e := (&net.Dialer{Timeout: 2 * time.Second}).DialContext(ctx, "unix", socket)
	if e != nil {
		return result, e
	}
	defer c.Close()
	deadline, _ := ctx.Deadline()
	if e = c.SetDeadline(deadline); e != nil {
		return result, e
	}
	if _, e = fmt.Fprintf(c, "%s %s %d\n", op, domain, len(data)); e != nil {
		return result, e
	}
	if len(data) > 0 {
		if _, e = io.Copy(c, bytes.NewReader(data)); e != nil {
			return result, e
		}
	}
	// Worker emits a single bounded JSON line. Never forward raw helper output.
	responseLimit := int64(384 * 1024)
	if op == "read" {
		responseLimit = 12 * 1024 * 1024
	}
	reader := bufio.NewReader(io.LimitReader(c, responseLimit+6))
	raw, e := reader.ReadBytes('\n')
	if e == nil && bytes.Equal(raw, []byte("ready\n")) {
		if e = authorize(); e != nil {
			return result, e
		}
		if _, e = io.WriteString(c, "commit\n"); e != nil {
			return result, e
		}
		raw, e = reader.ReadBytes('\n')
	} else if e == nil {
		// An early error is valid, but a successful response without authorization is not.
		var early struct {
			Status string `json:"status"`
		}
		if json.Unmarshal(raw, &early) != nil || early.Status == "ok" {
			return result, errors.New("missing worker authorization handshake")
		}
	}
	if int64(len(raw)) > responseLimit {
		return result, errors.New("oversized helper reply")
	}
	if e != nil {
		return result, e
	}
	if e = json.Unmarshal(raw, &result); e != nil {
		return result, e
	}
	switch result.Status {
	case "ok", "invalid_archive", "hosting_conflict", "hosting_result_unknown":
	default:
		return result, errors.New("unexpected helper result")
	}
	if result.Status == "ok" {
		revision, err := hex.DecodeString(result.Revision)
		if err != nil || len(revision) != 32 || len(result.Files) == 0 || len(result.Files) > 256 || len(result.Directories)+len(result.Files) > 1024 || result.TotalBytes < 0 || result.TotalBytes > 32*1024*1024 || (op == "read") != (result.Content != nil) {
			return result, errors.New("unexpected manifest")
		}
		if result.Content != nil {
			decoded, err := base64.StdEncoding.Strict().DecodeString(*result.Content)
			if err != nil || len(decoded) > maxStaticFile {
				return result, errors.New("unexpected content")
			}
		}
	}
	return result, nil
}
