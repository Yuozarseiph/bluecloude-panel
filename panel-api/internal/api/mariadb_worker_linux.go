//go:build linux

package api

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"net"
	"regexp"
	"time"
)

const mariadbWorkerSocket = "/run/hosting-panel/mariadb.sock"

var mariadbSuffixPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9_]{0,19}$`)

type mariadbWorkerResult struct {
	Status   string `json:"status"`
	DBName   string `json:"db_name,omitempty"`
	DBUser   string `json:"db_user,omitempty"`
	Host     string `json:"host,omitempty"`
	Password string `json:"password,omitempty"`
	Dropped  bool   `json:"dropped,omitempty"`
	Error    string `json:"error,omitempty"`
}

func validDBSuffix(accountID int64, suffix string) (string, bool) {
	if accountID < 1 || !mariadbSuffixPattern.MatchString(suffix) {
		return "", false
	}
	ident := fmt.Sprintf("bc_%d_%s", accountID, suffix)
	if len(ident) > 32 {
		return "", false
	}
	return ident, true
}

func callMariaDBWorker(ctx context.Context, action string, accountID int64, suffix string) (mariadbWorkerResult, error) {
	var out mariadbWorkerResult
	d := net.Dialer{Timeout: 5 * time.Second}
	conn, err := d.DialContext(ctx, "unix", mariadbWorkerSocket)
	if err != nil {
		return out, err
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(25 * time.Second))
	req, err := json.Marshal(map[string]any{
		"action":     action,
		"account_id": accountID,
		"suffix":     suffix,
	})
	if err != nil {
		return out, err
	}
	if _, err := conn.Write(append(req, '\n')); err != nil {
		return out, err
	}
	line, err := bufio.NewReader(conn).ReadBytes('\n')
	if err != nil {
		return out, err
	}
	if err := json.Unmarshal(line, &out); err != nil {
		return out, err
	}
	if out.Status != "ok" {
		return out, fmt.Errorf("mariadb worker error: %s", out.Error)
	}
	return out, nil
}
