package api

import (
	"bufio"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"hosting-panel/contracts/protocol"
	"io"
	"net"
	"time"
)

const MaxFrame = 4096

type AgentClient struct {
	Socket    string
	Contracts protocol.Contracts
}

func (a AgentClient) Ping(ctx context.Context) (map[string]any, error) {
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	var random [16]byte
	if _, err := rand.Read(random[:]); err != nil {
		return nil, err
	}
	id := hex.EncodeToString(random[:])
	raw, err := json.Marshal(map[string]any{"version": 1, "request_id": id, "operation": "ping", "arguments": map[string]any{}})
	if err != nil {
		return nil, err
	}
	v, err := protocol.Decode(raw)
	if err != nil {
		return nil, err
	}
	if err = a.Contracts.Request.Validate(v); err != nil {
		return nil, err
	}
	c, err := (&net.Dialer{}).DialContext(ctx, "unix", a.Socket)
	if err != nil {
		return nil, err
	}
	defer c.Close()
	deadline, _ := ctx.Deadline()
	if err = c.SetDeadline(deadline); err != nil {
		return nil, err
	}
	stop := context.AfterFunc(ctx, func() { _ = c.Close() })
	defer stop()
	if _, err = c.Write(append(raw, '\n')); err != nil {
		return nil, err
	}
	r := bufio.NewReaderSize(io.LimitReader(c, MaxFrame+1), MaxFrame+1)
	line, err := r.ReadSlice('\n')
	if err != nil || len(line) > MaxFrame {
		return nil, errors.New("invalid agent frame")
	}
	v, err = protocol.Decode(line)
	if err != nil {
		return nil, err
	}
	if err = a.Contracts.Response.Validate(v); err != nil {
		return nil, err
	}
	res, ok := v.(map[string]any)
	if !ok || res["request_id"] != id {
		return nil, errors.New("agent request ID mismatch")
	}
	result, ok := res["result"].(map[string]any)
	if !ok {
		return nil, errors.New("invalid result")
	}
	return result, nil
}
