package server

import (
	"bufio"
	"hosting-panel/contracts/protocol"
	"io"
	"log"
	"net"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestHandle(t *testing.T) {
	c, e := protocol.Load(filepath.Join("..", "..", "..", "contracts", "agent", "v1"))
	if e != nil {
		t.Fatal(e)
	}
	s := Server{c, log.New(io.Discard, "", 0)}
	good := `{"version":1,"request_id":"0123456789abcdef0123456789abcdef","operation":"ping","arguments":{}}` + "\n"
	for _, tc := range []struct {
		raw string
		ok  bool
	}{{good, true}, {strings.Replace(good, "ping", "exec", 1), false}, {strings.Repeat("x", MaxFrame) + "\n", false}, {strings.Replace(good, `"version":1`, `"version":1,"version":1`, 1), false}} {
		a, b := net.Pipe()
		go s.Handle(a)
		_ = b.SetDeadline(time.Now().Add(time.Second))
		go func() { _, _ = io.WriteString(b, tc.raw) }()
		line, e := bufio.NewReader(b).ReadString('\n')
		b.Close()
		if tc.ok {
			if e != nil {
				t.Fatal(e)
			}
			v, e := protocol.Decode([]byte(line))
			if e != nil || c.Response.Validate(v) != nil {
				t.Fatal("bad response", line, e)
			}
		} else if line != "" || e == nil {
			t.Fatal("invalid request accepted")
		}
	}
}
