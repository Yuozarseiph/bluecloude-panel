package api

import (
	"bufio"
	"context"
	"net"
	"path/filepath"
	"testing"
)

func TestSiteWorkerProtocol(t *testing.T) {
	for _, tc := range []struct {
		reply string
		code  int
	}{{"ok\n", 201}, {"conflict\n", 409}, {"failed\n", 503}, {"untrusted\n", 503}} {
		path := filepath.Join(t.TempDir(), "worker.sock")
		l, e := net.Listen("unix", path)
		if e != nil {
			t.Fatal(e)
		}
		received := make(chan string, 1)
		go func() {
			c, e := l.Accept()
			if e != nil {
				received <- "accept error"
				return
			}
			defer c.Close()
			line, _ := bufio.NewReader(c).ReadString('\n')
			received <- line
			_, _ = c.Write([]byte(tc.reply))
		}()
		code, _ := createStaticSite(context.Background(), path, "demo.test")
		if code != tc.code {
			t.Fatal(code, tc.code)
		}
		if line := <-received; line != "demo.test\n" {
			t.Fatal(line)
		}
		l.Close()
	}
	for _, name := range []string{"demo.com", "../evil.test", "evil;id.test", "a.test\nfoo.test"} {
		if code, _ := createStaticSite(context.Background(), "/nonexistent", name); code != 400 {
			t.Fatal(name, code)
		}
	}
}
