//go:build linux

package api

import (
	"bufio"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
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
	Password  string           `json:"password,omitempty"`
	Dropped   bool             `json:"dropped,omitempty"`
	Sizes     map[string]int64 `json:"sizes,omitempty"`
	SizeBytes     int64            `json:"size_bytes,omitempty"`
	SQLBase64     string           `json:"sql_base64,omitempty"`
	ImportedBytes int64            `json:"imported_bytes,omitempty"`
	Error         string           `json:"error,omitempty"`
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
	return callMariaDBWorkerPayload(ctx, action, map[string]any{
		"action":     action,
		"account_id": accountID,
		"suffix":     suffix,
	})
}

func callMariaDBImport(ctx context.Context, accountID int64, suffix string, sqlBytes []byte) (mariadbWorkerResult, error) {
	return callMariaDBWorkerPayload(ctx, "import", map[string]any{
		"action":     "import",
		"account_id": accountID,
		"suffix":     suffix,
		"sql_base64": base64.StdEncoding.EncodeToString(sqlBytes),
	})
}

func callMariaDBWorkerPayload(ctx context.Context, action string, payload map[string]any) (mariadbWorkerResult, error) {
	var out mariadbWorkerResult
	d := net.Dialer{Timeout: 5 * time.Second}
	conn, err := d.DialContext(ctx, "unix", mariadbWorkerSocket)
	if err != nil {
		return out, err
	}
	defer conn.Close()
	deadline := 25 * time.Second
	if action == "export" || action == "import" {
		deadline = 65 * time.Second
	}
	_ = conn.SetDeadline(time.Now().Add(deadline))
	req, err := json.Marshal(payload)
	if err != nil {
		return out, err
	}
	if _, err := conn.Write(append(req, '\n')); err != nil {
		return out, err
	}
	line, err := bufio.NewReader(io.LimitReader(conn, 24*1024*1024)).ReadBytes('\n')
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
