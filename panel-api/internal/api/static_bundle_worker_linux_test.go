package api

import (
	"bufio"
	"context"
	"errors"
	"io"
	"net"
	"path/filepath"
	"strings"
	"testing"
)

func TestStaticBundleWorkerProtocol(t *testing.T) {
	for _, tc := range []struct {
		op, body, reply, want string
		bad                   bool
	}{
		{"list", "", `{"status":"ok","files":[{"path":"index.html","size":3}],"total_bytes":3,"backup_available":false,"directories":[],"revision":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}` + "\n", "ok", false},
		{"publish", "zip bytes\x00", `{"status":"invalid_archive"}` + "\n", "invalid_archive", false},
		{"edit", `{"action":"mkdir"}`, `{"status":"hosting_conflict"}` + "\n", "hosting_conflict", false},
		{"read", `{"action":"read"}`, `{"status":"ok","files":[{"path":"index.html","size":3}],"directories":[],"revision":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","total_bytes":3,"backup_available":false,"content":"YWJj"}` + "\n", "ok", false},
		{"restore", "", `{"status":"hosting_conflict"}` + "\n", "hosting_conflict", false},
		{"list", "", `{"status":"ok","files":[],"total_bytes":0}` + "\n", "", true},
		{"list", "", `{"status":"untrusted"}` + "\n", "", true},
		{"list", "", strings.Repeat("a", 384*1024+1) + "\n", "", true},
	} {
		t.Run(tc.op+tc.want, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "worker.sock")
			l, e := net.Listen("unix", path)
			if e != nil {
				t.Fatal(e)
			}
			defer l.Close()
			received := make(chan string, 1)
			go func() {
				c, e := l.Accept()
				if e != nil {
					received <- "accept error"
					return
				}
				defer c.Close()
				r := bufio.NewReader(c)
				header, _ := r.ReadString('\n')
				body := make([]byte, len(tc.body))
				_, _ = io.ReadFull(r, body)
				_, _ = io.WriteString(c, "ready\n")
				decision, _ := r.ReadString('\n')
				received <- header + string(body) + decision
				if decision == "commit\n" {
					_, _ = io.WriteString(c, tc.reply)
				}
			}()
			result, e := staticBundleRequest(context.Background(), path, tc.op, "demo.test", []byte(tc.body), func() error { return nil })
			if (e != nil) != tc.bad || (!tc.bad && result.Status != tc.want) {
				t.Fatalf("unexpected result: %+v %v", result, e)
			}
			header := <-received
			if !strings.HasPrefix(header, tc.op+" demo.test ") || !strings.HasSuffix(header, "\n"+tc.body+"commit\n") {
				t.Fatal(header)
			}
		})
	}
	for _, domain := range []string{"../demo.test", "demo.com", "demo.test\nrestore demo.test", "panel"} {
		if _, e := staticBundleRequest(context.Background(), "/nonexistent", "list", domain, nil, func() error { return nil }); e == nil {
			t.Fatal(domain)
		}
	}
	if _, e := staticBundleRequest(context.Background(), "/nonexistent", "publish", "demo.test", nil, func() error { return nil }); e == nil {
		t.Fatal("empty upload")
	}
}

func TestStaticBundleAuthorizationHandshake(t *testing.T) {
	for _, ready := range []bool{true, false} {
		path := filepath.Join(t.TempDir(), "worker.sock")
		l, e := net.Listen("unix", path)
		if e != nil {
			t.Fatal(e)
		}
		observed := make(chan string, 1)
		go func() {
			c, e := l.Accept()
			if e != nil {
				observed <- "accept error"
				return
			}
			defer c.Close()
			r := bufio.NewReader(c)
			_, _ = r.ReadString('\n')
			if ready {
				_, _ = io.WriteString(c, "ready\n")
			} else {
				_, _ = io.WriteString(c, `{"status":"ok"}`+"\n")
			}
			decision, _ := r.ReadString('\n')
			observed <- decision
		}()
		denied := errors.New("denied")
		called := false
		_, e = staticBundleRequest(context.Background(), path, "list", "demo.test", nil, func() error { called = true; return denied })
		if e == nil || called != ready || ready && !errors.Is(e, denied) {
			t.Fatal(ready, called, e)
		}
		if decision := <-observed; decision != "" {
			t.Fatal("unexpected commit", decision)
		}
		l.Close()
	}
}
