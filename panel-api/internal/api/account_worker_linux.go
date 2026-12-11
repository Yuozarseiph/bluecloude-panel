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
	d := net.Dialer{Timeout: 5 * time.Second}
	conn, err := d.DialContext(ctx, "unix", accountWorkerSocket)
	if err != nil {
		return err
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(40 * time.Second))
	req, err := json.Marshal(map[string]any{
		"action":     action,
		"account_id": accountID,
	})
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
