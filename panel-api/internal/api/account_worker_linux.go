//go:build linux

package api

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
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

func callAccountWorkerPayload(ctx context.Context, payload map[string]any) error {
	d := net.Dialer{Timeout: 5 * time.Second}
	conn, err := d.DialContext(ctx, "unix", accountWorkerSocket)
	if err != nil {
		return err
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(55 * time.Second))
	req, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	if _, err := conn.Write(append(req, '\n')); err != nil {
		return err
	}
	line, err := bufio.NewReader(conn).ReadBytes('\n')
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
