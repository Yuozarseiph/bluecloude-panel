//go:build linux

package api

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"time"
)

const accountWorkerSocket = "/run/hosting-panel/account.sock"

type accountWorkerResult struct {
	Status string `json:"status"`
	Error  string `json:"error,omitempty"`
}

func callAccountWorker(ctx context.Context, action string, accountID int64) error {
	return callAccountWorkerPayload(ctx, map[string]any{
		"action":     action,
		"account_id": accountID,
	})
}

func callAccountEnablePHP(ctx context.Context, accountID int64, domain, relativeRoot string) error {
	return callAccountWorkerPayload(ctx, map[string]any{
		"action":        "enable_php",
		"account_id":    accountID,
		"domain":        domain,
		"relative_root": relativeRoot,
	})
}

func callManagedDomainWorker(ctx context.Context, accountID int64, domain string, generation int64) error {
	return callAccountWorkerPayload(ctx, map[string]any{"action": "managed_domain", "account_id": accountID, "domain": domain, "generation": generation})
}

func callAccountWorkerPayload(ctx context.Context, payload map[string]any) error {
	d := net.Dialer{Timeout: 5 * time.Second}
	conn, err := d.DialContext(ctx, "unix", accountWorkerSocket)
	if err != nil {
		return err
	}
	defer conn.Close()
	deadline := time.Now().Add(55 * time.Second)
	if payload["action"] == "managed_domain" {
		stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
		defer stop()
		deadline = time.Now().Add(105 * time.Second)
		if limit, ok := ctx.Deadline(); ok && limit.Before(deadline) {
			deadline = limit
		}
	}
	_ = conn.SetDeadline(deadline)
	req, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	if _, err := conn.Write(append(req, '\n')); err != nil {
		return err
	}
	line, err := bufio.NewReader(io.LimitReader(conn, 4096)).ReadBytes('\n')
	if err != nil {
		return err
	}
	var out accountWorkerResult
	if err := json.Unmarshal(line, &out); err != nil {
		return err
	}
	if out.Status != "ok" {
		return fmt.Errorf("account worker error: %s", out.Error)
	}
	return nil
}

func callAccountWorkerJSON(ctx context.Context, payload map[string]any, timeout time.Duration) (json.RawMessage, error) {
	d := net.Dialer{Timeout: 5 * time.Second}
	conn, err := d.DialContext(ctx, "unix", accountWorkerSocket)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(timeout))
	req, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	if _, err := conn.Write(append(req, '\n')); err != nil {
		return nil, err
	}
	line, err := bufio.NewReader(io.LimitReader(conn, 1024*1024)).ReadBytes('\n')
	if err != nil {
		return nil, err
	}
	var out accountWorkerResult
	if err := json.Unmarshal(line, &out); err != nil {
		return nil, err
	}
	if out.Status != "ok" {
		return nil, fmt.Errorf("account worker error: %s", out.Error)
	}
	return json.RawMessage(line), nil
}
