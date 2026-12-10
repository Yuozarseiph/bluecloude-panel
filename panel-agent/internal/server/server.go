package server

import (
	"bufio"
	"encoding/json"
	"hosting-panel/contracts/protocol"
	"io"
	"log"
	"net"
	"time"
)

const Version = "0.2.0"
const MaxFrame = 4096

type Server struct {
	Contracts protocol.Contracts
	Logger    *log.Logger
}

func (s Server) Handle(c net.Conn) {
	defer c.Close()
	_ = c.SetDeadline(time.Now().Add(3 * time.Second))
	// One newline-delimited message per connection; no unbounded reads.
	r := bufio.NewReaderSize(io.LimitReader(c, MaxFrame+1), MaxFrame+1)
	raw, e := r.ReadSlice('\n')
	if e != nil || len(raw) > MaxFrame {
		s.Logger.Print("operation=unknown outcome=rejected reason=frame")
		return
	}
	v, e := protocol.Decode(raw)
	if e != nil || s.Contracts.Request.Validate(v) != nil {
		s.Logger.Print("operation=unknown outcome=rejected reason=contract")
		return
	}
	req, ok := v.(map[string]any)
	if !ok {
		s.Logger.Print("operation=unknown outcome=rejected reason=request_type")
		return
	}
	id, ok := req["request_id"].(string)
	if !ok {
		s.Logger.Print("operation=unknown outcome=rejected reason=request_id")
		return
	}
	// The allowlist is intentionally independent of schema expansion.
	if req["operation"] != "ping" {
		s.Logger.Print("operation=unknown outcome=rejected reason=allowlist")
		return
	}
	res := map[string]any{"version": 1, "request_id": id, "result": map[string]any{"status": "ok", "agent_version": Version}}
	encoded, e := json.Marshal(res)
	if e != nil {
		return
	}
	parsed, e := protocol.Decode(encoded)
	if e != nil || s.Contracts.Response.Validate(parsed) != nil {
		s.Logger.Print("operation=ping outcome=error reason=response_contract")
		return
	}
	if _, e = c.Write(append(encoded, '\n')); e != nil {
		s.Logger.Printf("operation=ping request_id=%s outcome=write_error", id)
		return
	}
	s.Logger.Printf("operation=ping request_id=%s outcome=ok", id)
}

func (s Server) Serve(l net.Listener) error {
	slots := make(chan struct{}, 32)
	for {
		c, e := l.Accept()
		if e != nil {
			return e
		}
		select {
		case slots <- struct{}{}:
			go func() { defer func() { <-slots }(); s.Handle(c) }()
		default:
			c.Close()
		}
	}
}
