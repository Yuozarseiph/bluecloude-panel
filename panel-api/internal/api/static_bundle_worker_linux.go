package api

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"time"
)

const staticPublishSocket = "/run/hosting-panel/static-publish.sock"
const maxStaticArchive = 8 * 1024 * 1024

type staticBundleResult struct {
	Status string `json:"status"`
	Files  []struct {
		Path string `json:"path"`
		Size int64  `json:"size"`
	} `json:"files"`
	TotalBytes      int64 `json:"total_bytes"`
	BackupAvailable bool  `json:"backup_available"`
}

func staticBundleRequest(ctx context.Context, socket, op, domain string, data []byte) (staticBundleResult, error) {
	var result staticBundleResult
	if !validPreviewDomain(domain) || (op != "list" && op != "publish" && op != "restore") || len(data) > maxStaticArchive || (op == "publish") != (len(data) > 0) {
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
	raw, e := bufio.NewReader(io.LimitReader(c, 128*1024)).ReadBytes('\n')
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
	if result.Status == "ok" && (len(result.Files) == 0 || len(result.Files) > 256 || result.TotalBytes < 0 || result.TotalBytes > 32*1024*1024) {
		return result, errors.New("unexpected manifest")
	}
	return result, nil
}
